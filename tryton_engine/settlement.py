"""Reconcile only explicitly connected, fully balanced sets of control lines."""

from collections import defaultdict
from decimal import Decimal


def match(get, cur, data, audit):
    cur.execute("""SELECT x.local_id,l.id,l.account,l.party,l.debit-l.credit,l.reconciliation
    FROM account_move_line l JOIN la_move x ON x.move=l.move
    JOIN account_account a ON a.id=l.account WHERE a.party_required""")
    by_txn = defaultdict(list)
    existing = defaultdict(set)
    for txn, line, account, party, value, rec in cur.fetchall():
        by_txn[txn].append((line, account, party, value))
        if rec:
            existing[rec].add(line)
    edges = defaultdict(set)
    for src, dst, *_ in data["links"]:
        edges[src].add(dst)
        edges[dst].add(src)
    groups = set()
    seen = set()
    for root in edges:
        if root in seen:
            continue
        todo = [root]
        lines = []
        while todo:
            node = todo.pop()
            if node in seen:
                continue
            seen.add(node)
            lines.extend(by_txn[node])
            todo.extend(edges[node] - seen)
        if (
            len(lines) < 2
            or len({(a, p) for _, a, p, v in lines}) != 1
            or sum((v for _, a, p, v in lines), Decimal(0))
        ):
            continue
        groups.add(frozenset(line for line, *_ in lines))
    actual = {frozenset(v) for v in existing.values()}
    if audit:
        if groups != actual:
            raise ValueError("Unmatched Tryton reconciliation")
        return
    Rec = get("account.move.reconciliation")
    Lines = get("account.move.line")
    stale = [i for i, v in existing.items() if frozenset(v) not in groups]
    if stale:
        Rec.delete(Rec.browse(stale))
    for group in groups - actual:
        Lines.reconcile(Lines.browse(sorted(group)))
    match(get, cur, data, True)
