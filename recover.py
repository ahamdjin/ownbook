"""Recover byte-for-byte inputs from either accepted or quarantined snapshots."""
import argparse
import os
import sqlite3
from pathlib import Path
from archive import digest, require


def recover(db, key, directory):
    row = db.execute('SELECT adapter,journal,controls FROM sources WHERE id=?', (key,)).fetchone()
    require(row and digest(*row) == key, 'Unknown snapshot or damaged source')
    directory.mkdir(mode=0o700)
    for name, data in zip(('journal.csv', 'controls.json'), row[1:]):
        with (directory/name).open('xb') as out:
            out.write(data)


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('database', type=Path)
    parser.add_argument('id')
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    db = sqlite3.connect(args.database.resolve().as_uri()+'?mode=ro', uri=True)
    try:
        recover(db, args.id, args.directory)
    finally:
        db.close()
