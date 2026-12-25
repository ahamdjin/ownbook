"""Resolve typed source references without creating new journal entries."""

from collections import Counter, defaultdict
from pathlib import PurePosixPath

from preservation.reader import original
from .connections import check_bank, check_journals, journal_number, party_ids
from .reference_fields import BILL_REFERENCE, DOCUMENTS, PARTIES, PAYMENTS, TARGETS
from .mapping import match_layout
from .report_fields import row_id, stable


def normalized(value):
    return str(value).strip().casefold()


class Directory:
    def __init__(self, connected=False):
        self.connected = connected or 0
        self.transactions = {}
        self.applied = defaultdict(set)
        self.sides = {}
        self.objects = {}
        self.labels = {}
        self.by_key = defaultdict(set)
        self.files = defaultdict(set)
        self.parties = {}

    def add(self, kind, uid, obj, label, keys, party=None):
        key = stable(kind, uid)
        self.objects[key] = obj
        self.labels[key] = f"{kind} · {label or uid}" + (
            f" · {uid}" if label and label != uid else ""
        )
        if party:
            self.parties[key] = party
        if self.connected >= 2 and kind in ("Customer", "Vendor", "Contact"):
            # Only provider-supplied IDs are evidence. Local keys are for storage.
            for ref in party_ids(kind, obj.get("SourceKeys", [])):
                self.by_key[ref].add(key)
            keys = [(k, v) for k, v in keys if k not in PARTIES or not k.endswith(" ID")]
        for k, v in keys:
            if not v:
                continue
            self.by_key[k, str(v).strip() if k.endswith(" ID") else normalized(v)].add(
                key
            )
            if k in DOCUMENTS:
                for stem in (
                    str(v),
                    kind + "-" + str(v),
                    kind + " " + str(v),
                    kind + "_" + str(v),
                ):
                    self.files[normalized(stem)].add(key)
        return key

    def identities(self):
        """A reused row needs the same destination, party and allocated documents."""
        keys = defaultdict(list)
        for ref, targets in self.by_key.items():
            for target in targets:
                keys[target].append(ref)
        base = {key: stable(key, self.labels[key], sorted(keys[key]), obj.get("Date"),
                            obj.get("TxnDate"), obj.get("JournalDate"), obj.get("SourcePaymentID"))
                for key, obj in self.objects.items()}
        owners = {key: stable(value, self.sides.get(key), base.get(self.parties.get(key)))
                  for key, value in base.items()}
        return {key: stable(value, sorted(owners.get(t, t) for t in self.applied.get(key, ())))
                for key, value in owners.items()}

    def match(self, refs, transaction=None):
        # Intersect all identifiers. On payments, invoice/bill references must
        # identify one of the actual allocations, never another open document.
        document = transaction is not None or any(k in DOCUMENTS or k in PAYMENTS for k, _ in refs)
        payment = self.connected and (transaction is not None or any(k in PAYMENTS for k, _ in refs))
        anchored = self.connected >= 2 and (transaction is not None or
            any(k in ("Transaction ID", "Journal number") for k, _ in refs))
        hits = {transaction} if transaction else None
        parties, sides = [], set()
        targets = None
        for k, value in refs:
            if self.connected and k == "Journal number":
                number = journal_number(value)
                if number is None:
                    return None
                value = str(number)
            values = self.by_key.get((k, value.strip() if k.endswith(" ID") else normalized(value)), set())
            if not values:
                return None
            if document and k in PARTIES:
                parties.append(values)
                if self.connected and not k.startswith("Contact"):
                    sides.add(k.split()[0])
            elif (payment or anchored) and k in TARGETS:
                targets = values if targets is None else targets & values
            else:
                hits = values if hits is None else hits & values
        candidates = [key for key in hits or ()
                      if all(self.parties.get(key) in p for p in parties)
                      and (not sides or sides == {self.sides.get(key)})
                      and (targets is None or (anchored and key in targets) or self.applied[key] & targets)]
        return candidates[0] if len(candidates) == 1 else None


def directory(entities, explicit, connected=False):
    d = Directory(connected)
    for kind, key in (
        ("Customer", "Customer"),
        ("Vendor", "Vendor"),
        ("Account", "Account"),
        ("Item", "Product"),
    ):
        for uid, obj in entities.get(kind, {}).items():
            label = obj.get("Name") or obj.get("DisplayName")
            keys = [(key, label), (key + " ID", uid)]
            if kind in ("Customer", "Vendor"):
                keys.append(("Contact", label))
            keys.extend(obj.get("SourceKeys", []))
            d.add(kind, uid, obj, label, keys)
    for kind, group in entities.items():
        if kind in ("Customer", "Vendor", "Account", "Item"):
            continue
        for uid, obj in group.items():
            ref = obj.get("DocNumber")
            keys = [(kind + " number", ref)] if kind in ("Invoice", "Bill") else []
            if uid in explicit:
                keys.extend(
                    [
                        ("Transaction ID", uid),
                        (
                            "Bill payment ID"
                            if kind == "BillPayment"
                            else kind + " ID",
                            uid,
                        ),
                    ]
                )
            party = next(
                (
                    stable(side, obj[side + "Ref"]["value"])
                    for side in ("Customer", "Vendor")
                    if obj.get(side + "Ref")
                ),
                None,
            )
            if connected and kind in ("Payment", "BillPayment"):
                keys.append(("Payment reference", ref))
            if d.connected >= 3 and kind == "BillPayment":
                keys.append((BILL_REFERENCE, ref))
                if uid in explicit:
                    keys.append(("Payment ID", uid))
            key = d.add(kind, uid, obj, ref, keys, party)
            if connected:
                d.transactions[uid] = key
                if party:
                    d.sides[key] = "Customer" if obj.get("CustomerRef") else "Vendor"
                if kind in ("Payment", "BillPayment"):
                    for line in obj.get("Line", []):
                        for item in line.get("LinkedTxn", []):
                            d.applied[key].add(stable(item["TxnType"], item["TxnId"]))
    return d


def xero_directory(chart, contacts, docs, payments, journals, products, connected=False):
    d = Directory(connected)
    sources = {}
    for sku, p in products.items():
        d.add(
            "Item",
            p["ItemID"],
            p,
            p["Name"],
            [("SKU", sku), ("Product", p["Name"]), ("Product ID", p["ItemID"])],
        )
    for a in chart:
        d.add(
            "Account",
            a["AccountID"],
            a,
            a["Name"],
            [
                ("Account", a["Name"]),
                ("Account code", a["Code"]),
                ("Account ID", a["AccountID"]),
                *a.get("SourceKeys", []),
            ],
        )
    for uid, c in contacts.items():
        d.add(
            "Contact",
            uid,
            c,
            c["Name"],
            [(k, c["Name"]) for k in ("Contact", "Customer", "Vendor")]
            + [("Contact ID", uid), *c.get("SourceKeys", [])],
        )
    for (typ, _, number), doc in docs.items():
        kind = "Invoice" if typ == "ACCREC" else "Bill"
        key = d.add(
            kind,
            doc["InvoiceID"],
            doc,
            number,
            [(kind + " number", number), (kind + " ID", doc.get("SourceInvoiceID"))],
            stable("Contact", doc["Contact"]["ContactID"]),
        )
        if connected:
            sources[doc["InvoiceID"]] = key
            d.sides[key] = "Customer" if kind == "Invoice" else "Vendor"
    for p in payments:
        # Never let a generated journal handle stand in for a supplied payment ID.
        keys = [] if d.connected >= 2 and p.get("SourcePaymentID") else [("Payment ID", p["PaymentID"])]
        party = None
        if connected:
            keys.extend([("Payment reference", p.get("Reference")), ("Payment ID", p.get("SourcePaymentID"))])
            if p["PaymentType"] == "ACCPAYPAYMENT":
                keys.append(("Bill payment ID", p.get("SourcePaymentID") or p["PaymentID"]))
                if d.connected >= 3:
                    keys.append((BILL_REFERENCE, p.get("Reference")))
            applied = {sources[a["InvoiceID"]] for a in p.get("Allocations", [])}
            parties = {d.parties[t] for t in applied}
            if len(parties) == 1:
                party = parties.pop()
        key = d.add("Payment", p["PaymentID"], p, p.get("Reference"), keys, party)
        if connected:
            sources[p["PaymentID"]] = key
            d.applied[key] = applied
            d.sides[key] = "Customer" if p["PaymentType"] == "ACCRECPAYMENT" else "Vendor"
    for j in journals.values():
        if j["SourceType"] == "MANJOURNAL":
            key = d.add(
                "Journal",
                j["JournalID"],
                j,
                str(j["JournalNumber"]),
                [("Journal number", j["JournalNumber"])],
            )
            if connected:
                sources[j["SourceID"]] = key
                if j.get("Counterparty"):
                    side, party = j["Counterparty"]
                    d.parties[key] = stable("Contact", party)
                    d.sides[key] = side
        if connected and j["SourceID"] in sources:
            key = sources[j["SourceID"]]
            d.transactions[j["JournalID"]] = key
            d.by_key["Journal number", str(j["JournalNumber"])].add(key)
    return d


def link(groups, meta, directory, *, journal_rows=()):
    current = directory.connected >= 2
    if current:
        check_journals(directory, journal_rows)
    if directory.connected:
        check_bank(groups.get("BankReconciliation", []), directory)
    overrides = meta["mapping"]["overrides"]
    company = meta.get("realm", meta.get("tenantId"))
    provider = "Xero" if "tenantId" in meta else "QuickBooks"
    identities = directory.identities() if current and groups.get("_details") else {}
    transactions = set(directory.transactions.values()) if current else set()
    seen = {}
    outcomes = {}
    summaries = []
    for idx, report, rows in groups.get("_details", []):
        attachment = report.get("attachment")
        table = attachment or report["table"]
        fields = table.get("fields", [])
        if not attachment:
            layout = match_layout(table) if directory.connected >= 3 else table["layout"]
        occurrences = Counter()
        counts = dict(report=idx, linked=0, unmatched=0)
        results = {}
        outcomes[str(idx)] = results
        for i in range(table.get("header", -1) + 1, len(rows)):
            row = rows[i]
            if not any(row):
                continue
            if directory.connected:
                row = [original(v) for v in row]
            uid = row_id(meta, table, i)
            change = overrides.get(uid, {})
            refs, extras, interpreted = [], [], []
            for pos, field in enumerate(fields):
                value = change.get("values", {}).get(
                    field["id"], row[pos] if pos < len(row) else ""
                )
                if directory.connected >= 4:
                    interpreted.append((field["label"], field["match"], value))
                if not value:
                    continue
                if field["match"] != "Field":
                    refs.append((field["match"], value))
                else:
                    extras.append(
                        dict(
                            Name=field["label"] or f"Column {pos + 1}",
                            Type="StringType",
                            StringValue=value,
                            OwnBookOrigin=dict(
                                provider=provider, company=company, columnId=field["id"]
                            ),
                        )
                    )
            target = change.get("target")
            # Replacing a different file can change a destination without
            # changing its ID or the supplemental row. Require a fresh choice.
            if directory.connected >= 4 and target and target != "skip" and (
                not identities.get(target) or change.get("identity") != identities[target]
            ):
                change.update(target="", needsReview=True)
                change.pop("identity", None)
                target = None
            if directory.connected >= 4 and change.get("needsReview"):
                results[str(i)] = dict(status="Unmatched", target="")
                counts["unmatched"] += 1
                continue
            if not target and not attachment and (current or not change):
                rule = meta["mapping"]["rules"].get(stable("match", layout, row), {})
                remembered = rule.get("target")
                if current:
                    edited_key = any(f["match"] != "Field" and f["id"] in change.get("values", {})
                                     for f in fields)
                    if edited_key or not identities.get(remembered) or rule.get("identity") != identities[remembered]:
                        remembered = None
                if remembered in directory.objects:
                    target = remembered
            if not target and attachment:
                hits = directory.files.get(
                    normalized(PurePosixPath(report["file"]).stem), set()
                )
                target = next(iter(hits)) if len(hits) == 1 else None
            elif not target:
                target = directory.match(refs)
            if current and attachment and target != "skip" and target not in transactions:
                target = None
            status = "Linked" if target in directory.objects else "Unmatched"
            if target == "skip":
                status = "Source only"
            result = dict(status=status, target=target if status == "Linked" else "")
            results[str(i)] = result
            if status != "Linked":
                if status == "Unmatched":
                    counts["unmatched"] += 1
                continue
            # Only collapse overlaps across different sheets. Preserve repeated lines in one sheet.
            fingerprint = (stable(target, interpreted) if directory.connected >= 4 else
                           stable(target, [f["label"] for f in fields], row, change.get("values", {})))
            if current:
                # Pair the nth occurrence across exports. Never consume a row twice.
                occurrences[fingerprint] += 1
                fingerprint = (fingerprint, occurrences[fingerprint])
            if not attachment and seen.setdefault(fingerprint, idx) != idx:
                result.update(status="Overlap", duplicateOf=seen[fingerprint])
                continue
            obj = directory.objects[target]
            counts["linked"] += 1
            if attachment:
                obj.setdefault("SourceAttachments", []).append(
                    dict(
                        file=report["file"],
                        **({"upload": table["upload"]} if current else {}),
                        **({"archivePath": table["archivePath"]} if "archivePath" in table else {}),
                        source=table["digest"],
                        sheet=table["sheet"],
                    )
                )
            elif extras:
                obj.setdefault("ReportFieldLines", []).append(
                    dict(
                        file=report["file"],
                        row=i + 1,
                        source=table["digest"],
                        sheet=table["sheet"],
                        rowId=uid,
                        CustomField=extras,
                    )
                )
        summaries.append(counts)
    # Master records expose one editable field per source column. Disambiguate repeated values.
    for key, obj in directory.objects.items():
        if not directory.labels[key].startswith(
            ("Customer ·", "Vendor ·", "Contact ·", "Account ·", "Item ·")
        ):
            continue
        occurrences = Counter()
        for line in obj.get("ReportFieldLines", []):
            for f in line["CustomField"]:
                origin = f["OwnBookOrigin"]
                cid = origin["columnId"]
                occurrences[cid] += 1
                if occurrences[cid] > 1:
                    f = dict(
                        f,
                        OwnBookOrigin=dict(origin, columnId=stable(cid, line["rowId"])),
                    )
                obj.setdefault("CustomField", []).append(f)
    groups["_resolution"] = dict(
        targets=directory.labels, outcomes=outcomes, reportLinks=summaries
    )
    if identities:
        groups["_resolution"]["targetIdentities"] = identities
    if directory.connected >= 4 and any(r.get("attachment") for _, r, _ in groups.get("_details", [])):
        groups["_resolution"]["attachmentTargets"] = sorted(transactions)
