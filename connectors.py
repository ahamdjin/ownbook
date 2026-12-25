"""Capture source data. Explicit QBO migration requires matching reports and document evidence."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile

from archive import ROOT, connect, require
from capture import APPLICATION, DESKTOP_IIF, IIF_LABEL, LEGACY_IIF, PREVIOUS_IIF, identity, restore, verified_files

PINS = dict(line.split() for line in (ROOT/'upstream.lock').read_text().splitlines())
QBO, DESKTOP, XERO = ('upstream/'+s for s in ('dlt-quickbooks','qbd-exporter','xerotrust'))
os.environ['RUNTIME__DLTHUB_TELEMETRY'] = 'false'
# Prevent imports from generating cache files in the pinned checkouts.
if __name__=='__main__':
    sys.dont_write_bytecode=True
sys.path[:0] = [str(ROOT/QBO/'sources'), str(ROOT/XERO/'src')]


def check(repo):
    def git(*args):
        return subprocess.check_output(['git','-C',str(ROOT/repo),*args], text=True).strip()
    require(git('rev-parse','HEAD') == PINS[repo] and not git('status','--porcelain','-uno'),
            'Missing pin or modified upstream checkout: '+repo)


def qbo_export(folder, realm, token, entities=None, environment='sandbox'):
    from quickbooks import quickbooks
    require(re.fullmatch(r'[0-9]+',realm), 'Invalid company ID')
    src = quickbooks(client_id=os.environ['QBO_CLIENT_ID'],
        client_secret=os.environ['QBO_CLIENT_SECRET'],
        refresh_token=os.environ['QBO_REFRESH_TOKEN'], realm_id=realm,
        environment=environment, token_store_path=str(token),entities=entities)
    for name, resource in src.resources.selected.items():
        with (folder/(name+'.jsonl')).open('x',encoding='utf-8') as f:
            for record in resource:
                f.write(json.dumps(record,allow_nan=False)+'\n')
    (folder/'source.json').write_text(json.dumps(dict(realm=realm,environment=environment)))


def xero_export(folder, tenant, auth):
    from xerotrust.main import cli
    cli.main(args=['--auth',str(auth),'export','--tenant',tenant,'--path',str(folder),
                   '--split','none'],standalone_mode=False)
    dirs = list(folder.iterdir())
    require(len(dirs)==1 and dirs[0].is_dir(), 'Expected one Xero tenant')
    return dirs[0]


def desktop_files(folder, exe):
    require(re.fullmatch('[a-fA-F0-9]{32}',folder.name),'Invalid desktop snapshot name')
    subprocess.run([str(exe),'verify','--snapshot',str(folder)],check=True)
    m = json.loads((folder/'manifest.json').read_bytes().decode('utf-8-sig'))
    require(m['SnapshotId']==folder.name and m['FormatVersion']==2 and
            m['CatalogVersion']==13 and m['ExportMode']=='full' and
            m['ExportProfile']=='source-data-no-reports' and
            not (m.get('QueryScope') or {}).get('DateFilter'), 'Unsupported snapshot')
    require(m['HasUnavailableEntities'] is False, 'Unavailable datasets require review')


def inventory(repo, folder):
    """Calculate the same validated file inventory for storage and linked backups."""
    files = []
    for path in sorted(folder.rglob('*')):
        require(not path.is_symlink(), 'Unexpected symlink')
        if not path.is_file():
            continue
        allowed = {QBO:{'source.json'},XERO:{'latest.json','tenant.json'},DESKTOP:{'manifest.json'}}
        if repo in (DESKTOP_IIF, PREVIOUS_IIF, LEGACY_IIF):
            require(path.relative_to(folder).as_posix() in {
                'original.iif','review.json','account.jsonl','class.jsonl','customer.jsonl','vendor.jsonl','item.jsonl'
            }, 'Unexpected IIF capture file')
        elif repo == QBO:
            from portable import allowed as permitted
            require(permitted(path.relative_to(folder).as_posix()), 'Unexpected file in capture directory')
        elif repo == XERO:
            from portable import allowed as permitted
            require(permitted(path.relative_to(folder).as_posix(), XERO), "Unexpected Xero upload")
        elif not (path.name in allowed[repo] or path.suffix=='.jsonl' or
                (repo==DESKTOP and path.suffix=='.xml')):
            raise ValueError('Unexpected file in capture directory')
        count = None
        if path.suffix=='.jsonl':
            from xerotrust.jsonl import jsonl_stream
            count = 0
            for row in jsonl_stream([path]):
                require(isinstance(row,dict),'Expected a JSON object')
                count += 1
        with path.open('rb') as src:
            sha = hashlib.file_digest(src,'sha256').hexdigest()
        files.append((path.relative_to(folder).as_posix(),sha,count))
    if repo in (DESKTOP_IIF, PREVIOUS_IIF, LEGACY_IIF):
        require(any(n == 'original.iif' for n, _, _ in files), 'Missing original IIF file')
    else:
        require(any(x[2] for x in files) or (repo==QBO and any(n.startswith('raw/') for n,_,_ in files)), 'No source records')
    return files


def store(db, repo, folder, *, revision=None, expected=None):
    """Store the exact connector files, atomically, in a separate raw layer."""
    db.executescript('''
      CREATE TABLE IF NOT EXISTS captures(
        id TEXT PRIMARY KEY, repo TEXT, revision TEXT, captured TEXT DEFAULT CURRENT_TIMESTAMP);
      CREATE TABLE IF NOT EXISTS artifacts(
        capture TEXT REFERENCES captures, file TEXT, sha256 TEXT, records INTEGER,
        payload BLOB NOT NULL, PRIMARY KEY(capture,file));
    ''')
    revision = revision or PINS[repo]
    files = inventory(repo, folder)
    key = identity(repo,revision,files)
    if repo == DESKTOP_IIF and expected is None:
        # A new display name must not duplicate an identical, verified legacy capture.
        for previous in (PREVIOUS_IIF, LEGACY_IIF):
            old = identity(previous, revision, files)
            if db.execute('SELECT 1 FROM captures WHERE id=?', (old,)).fetchone():
                for _ in verified_files(db, old, previous):
                    pass
                return old
    require(not expected or key == expected, 'Backup record counts disagree')
    with db:
        added = db.execute('INSERT OR IGNORE INTO captures(id,repo,revision) VALUES(?,?,?)',
                           (key,repo,revision))
        if added.rowcount:
            for filename,sha,count in files:
                payload = (folder/filename).read_bytes()
                require(hashlib.sha256(payload).hexdigest()==sha,'Source changed during capture')
                db.execute('INSERT INTO artifacts VALUES(?,?,?,?,?)',(key,filename,sha,count,payload))
        else:
            for _ in verified_files(db, key, repo):
                pass
    return key


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser()
    parser.add_argument('--database',type=Path,default=ROOT/'data/archive.sqlite')
    cmd=parser.add_subparsers(dest='action',required=True)
    cmd.add_parser('check')
    cmd.add_parser('list')
    p=cmd.add_parser('restore')
    p.add_argument('capture')
    p.add_argument('directory',type=Path)
    p=cmd.add_parser('qbo')
    p.add_argument('realm')
    p.add_argument('--production',action='store_true')
    p.add_argument('--from',dest='start')
    p.add_argument('--through')
    p.add_argument('--book',type=Path)
    p=cmd.add_parser('qbo-backup',help='Preserve full available history and capture dated reports')
    p.add_argument('realm')
    p.add_argument('--from',dest='start',required=True)
    p.add_argument('--through',required=True)
    p.add_argument('--zip',type=Path)
    cmd.add_parser('qbo-interrupted')
    p=cmd.add_parser('qbo-recover')
    p.add_argument('run')
    p.add_argument('--zip',type=Path)
    p=cmd.add_parser('qbo-retry-files')
    p.add_argument('realm')
    p.add_argument('capture')
    p.add_argument('--zip',type=Path)
    p=cmd.add_parser('qbo-pack',aliases=['pack'])
    p.add_argument('capture')
    p.add_argument('zip',type=Path)
    p=cmd.add_parser('qbo-unpack',aliases=['unpack'])
    p.add_argument('capture')
    p.add_argument('zip',type=Path)
    p=cmd.add_parser('qbo-migrate')
    p.add_argument('capture')
    p.add_argument('book',type=Path)
    p=cmd.add_parser('xero')
    p.add_argument('tenant')
    p.add_argument('--auth',type=Path,required=True)
    p=cmd.add_parser('desktop-iif',help=f'{IIF_LABEL} · archive and index lists only')
    p.add_argument('file',type=Path)
    p=cmd.add_parser('desktop')
    p.add_argument('snapshot',type=Path)
    a=parser.parse_args()
    if a.action=='check':
        for repo in PINS:
            check(repo)
            print(repo,PINS[repo])
        from quickbooks import quickbooks
        from xerotrust.main import cli
        require(callable(quickbooks) and callable(cli), 'Missing connector entry point')
        print('Python imports OK. Desktop verification requires the Windows build.')
        return
    a.database.parent.mkdir(parents=True,exist_ok=True)
    with closing(connect(a.database)) as db:
        return run_command(a, db)


def run_command(a, db):
    if a.action=='desktop-iif':
        from migration_extras import desktop_lists
        with tempfile.TemporaryDirectory(dir=a.database.parent) as tmp:
            provider,revision,report=desktop_lists(a.file,Path(tmp))
            key=store(db,provider,Path(tmp),revision=revision)
        print(json.dumps(dict(application=APPLICATION, provider="QuickBooks Desktop IIF", capture=key,**report),indent=2))
        return
    if a.action in ('qbo-unpack','unpack'):
        from portable import import_zip
        print(import_zip(db,a.zip,a.capture))
        return
    if a.action=='qbo-interrupted':
        from qbo_recovery import pending
        print(json.dumps(pending(db), indent=2))
        return
    if a.action in ('qbo-backup','qbo-pack','pack','qbo-recover','qbo-retry-files'):
        from portable import write_zip
        if a.action in ('qbo-recover','qbo-retry-files'):
            from qbo_recovery import recover,retry_files
            if a.action=='qbo-recover':
                key,meta=recover(db,a.run)
            else:
                key,meta=retry_files(db,a.capture,a.realm,a.database.parent/f'sandbox-{a.realm}.token')
            print(json.dumps(dict(capture=key,blocked=meta['blocked'],documents=meta['documents'],
                                  incompleteRecords=bool(meta.get('incompleteRecords')))))
        elif a.action=='qbo-backup':
            from qbo_backup import backup
            key,meta=backup(db,a.realm,'sandbox',a.start,a.through,a.database.parent/f'sandbox-{a.realm}.token')
            print(json.dumps(dict(capture=key,blocked=meta['blocked'],documents=meta['documents'])))
        else:
            key=a.capture
        if a.zip:
            with tempfile.TemporaryDirectory(dir=a.zip.parent) as tmp:
                staged=Path(tmp)/'archive.zip'
                with staged.open('xb') as out:
                    write_zip(db,key,out)
                os.link(staged,a.zip)
        return
    if a.action=='qbo-migrate':
        from qbo_migration import migrate
        print(json.dumps(migrate(db,a.capture,a.book),indent=2))
        return
    if a.action=='list':
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='captures'").fetchone():
            for r in db.execute('SELECT captures.id,repo,captured,sum(records) FROM captures JOIN artifacts ON capture=captures.id GROUP BY captures.id'):
                key, repo, captured, records = r
                label = IIF_LABEL if repo in (DESKTOP_IIF, PREVIOUS_IIF, LEGACY_IIF) else repo
                print('Unchecked', key, label, captured, records)
        return
    if a.action=='restore':
        return restore(db,a.capture,a.directory)
    repo={'qbo':QBO,'xero':XERO,'desktop':DESKTOP}[a.action]
    check(repo)
    with tempfile.TemporaryDirectory(dir=a.database.parent) as temp:
        folder=Path(temp)
        if repo==QBO:
            require(re.fullmatch('[0-9]+',a.realm),'Invalid company ID')
            env='production' if a.production else 'sandbox'
            token=a.database.parent/f'{env}-{a.realm}.token'
            if a.start or a.through or a.book:
                require(a.start and a.through,'Supply both --from and --through for a QBO migration')
                from qbo_migration import export
                export(folder,a.realm,token,env,a.start,a.through)
            else:
                qbo_export(folder,a.realm,token,environment=env)
        elif repo==XERO:
            folder=xero_export(folder,a.tenant,a.auth.resolve())
        else:
            folder=a.snapshot.resolve()
            desktop_files(folder,ROOT/DESKTOP/'bin/Release/net10.0-windows/QuickBooksProbe.exe')
        key=store(db,repo,folder)
        print('Source capture',key,flush=True,file=sys.stderr if repo==QBO and a.book else sys.stdout)
        if repo==QBO and a.book:
            from qbo_migration import migrate
            print(json.dumps(migrate(db,key,a.book),indent=2))


if __name__=='__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, sqlite3.Error) as exc:
        sys.exit(f'Operation stopped. {exc}')
