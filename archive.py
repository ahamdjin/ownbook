import argparse
import csv
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from migration import require, verify

ROOT = Path(__file__).resolve().parent


def connect(path):
    db = sqlite3.connect(path)
    db.executescript("""
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS sources(
        id TEXT PRIMARY KEY, adapter TEXT NOT NULL, journal BLOB NOT NULL,
        controls BLOB NOT NULL, captured TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS results(
        id TEXT PRIMARY KEY REFERENCES sources, error TEXT);
    CREATE TABLE IF NOT EXISTS lines(
        id TEXT REFERENCES sources, row_no INTEGER, txn TEXT, day TEXT, kind TEXT,
        ref TEXT, party TEXT, memo TEXT, account TEXT, debit INTEGER, credit INTEGER,
        PRIMARY KEY(id,row_no));
    """)
    return db


def digest(adapter, journal, controls):
    return hashlib.sha256(adapter.encode() + hashlib.sha256(journal).digest()
                          + hashlib.sha256(controls).digest()).hexdigest()


def ingest(db, adapter, journal, controls):
    key = digest(adapter, journal, controls)
    with db:
        db.execute('INSERT OR IGNORE INTO sources(id,adapter,journal,controls) VALUES(?,?,?,?)',
                   (key, adapter, journal, controls))
    try:
        _, rows = verify(journal, controls, adapter)
    except (ValueError, TypeError, KeyError, AttributeError, csv.Error) as error:
        with db:
            db.execute('INSERT OR IGNORE INTO results VALUES(?,?)', (key, str(error)))
        raise ValueError(f'Quarantined {key}: {error}') from error
    with db:
        added = db.execute('INSERT OR IGNORE INTO results VALUES(?,NULL)', (key,))
        if added.rowcount:
            db.executemany('INSERT INTO lines VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                           ((key, *r) for r in rows))
    return key


def read(db, key):
    source = db.execute('SELECT adapter,journal,controls FROM sources WHERE id=?', (key,)).fetchone()
    require(source and digest(*source) == key, 'Unknown snapshot or corrupted source')
    require(db.execute('SELECT error FROM results WHERE id=?', (key,)).fetchone() == (None,),
            'Snapshot has not passed verification')
    c, rows = verify(source[1], source[2], source[0])
    if 'xero' in c:
        from xero_migration import translate
        require(translate(db,c['xero']['capture'])[:2] == source[1:],
                'Xero capture differs from normalized snapshot')
    if 'qbo' in c:
        from qbo_migration import convert
        require(convert(db,c['qbo']['capture'],include_credits='creditGroups' in c,
                        include_deposits='deposits' in c['qbo']) == source[1:],
                'QBO capture differs from normalized snapshot')
    stored = db.execute('SELECT * FROM lines WHERE id=? ORDER BY row_no', (key,))
    require([r[1:] for r in stored] == rows, 'Stored postings differ from original')
    return c, rows


def render(db, key, output):
    c, rows = read(db, key)
    payload = json.dumps([key, c, rows]).replace('<', r'\u003c')
    html = (ROOT/'viewer.html').read_text().replace('/*SNAPSHOT*/', payload)
    with output.open('x', encoding='utf-8') as f:
        f.write(html)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('journal', type=Path)
    parser.add_argument('controls', type=Path)
    parser.add_argument('--adapter', choices=['journal-v1','grouped-v1'], default='journal-v1')
    parser.add_argument('--database', type=Path, default=ROOT/'data'/'archive.sqlite')
    parser.add_argument('--view', type=Path)
    args = parser.parse_args()
    args.database.parent.mkdir(exist_ok=True, parents=True)
    db = connect(args.database)
    try:
        key = ingest(db, args.adapter, args.journal.read_bytes(), args.controls.read_bytes())
        print('Snapshot', key)
        if args.view:
            render(db, key, args.view)
    except (ValueError, OSError) as e:
        parser.exit(1, str(e)+'\n')
    finally:
        db.close()
