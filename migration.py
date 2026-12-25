"""Offline migration boundary. Amounts are always integral USD cents."""
import csv
import io
import json
import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

FIELDS = 'id date type reference name memo account debit credit'.split()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def calendar_day(value):
    """Normalize calendar dates before persisting or comparing them as text."""
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}(?:-[0-9]{2}-[0-9]{2}|[0-9]{4})", value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    raise ValueError("Use a valid calendar date (YYYY-MM-DD).")


def cents(raw):
    require(isinstance(raw, str) and re.fullmatch(r'-?\d{1,13}(\.\d{1,2})?', raw),
            f'Invalid dollar amount {raw!r}')
    return int(Decimal(raw) * 100)


def parse(data, adapter):
    reader = csv.reader(io.StringIO(data.decode('utf-8-sig'), newline=''), strict=True)
    group = None
    if adapter == 'grouped-v1':
        for _ in range(4):
            next(reader, None)
        header = ['', 'Date', 'Type', 'Num', 'Name', 'Memo', 'Account', 'Debit', 'Credit']
    else:
        require(adapter == 'journal-v1', 'Unknown adapter')
        header = FIELDS
    require(next(reader, None) == header, f'Expected headers {header}')
    seen = set()
    for row in reader:
        n = reader.line_num
        if not any(row):
            continue
        if adapter == 'grouped-v1':
            if row[0].strip() and not any(row[1:]):
                group = row[0].strip()
                require(group not in seen, f'Repeated group at row {n}')
                seen.add(group)
                continue
            require(group and not row[0] and len(row) == 9, f'Unknown grouped row {n}')
            row[0] = group
            row[1] = datetime.strptime(row[1], '%m/%d/%Y').date().isoformat()
        require(len(row) == 9, f'Unexpected columns at row {n}')
        key, day, kind, ref, name, memo, account, dr, cr = (v.strip() for v in row)
        require(key and kind and account, f'Missing identity, type or account at row {n}')
        require(date.fromisoformat(day).isoformat() == day, f'Invalid date at row {n}')
        debit, credit = cents(dr or '0'), cents(cr or '0')
        require(min(debit, credit) == 0 and max(debit, credit) > 0, f'Invalid posting at row {n}')
        yield (n, key, day, kind, ref, name, memo, account, debit, credit)


def verify(data, control, adapter):
    c = json.loads(control.decode('utf-8-sig'))
    require(isinstance(c['company'], str) and c['company'].strip() and c['currency'] == 'USD',
            'Company and USD required')
    start, end = map(date.fromisoformat, (c['from'], c['through']))
    entries, totals, identities = defaultdict(int), defaultdict(int), {}
    rows = list(parse(data, adapter))
    require(rows, 'No postings')
    for n, key, day, kind, ref, name, memo, account, debit, credit in rows:
        require(start <= date.fromisoformat(day) <= end, f'Outside period at row {n}')
        ident = day, kind, ref
        require(identities.setdefault(key, ident) == ident, f'Conflicting ID {key}')
        entries[key] += debit - credit
        totals[account] += debit - credit
    for key, balance in entries.items():
        require(balance == 0, f'Unbalanced {key}: {balance} cents')
    require(len(entries) == c['transactions'] and len(rows) == c['lines'], 'Count mismatch')
    expected = {a: cents(v) for a, v in c['movement'].items()}
    for a in sorted(expected.keys() | totals.keys()):
        require(expected.get(a) == totals.get(a), f'Account movement mismatch: {a}')
    if 'documents' in c:
        from relationships import verify_links
        verify_links(c,rows)
    return c, rows
