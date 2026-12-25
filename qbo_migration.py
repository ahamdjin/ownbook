"""Read-only QBO accrual reports and linked documents to a verified journal book."""

import csv
import io
import json
import os
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

from archive import ingest
from capture import verified_files
from migration import FIELDS, cents, require
from qbo_reports import compare_reports, parse_report, token
from relationships import DOCUMENTS, TARGET
import credit_groups as credits
import qbo_aging
import qbo_queries
import qbo_outcomes
import qbo_deposits
import qbo_inventory as stock

PROVIDER = "upstream/dlt-quickbooks"
LISTS = ("Account", "Customer", "Vendor")
TXNS = (
    "Invoice",
    "Payment",
    "Bill",
    "BillPayment",
    "CreditMemo",
    "VendorCredit",
    "JournalEntry",
    "Deposit",
    "Transfer",
    "SalesReceipt",
    "RefundReceipt",
    "Purchase",
    "CreditCardPayment",
)
TYPES = {token(n): n for n in TXNS}
TYPES.update(stock.TYPES)
TYPES.update(
    {
        "salestaxpayment": "SalesTaxPayment",
        "receivepayment": "Payment",
        "billpaymentcheck": "BillPayment",
        "billpaymentcreditcard": "BillPayment",
        "billpaymentcredit": "BillPayment",
        "check": "Purchase",
        "expense": "Purchase",
        "cashexpense": "Purchase",
        "refund": "RefundReceipt",
        "creditcardexpense": "Purchase",
        "creditcardcredit": "Purchase",
        "creditcardcharge": "Purchase",
        "journal": "JournalEntry",
    }
)
ROLES = {
    "Bank": "BANK",
    "Accounts Receivable": "RECEIVABLE",
    "Other Current Asset": "CURRENT_ASSET",
    "Fixed Asset": "NON_CURRENT_ASSET",
    "Other Asset": "NON_CURRENT_ASSET",
    "Accounts Payable": "PAYABLE",
    "Other Current Liability": "CURRENT_LIABILITY",
    "Credit Card": "CURRENT_LIABILITY",
    "Long Term Liability": "NON_CURRENT_LIABILITY",
    "Equity": "EQUITY",
    "Income": "OPERATING_REVENUE",
    "Other Income": "NON_OPERATING_REVENUE",
    "Expense": "OPERATING_EXPENSE",
    "Cost of Goods Sold": "DIRECT_EXPENSE",
    "Other Expense": "OTHER_EXPENSE",
}


def filename(name):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower() + ".jsonl"


def export(folder, realm, token_path, environment, start, end):
    """Use upstream rotating auth. Explicitly include inactive parties and accounts."""
    import requests
    from quickbooks import FileTokenStore, QboRefreshTokenAuth
    from quickbooks.settings import BASE_URLS, MINOR_VERSION

    require(
        re.fullmatch("[0-9]+", realm)
        and date.fromisoformat(start) <= date.fromisoformat(end)
        and all(date.fromisoformat(d).isoformat() == d for d in (start, end)),
        "Invalid QBO company or period",
    )
    require(
        all(
            os.environ.get(field)
            for field in ("QBO_CLIENT_ID", "QBO_CLIENT_SECRET", "QBO_REFRESH_TOKEN")
        ),
        "Missing QuickBooks OAuth settings",
    )
    auth = QboRefreshTokenAuth(
        client_id=os.environ["QBO_CLIENT_ID"],
        client_secret=os.environ["QBO_CLIENT_SECRET"],
        refresh_token=os.environ["QBO_REFRESH_TOKEN"],
        token_store=FileTokenStore(str(token_path)),
        session=requests.Session(),
    )
    base = f"{BASE_URLS[environment]}/v3/company/{realm}/"

    def fetch(path, **params):
        resp = requests.get(
            base + path,
            params={"minorversion": MINOR_VERSION, **params},
            headers={"Accept": "application/json"},
            auth=auth,
            timeout=60,
        )
        resp.raise_for_status()
        body = resp.json(parse_float=str)
        require("Fault" not in body, "QuickBooks returned a fault for " + path)
        return body

    def save(name, data):
        (folder / filename(name)).write_text(
            json.dumps(data, allow_nan=False) + "\n", encoding="utf-8"
        )

    save("CompanyInfo", fetch("companyinfo/" + realm)["CompanyInfo"])
    counts = {}
    for name in LISTS + TXNS:
        where = (
            "Active IN (true, false)"
            if name in LISTS
            else f"TxnDate >= '{start}' AND TxnDate <= '{end}'"
        )
        offset = 1
        with (folder / filename(name)).open("x", encoding="utf-8") as out:
            seen = set()
            while True:
                query = f"SELECT * FROM {name} WHERE {where} STARTPOSITION {offset} MAXRESULTS 1000"
                page = fetch("query", query=query)["QueryResponse"]
                if name == "CreditCardPayment" and "CreditCardPaymentTxn" in page:
                    require(name not in page, "Ambiguous credit card response")
                    page[name] = page.pop("CreditCardPaymentTxn")
                items = page.get(name, [])
                require(
                    not (
                        set(page) - {name, "startPosition", "maxResults", "totalCount"}
                    ),
                    "Unexpected query response for " + name,
                )
                require(
                    isinstance(items, list)
                    and page.get("startPosition", offset) == offset
                    and page.get("maxResults", len(items)) == len(items),
                    "Unexpected QBO page for " + name,
                )
                for item in items:
                    require(item["Id"] not in seen, "Repeated ID or page for " + name)
                    seen.add(item["Id"])
                    out.write(json.dumps(item, allow_nan=False) + "\n")
                if len(items) < 1000:
                    require(
                        page.get("totalCount", len(seen)) == len(seen),
                        "Incomplete page set for " + name,
                    )
                    break
                offset += len(items)
        counts[name] = len(seen)
    for report in ("JournalReport", "GeneralLedger"):
        save(
            report,
            fetch(
                "reports/" + report,
                start_date=start,
                end_date=end,
                accounting_method="Accrual",
                columns="tx_date,txn_type,doc_num,name,memo,account_name,debt_amt,credit_amt",
            ),
        )
    source = {
        "profile": "qbo-accrual-v1",
        "environment": environment,
        "realm": realm,
        "from": start,
        "through": end,
        "counts": counts,
    }
    (folder / "source.json").write_text(
        json.dumps(source, sort_keys=True), encoding="utf-8"
    )


def dollars(value):
    return format(Decimal(value).scaleb(-2), ".2f")


def amounts(raw):
    return cents(str(raw))


def missing_inputs(source):
    """Shared preflight for saved-backup navigation and the converter."""
    from qbo_backup import CORE
    from qbo_reads import missing_message

    if source.get("profile") != "qbo-backup-v2":
        return None
    required = CORE | {"OpeningTrialBalance", "TrialBalance"}
    if "historyFrom" in source:
        required.add("HistoryTrialBalance")
    unavailable = sorted(
        k for k in required if source.get("datasets", {}).get(k, {}).get("state") != "saved"
    )
    return missing_message(source, unavailable) if unavailable else None


def load(db, key, *, zero_rows=None):
    import qbo_reads
    from preservation import by_id, projects, reports as report_trace
    from qbo_backup import CHECKPOINTS

    files, raw, pages = {}, {}, {}
    change_responses = {}
    project_raw = {}
    individual = {}
    control_raw = {}
    control_reports = set(CHECKPOINTS) | qbo_aging.REPORTS | {"TrialBalance"}
    linked_responses = {}
    checked_lists = {*LISTS, *TXNS, "Item"}
    for n, payload in verified_files(db, key, PROVIDER):
        if "/" not in n:
            files[n] = payload
        elif n.startswith("raw/") and n.endswith(
            ("-JournalReport.json", "-GeneralLedger.json")
        ):
            try:
                raw[n] = qbo_reads.digest(json.loads(payload, parse_float=str))
            except (ValueError, UnicodeError):
                # An incomplete attempt may precede a successful response.
                pass
        elif n.startswith("raw/") and n.endswith(".json"):
            kind = n.rsplit("-", 1)[-1][:-5]
            if kind in control_reports:
                control_raw[n] = report_trace.classify(payload)
            if kind == projects.NAME:
                project_raw[n] = payload
            if kind in by_id.KINDS:
                individual[n] = payload
            if kind == "LinkedRecords":
                linked_responses[n] = payload
            if kind == "RecentChanges":
                change_responses[n] = payload
            if kind in checked_lists:
                try:
                    body = json.loads(payload, parse_float=str)
                except (ValueError, UnicodeError):
                    body = None
                pages[n] = qbo_queries.page_proof(kind, body)
    source = json.loads(files["source.json"])
    if source.get("profile") == "qbo-files-v1":
        from qbo_files import manual_input
        return (*manual_input(db, key, files, source), None)
    require(not source.get("incompleteRecords"), "Interrupted record capture. Start a new backup before importing.")
    require(
        source.get("profile") in ("qbo-accrual-v1", "qbo-backup-v2"),
        "Entity-only capture lacks reports. Recapture with --from and --through.",
    )
    require(
        re.fullmatch("[0-9]+", source["realm"])
        and source["environment"] in ("sandbox", "production"),
        "Invalid company context",
    )

    def records(name):
        return [
            json.loads(line, parse_float=Decimal)
            for line in files[filename(name)].splitlines()
        ]

    full = source["profile"] == "qbo-backup-v2"
    start = source["from"]
    if full:
        from qbo_backup import ACTIVE, ledger_windows, prior_day

        from preservation import changes, links

        if "historyFrom" in source:
            start = source["historyFrom"]
            require(start < source["from"], "Invalid historical range")
        reason = missing_inputs(source)
        if reason:
            raise ValueError(reason)
        changes.verify(files, source, change_responses)
        links.verify(files, source, linked_responses)
        by_id.verify(files, source, individual)
        projects.verify(files, source, project_raw)
        report_trace.verify_controls(source, files, control_raw)

    def query_records(name):
        items = records(name)
        if full and source.get("queryEvidence") == 1:
            info = source["datasets"].get(name, {})
            if info.get("state") == "saved":
                where = " WHERE Active IN (true, false)" if name in ACTIVE else ""
                qbo_queries.verify_pages(name, info, items, pages, where)
        return items

    entities = {}
    for name in LISTS + TXNS:
        items = query_records(name)
        require(len(items) == source["counts"][name], f"Incomplete {name} capture")
        entities[name] = {}
        for item in items:
            if full and name in TXNS:
                day = date.fromisoformat(item["TxnDate"]).isoformat()
                if not start <= day <= source["through"]:
                    continue
            uid = item["Id"]
            require(
                isinstance(uid, str)
                and uid.strip() == uid
                and uid
                and uid not in entities[name],
                f"Invalid or duplicate {name} ID",
            )
            require(
                item.get("CurrencyRef", {}).get("value", "USD") == "USD"
                and re.fullmatch(r"1(?:\.0+)?", str(item.get("ExchangeRate", 1))),
                "Foreign currency requires review",
            )
            entities[name][uid] = item
    if full:
        for extra in ("InventoryAdjustment", "Item"):
            read = query_records if extra == "Item" else records
            entities[extra] = read(extra) if filename(extra) in files else []
    (company,) = records("CompanyInfo")
    windows = [(source["from"], source["through"])]
    if full:
        windows = list(ledger_windows(source))
    void_ids = (
        {
            uid: dict(kind=kind, date=obj["TxnDate"])
            for kind in qbo_outcomes.VOID_TYPES
            for uid, obj in entities[kind].items()
            if qbo_outcomes.void_candidate(kind, obj)
        }
        if full
        else {}
    )
    journal, ledger = [], []
    nonposting = set()
    for name, target in (("JournalReport", journal), ("GeneralLedger", ledger)):
        parts = records(name)
        intervals = windows
        if full and source.get("reportWindows") == 1:
            intervals = qbo_reads.verify_windows(name, source, parts, raw, windows)
        require(len(parts) == len(intervals), "Incomplete report windows")
        for report, (first, last) in zip(parts, intervals):
            target.extend(
                parse_report(
                    report,
                    {"from": first, "through": last},
                    target is journal,
                    paired_accrual=full,
                    accounts=entities["Account"] if full else None,
                    nonposting=nonposting if full else None,
                    void_ids=void_ids,
                    zero_rows=zero_rows,
                )
            )
    compare_reports(journal, ledger)
    if full:
        source.pop("nonposting", None)
        source.pop("voided", None)
        if void_ids:
            all_txns = {}
            for kind in TXNS:
                for uid, obj in entities[kind].items():
                    require(uid not in all_txns, "Ambiguous QBO transaction ID " + uid)
                    all_txns[uid] = (kind, obj)
            source["voided"] = qbo_outcomes.exclude_voids(
                entities, all_txns, void_ids, nonposting, TYPES
            )
            nonposting = {r for r in nonposting if r[0] not in source["voided"]}
        # A single transaction may include zero and monetary lines. Only
        # classify the entire transaction as archive-only if all lines are zero.
        nonposting.difference_update((r[0], r[1], r[2]) for r in journal + ledger)
        if nonposting:
            source["nonposting"] = [
                dict(id=uid, date=day, type=kind)
                for uid, day, kind in sorted(nonposting)
            ]
        from qbo_reports import trial_balances, reconcile_checkpoint

        def checkpoint(name, day):
            reports = records(name)
            require(len(reports) == 1, "Missing or duplicate " + name)
            return trial_balances(reports[0], day)

        # Derive checks from evidence, never trust assertions in source.json.
        source.pop("history", None)
        source.pop("rollovers", None)
        opening_day = prior_day(source["from"])
        initial = checkpoint("OpeningTrialBalance", opening_day)
        ending = checkpoint("TrialBalance", source["through"])
        if "historyFrom" in source:
            require(
                not any(checkpoint("HistoryTrialBalance", prior_day(start)).values()),
                "Opening balances before captured history require review",
            )
            prior = {uid for uid, day, *_ in journal if day <= opening_day}
            require(
                (prior and min(r[1] for r in journal) == start)
                or any(r["date"] == start for r in source.get("voided", {}).values())
                or any(
                    item.get("Type") == "Inventory"
                    and item.get("InvStartDate") == start
                    for item in entities["Item"]
                ),
                "Missing historical transactions",
            )
            source["history"] = dict(
                fromDate=start,
                reportFrom=source["from"],
                asOf=opening_day,
                transactions=len(prior),
                nonzeroAccounts=sum(bool(v) for v in initial.values()),
            )
        else:
            require(
                not any(initial.values()),
                "Opening balances require an earlier start date or a reviewed opening journal",
            )
        rollovers = [
            reconcile_checkpoint(
                journal, balances, day, entities["Account"], company, label
            )
            for label, balances, day in [
                ("Opening", initial, opening_day),
                ("Ending", ending, source["through"]),
            ]
        ]
        if any(rollovers):
            source["rollovers"] = [r for r in rollovers if r]
        source["trialVerified"] = True
        if source.get("agingCheck") == 1:
            source["_aging"] = {}
            for name in qbo_aging.REPORTS:
                meta = source["datasets"].get(name, {})
                if meta.get("state") == "saved" and filename(name) in files:
                    parts = records(name)
                    if len(parts) == 1 and (
                        source.get("reportWindows") or (
                            len(meta.get("responses", [])) == 1
                            and meta["responses"][0]["params"]
                            == qbo_aging.params(name, source["through"])
                        )
                    ):
                        source["_aging"][name] = parts[0]
    return source, company["CompanyName"], entities, journal, ledger


def documents(entities, groups, used, include_credits):
    docs = {}
    reverse = defaultdict(set)
    for kind in sorted(
        DOCUMENTS | (set(credits.CREDIT_TARGET) if include_credits else set())
    ):
        customer = kind in ("Invoice", "Payment", "CreditMemo")
        party_kind = "Customer" if customer else "Vendor"
        for uid, obj in entities[kind].items():
            party_id = obj[party_kind + "Ref"]["value"]
            require(party_id in entities[party_kind], f"Unknown {party_kind} on {uid}")
            display = entities[party_kind][party_id]["DisplayName"].strip()
            doc = docs[uid] = {
                "kind": kind,
                "party": display,
                "party_id": party_id,
                "reference": str(
                    obj.get("DocNumber") or obj.get("PaymentRefNum") or ""
                ).strip(),
                "amount": dollars(amounts(obj["TotalAmt"])),
            }
            if kind in credits.CREDIT_TARGET:
                credits.credit_balance(obj, used[uid], doc)
                continue
            if kind not in TARGET:
                doc["balance"] = dollars(amounts(obj["Balance"]))
                continue
            doc["applied"] = []
            doc["unapplied"] = (
                dollars(amounts(obj["UnappliedAmt"])) if customer else "0.00"
            )
            if uid in groups:
                for target in groups[uid]["charges"]:
                    reverse[target].add(uid)
                if cents(doc["amount"]) == 0:
                    del docs[uid]
                continue
            for line in obj.get("Line", []):
                links = line.get("LinkedTxn", [])
                require(
                    len(links) == 1 and links[0]["TxnType"] == TARGET[kind],
                    f"Unsupported or ambiguous payment application on {uid}",
                )
                target = links[0]["TxnId"]
                other = entities[TARGET[kind]].get(target)
                require(
                    other is not None,
                    f"Missing or out-of-period payment target {target}",
                )
                require(
                    other[party_kind + "Ref"]["value"] == party_id,
                    f"Wrong payment party on {uid}",
                )
                doc["applied"].append(
                    {
                        "target": target,
                        "reference": str(other.get("DocNumber") or "").strip(),
                        "amount": dollars(amounts(line["Amount"])),
                    }
                )
                reverse[target].add(uid)
    if include_credits:
        credit_links = defaultdict(set)
        for payment, group in groups.items():
            for target in group["credits"]:
                credit_links[target].add(payment)
        for payment_kind, credit_kind in credits.CREDIT.items():
            for uid, obj in entities[credit_kind].items():
                supplied = [
                    link["TxnId"]
                    for link in obj.get("LinkedTxn", [])
                    if TYPES.get(token(link["TxnType"])) == payment_kind
                ]
                if supplied:
                    require(
                        len(supplied) == len(set(supplied))
                        and set(supplied) == credit_links[uid],
                        "Credit links disagree for " + uid,
                    )
    for kind in ("Invoice", "Bill"):
        for uid, obj in entities[kind].items():
            links = [
                link["TxnId"]
                for link in obj.get("LinkedTxn", [])
                if TYPES.get(token(link["TxnType"]))
                == ("Payment" if kind == "Invoice" else "BillPayment")
            ]
            require(
                len(links) == len(set(links)) and set(links) == reverse[uid],
                f"Payment links disagree for {kind} {uid}",
            )
    return docs


def tax_payments(entities, journal, ledger, txns):
    """A report pair can prove a bank-to-tax-liability posting, never a tax filing."""
    evidence = {}
    for uid in {r[0] for r in journal if token(r[2]) == "salestaxpayment"}:
        rows = [r for r in journal if r[0] == uid]
        other = [r for r in ledger if r[0] == uid]
        day = rows[0][1]
        refs = {r[6] for r in rows + other if r[6]}
        require(
            uid not in txns and len(rows) == len(other) == 2 and len(refs) <= 1
            and all(r[1] == day and token(r[2]) == "salestaxpayment" for r in rows + other),
            "Conflicting sales tax payment " + uid,
        )
        compare_reports(rows, other)
        debit, credit = sorted(rows, key=lambda r: -r[4])
        bank = entities["Account"][credit[3]]
        liability = entities["Account"][debit[3]]
        require(
            debit[4] == credit[5] > 0 and bank["AccountType"] == "Bank"
            and liability["AccountType"] == "Other Current Liability"
            and liability.get("AccountSubType") == "GlobalTaxPayable",
            "Review sales tax payment accounts " + uid,
        )
        ref = next(iter(refs), "")
        evidence[uid] = dict(kind="SalesTaxPayment", date=day, reference=ref, reportOnly=True)
        txns[uid] = ("SalesTaxPayment", dict(TxnDate=day, DocNumber=ref, TotalAmt=dollars(debit[4])))
    return evidence


def convert(db, key, *, include_credits=True, include_deposits=True):
    zero_rows = Counter()
    source, company, entities, journal, ledger = load(db, key, zero_rows=zero_rows)
    txns = {}
    file_reports = source["profile"] == "qbo-files-v1" and source.get("reportVersion") == 2
    extras = ("SalesTaxPayment", "InventoryAdjustment") if file_reports else ()
    for kind in TXNS + extras:
        for uid, obj in entities.get(kind, {}).items():
            require(uid not in txns, "Ambiguous QBO transaction ID " + uid)
            txns[uid] = (kind, obj)
    full = source["profile"] == "qbo-backup-v2"
    taxes = tax_payments(entities, journal, ledger, txns) if full and source.get("trialVerified") else {}
    inventory_moves = stock.movements(entities, journal, ledger, txns) if full else {}
    include_credits = include_credits and any(
        entities[k] for k in credits.CREDIT_TARGET
    )
    groups, used = credits.collect(entities) if include_credits else ({}, Counter())
    zero = {uid for uid in groups if amounts(txns[uid][1]["TotalAmt"]) == 0}
    expected_ids = set(txns) - zero
    journal_types = {r[0]: r[2] for r in journal}
    if expected_ids != journal_types.keys():
        gaps = []
        for uid in sorted(expected_ids - journal_types.keys())[:3]:
            gaps.append(f"{txns[uid][0]} ID {uid} missing from reports")
        for uid in sorted(journal_types.keys() - expected_ids)[:3]:
            gaps.append(f"{journal_types[uid]} ID {uid} has no matching source entry")
        raise ValueError("Missing or unsupported transactions. " + ". ".join(gaps[:3]))
    settled = {}
    if file_reports:
        for uid, (kind, obj) in txns.items():
            if kind in extras:
                (taxes if kind == "SalesTaxPayment" else inventory_moves)[uid] = obj["ReportProof"]
            if "ReportSettlement" in obj:
                settled[uid] = obj["ReportSettlement"]
                if kind in credits.CREDIT_TARGET:
                    used[uid] += cents(settled[uid]["amount"])
    docs = documents(entities, groups, used, include_credits)
    for uid, report in settled.items():
        docs[uid]["reportSettlement"] = report
    for uid, (kind, obj) in txns.items():
        require(
            not {
                str(obj.get(k, "")).strip().lower()
                for k in ("TxnStatus", "Status", "status")
            }.intersection({"void", "voided", "deleted"}),
            f"Voided or deleted {kind} {uid} requires review",
        )
    for uid in zero:
        del txns[uid]
    if zero and "nonposting" in source:
        source["nonposting"] = [r for r in source["nonposting"] if r["id"] not in zero]
    chart = {}
    roles = {}
    for account in {r[3] for r in journal}:
        info = entities["Account"][account]
        label = (info.get("FullyQualifiedName") or info["Name"]).strip()
        require(
            label and label not in roles and info["AccountType"] in ROLES,
            "Duplicate or unsupported QBO account " + account,
        )
        chart[account] = label
        roles[label] = ROLES[info["AccountType"]]
    movement = Counter()
    # Manual reports already checked each account against an independent
    # ledger or trial balance. API ledger rows carry separate transaction IDs.
    if ledger is None:
        require(source["profile"] == "qbo-files-v1", "Missing API ledger")
        for _, _, _, account, dr, cr, *_ in journal:
            movement[chart[account]] += dr - cr
    for uid, _, kind, account, dr, cr, ref, party_id, _ in ledger or () :
        actual, _ = txns[uid]
        require(
            TYPES.get(token(kind)) == actual,
            f"Wrong general ledger transaction type for {uid}",
        )
        if uid in docs:
            require(
                not ref or ref == docs[uid]["reference"],
                f"Wrong general ledger reference for {uid}",
            )
            require(
                not party_id or party_id == docs[uid]["party_id"],
                f"Wrong general ledger party for {uid}",
            )
        movement[chart[account]] += dr - cr
    lines = io.StringIO(newline="")
    writer = csv.writer(lines, lineterminator="\n")
    writer.writerow(FIELDS)
    witnessed = set()
    side_amount = Counter()
    gross = Counter()
    sale_lines = defaultdict(list)
    for uid, day, kind, account, dr, cr, ref, party_id, memo in journal:
        gross[uid] += dr
        actual, obj = txns[uid]
        if full and actual in stock.SALES:
            sale_lines[uid].append((uid, day, kind, account, dr, cr))
        require(
            TYPES.get(token(kind)) == actual and obj["TxnDate"] == day,
            f"Wrong transaction type or date {uid}",
        )
        document = docs.get(uid)
        reference = str(obj.get("DocNumber") or obj.get("PaymentRefNum") or "").strip()
        require(not ref or ref == reference, f"Wrong document reference for {uid}")
        party = ""
        if document:
            party = document["party"]
            if party_id:
                require(
                    party_id == document["party_id"], f"Wrong report party for {uid}"
                )
                witnessed.add(uid)
            role = roles[chart[account]]
            if role == (
                "RECEIVABLE"
                if actual in ("Invoice", "Payment", "CreditMemo")
                else "PAYABLE"
            ):
                side_amount[uid] += (
                    dr - cr
                    if actual in ("Invoice", "BillPayment", "VendorCredit")
                    else cr - dr
                )
        writer.writerow(
            [
                uid,
                day,
                actual,
                reference,
                party,
                memo,
                chart[account],
                dollars(dr),
                dollars(cr),
            ]
        )
    deposits = (
        qbo_deposits.reconcile(entities, journal, chart, TYPES)
        if full and include_deposits
        else {}
    )
    inventory_sales = {}
    discount_sales = {}
    item_index = None
    for uid, (kind, obj) in txns.items():
        if uid in inventory_moves or uid in deposits:
            continue
        if file_reports and kind in stock.SALES and obj.get("ReportProof"):
            proof = obj["ReportProof"]
            (inventory_sales if cents(proof["cost"]) else discount_sales)[uid] = proof
            continue
        if uid in sale_lines and gross[uid] > amounts(obj["TotalAmt"]):
            if item_index is None:
                item_index = stock.index(entities["Item"])
            proof = stock.split_sale(
                uid, kind, obj, item_index, entities["Account"], chart, sale_lines[uid]
            )
            (inventory_sales if cents(proof["cost"]) else discount_sales)[uid] = proof
            continue
        if kind not in DOCUMENTS and kind != "JournalEntry":
            expected = obj.get(
                "Amount" if kind in ("Transfer", "CreditCardPayment") else "TotalAmt"
            )
            require(
                expected is not None and gross[uid] == abs(amounts(expected)),
                f"Unexplained gross amount for {kind} {uid}",
            )
    for uid, doc in docs.items():
        require(
            uid in witnessed and side_amount[uid] == cents(doc["amount"]),
            f"Missing party or wrong receivable/payable for {uid}",
        )
    aging = None
    if source.get("agingCheck") == 1 and source["profile"] == "qbo-backup-v2":
        aging = qbo_aging.compare(docs, source, source["_aging"])
        qbo_aging.enforce(aging)
    controls = {
        "company": company,
        "currency": "USD",
        "from": source.get("history", {}).get("fromDate", source["from"]),
        "through": source["through"],
        "transactions": len(txns),
        "lines": len(journal),
        "movement": {k: dollars(v) for k, v in movement.items()},
        "documents": docs,
        **({"creditGroups": groups} if include_credits else {}),
        "qbo": {
            **({"discountSales": discount_sales} if discount_sales else {}),
            **({"taxPayments": taxes} if taxes else {}),
            **({"deposits":deposits} if deposits else {}),
            **(
                {"inventory": {"movements": inventory_moves, "sales": inventory_sales}}
                if inventory_moves or inventory_sales
                else {}
            ),
            **({"aging": aging} if aging else {}),
            **({"trialVerified": True} if source.get("trialVerified") else {}),
            **{
                k: source[k]
                for k in ("history", "rollovers", "nonposting", "voided")
                if k in source and source["profile"] == "qbo-backup-v2"
            },
            **(
                {"sample": True}
                if source.get("sample") and source.get("profile") == "qbo-backup-v2"
                else {}
            ),
            "capture": key,
            "realm": source["realm"],
            "environment": source["environment"],
            "basis": "Accrual",
            "chart": chart,
            "roles": roles,
        },
    }
    if source.get("fileReview") and full:
        from qbo_files import crosscheck, reread, INDEX
        from migration import parse
        files = dict(verified_files(db, key, PROVIDER, only={INDEX}))
        from qbo_files.open_items import check as check_open_items
        uploads = reread(db, key, files, source)
        crosscheck(uploads, controls, parse(lines.getvalue().encode(), "journal-v1"), zero_rows, entities=entities)
        check_open_items(uploads, entities, source["through"])
    if file_reports and source.get("importChecks") == 2:
        from preservation.integrity import working_details
        working_details(controls, entities)
        if source.get("_projection"):
            controls["fiscalProjection"] = source["_projection"]
        if source.get("manualAudit"):
            controls["manualAudit"] = source["manualAudit"]
            if source.get("evidenceVersion"):
                controls["evidenceVersion"] = source["evidenceVersion"]
    return lines.getvalue().encode(), json.dumps(
        controls, sort_keys=True, allow_nan=False
    ).encode()


def migrate(db, key, output):
    import book
    from setup_book import check_sources

    check_sources()
    journal, controls = convert(db, key)
    snapshot = ingest(db, "journal-v1", journal, controls)
    data = json.loads(controls)
    report = book.build(db, snapshot, data["qbo"]["roles"], output, True)
    return migration_report(key, data, report)


def migration_report(key, data, report):
    docs = data["documents"]
    remaining = {
        kind: dollars(sum(cents(d[field]) for d in docs.values() if d["kind"] == kind))
        for kind, field in [
            ("Invoice", "balance"),
            ("Bill", "balance"),
            ("Payment", "unapplied"),
            ("CreditMemo", "unapplied"),
            ("VendorCredit", "unapplied"),
        ]
    }
    return dict(
        report,
        capture=key,
        company=data["company"],
        realm=data["qbo"]["realm"],
        environment=data["qbo"]["environment"],
        period=[data["from"], data["through"]],
        history=data["qbo"].get("history"),
        rollovers=data["qbo"].get("rollovers", []),
        aging=data["qbo"].get("aging"),
        inventory=data["qbo"].get("inventory"),
        deposits=qbo_deposits.summary(data["qbo"].get("deposits")),
        archive_only_report_rows=data["qbo"].get("nonposting", []),
        voided=data["qbo"].get("voided", {}),
        basis="Accrual",
        documents=len(docs),
        allocations=sum(len(d.get("applied", [])) for d in docs.values()),
        open_invoices_usd=remaining["Invoice"],
        open_bills_usd=remaining["Bill"],
        unapplied_payments_usd=remaining["Payment"],
        customer_credit_usd=remaining["CreditMemo"],
        vendor_credit_usd=remaining["VendorCredit"],
        credit_applications=len(data.get("creditGroups", {})),
        calculated_credit_balances=[
            uid for uid, d in docs.items() if d.get("balanceSource") == "calculated"
        ],
        scope="Period journal, invoices, payments, bills, bill payments and supported credits",
        excluded=[
            "Payroll",
            "Historical deletions",
            "Non-posting data stays in archive",
        ]
        if data["qbo"].get("trialVerified")
        else [
            "Attachments",
            "Payroll",
            "Historical deletions",
            "Opening balances outside period",
        ],
        status="Verified USD journal and document links",
    )
