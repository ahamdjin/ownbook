"""Compare supplied transaction details within each group of equal postings."""

from collections import defaultdict, deque
from itertools import chain

from migration import require
from qbo_migration import TYPES
from qbo_reports import token


def label(value):
    return " ".join(value.split()).casefold()


def party_names(entities, uid, kind, display):
    """Use only the linked customer's actual names, never a suffix guess."""
    names = {label(display)} if display else set()
    if entities and display:
        obj = entities.get(kind, {}).get(uid, {})
        for side in ("Customer", "Vendor"):
            ref = obj.get(side + "Ref") or {}
            party = entities.get(side, {}).get(ref.get("value"), {})
            for field in ("DisplayName", "FullyQualifiedName"):
                if party.get(field):
                    names.add(label(party[field]))
    return frozenset(names)


class Identities:
    """Index the journal once. Each report must consume each posting only once."""

    def __init__(self, lines, *, entities=None, explicit_ids=None):
        self.source = defaultdict(list)
        self.positions = defaultdict(list)
        for i, (uid, date, kind, ref, party, _, account, dr, cr) in enumerate(lines):
            self.positions[date, account, dr, cr].append(i)
            names = party_names(entities, uid, kind, party)
            source_id = uid if explicit_ids is None or uid in explicit_ids else ""
            self.source[date, account, dr, cr].append((source_id, kind, ref, names))

    def check(self, supplied, title, *, evidence=None):
        # Amounts and multiplicities have already been compared in both directions.
        for key, rows in supplied.items():
            expected = self.source[key]
            slots = match_group(expected, rows, title)
            if evidence is None:
                continue
            for slot, idx in slots.items():
                row = rows[idx]
                fields = ("clr", "cleared", "isreconciled", "reconciled", "memo", "name", "payee")
                fields += ("_references", "quantity", "qty", "price", "unitamount", "lineamount", "discountrate",
                           "discount", "discountamount", "taxamount")
                extra = {k: row[k] for k in fields if row.get(k)}
                if not extra:
                    continue
                target = evidence[self.positions[key][slot]]
                if len(expected) > 1:
                    # A valid assignment of equal postings isn't proof of a unique payee or flag.
                    possible = choices(row, expected, range(len(expected)))
                    if next(possible, None) is not None and next(possible, None) is not None:
                        require(not any(k in extra for k in (*fields[:4], "_references")),
                                "Ambiguous bank flag or reference in General Ledger. Include transaction IDs.")
                        continue
                target["_ledger"] = extra


def match_group(expected, rows, title):
    slots = {}
    by_id, by_ref = defaultdict(list), defaultdict(list)
    for idx, (uid, _, ref, _) in enumerate(expected):
        by_id[uid].append(idx)
        by_ref[ref].append(idx)
    free = {}

    def candidates(row):
        if row.get("id"):
            indices = chain(by_id[row["id"]], by_id[""])
        elif row.get("ref"):
            indices = by_ref[row["ref"]]
        else:
            indices = range(len(expected))
        return choices(row, expected, indices)

    for idx, row in enumerate(rows):
        # Occupied slots never become free. Repeated rows can resume
        # scanning at the last free slot instead of starting over.
        signature = tuple(row.get(k) for k in ("id", "type", "ref", "name"))
        if signature not in free:
            free[signature] = candidates(row)
        available = next((slot for slot in free[signature] if slot not in slots), None)
        if available is not None:
            slots[available] = idx
            continue
        # Blank cells in exports contribute no evidence. Reassign a prior
        # partial match if a later line identifies a specific document.
        queue = deque([idx])
        parent = {idx: None}
        found = False
        visited = set()
        while queue and not found:
            i = queue.popleft()
            pattern = tuple(rows[i].get(k) for k in ("id", "type", "ref", "name"))
            if pattern in visited:
                continue
            visited.add(pattern)
            for slot in candidates(rows[i]):
                if slot not in slots:
                    while True:
                        slots[slot] = i
                        if parent[i] is None:
                            break
                        i, slot = parent[i]
                    found = True
                    break
                occupant = slots[slot]
                if occupant not in parent:
                    parent[occupant] = (i, slot)
                    queue.append(occupant)
        require(
            found,
            f"{title} disagrees with the journal at {row['_title']} row {row['_row']}. "
            "Check the transaction ID, type, document number and customer or vendor.",
        )

    return slots


ADVANCES = {"prepayment": "Purchase", "vendorprepayment": "Purchase",
            "supplierprepayment": "Purchase", "customerprepayment": "Deposit"}


def choices(row, expected, indices):
    uid = row.get("id")
    label_type = token(row.get("type", ""))
    typ = ADVANCES.get(label_type) or TYPES.get(label_type)
    ref = row.get("ref")
    name = label(row.get("name", ""))
    for slot in indices:
        source_id, kind, number, parties = expected[slot]
        if uid and source_id and uid != source_id:
            continue
        if row.get("type") and typ != kind:
            continue
        if ref and ref != number:
            continue
        if name and parties and name not in parties:
            continue
        yield slot
