import unittest
import tempfile
from pathlib import Path
from archive import ROOT, connect, ingest, read, render

J = (ROOT/'examples/journal.csv').read_bytes()
C = (ROOT/'examples/controls.json').read_bytes()


class Tests(unittest.TestCase):
    def setUp(self):
        self.db = connect(':memory:')
        self.addCleanup(self.db.close)

    def load(self, data=J, controls=C):
        return ingest(self.db, 'journal-v1', data, controls)

    def test_repeat_and_version(self):
        first = self.load()
        self.assertEqual(first, self.load())
        self.assertEqual(len(read(self.db, first)[1]), 13)
        self.assertNotEqual(first, self.load(J.replace(b'Site survey',b'Field survey')))
        self.assertEqual(self.db.execute('SELECT count(*) FROM lines').fetchone()[0], 26)

    def test_quarantine(self):
        for data in [J.replace(b'2350',b'2351',1), J.replace(b'2350',b'1.001'),
                     J.replace(b'Checking',b'Reserve'), J.replace(b'2026-12',b'2027-01'),
                     J.replace(b'T106',b'T101'), J+b'Total,100\n',
                     b'\n'.join(J.splitlines()[:-2]), J+J.splitlines()[-1]]:
            with self.subTest(data=data[-15:]), self.assertRaises(ValueError):
                self.load(data)
        self.assertEqual(self.db.execute('SELECT count(*) FROM sources').fetchone()[0],8)
        self.assertEqual(self.db.execute('SELECT count(*) FROM lines').fetchone()[0],0)

    def test_grouped_memo(self):
        data=b'Example\nJournal\nDec\n\n,Date,Type,Num,Name,Memo,Account,Debit,Credit\n'
        for i,line in enumerate(J.splitlines()[1:]):
            key,day,rest=line.split(b',',2)
            if not i or key!=last:
                data+=key+b'\n'
            last=key
            data+=b',12/'+day[-2:]+b'/2026,'+rest+b'\n'
        key=ingest(self.db,'grouped-v1',data,C)
        rows=read(self.db,key)[1]
        self.assertEqual(len([r for r in rows if r[6]=='Total for December work']),2)

    def test_detect_tamper(self):
        key=self.load()
        self.db.execute("UPDATE lines SET memo='changed'")
        with self.assertRaisesRegex(ValueError,'differ'):
            read(self.db,key)
        self.db.execute("UPDATE sources SET controls=x'01'")
        with self.assertRaisesRegex(ValueError,'corrupted'):
            read(self.db,key)

    def test_view(self):
        key=self.load(J.replace(b'Founders',b'</script><script>bad'))
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'out.html'
            render(self.db,key,path)
            self.assertNotIn('</script><script>bad',path.read_text())
            with self.assertRaises(FileExistsError):
                render(self.db,key,path)

    def test_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'books.sqlite'
            db=connect(path)
            key=ingest(db,'journal-v1',J,C)
            db.close()
            db=connect(path)
            self.assertEqual(len(read(db,key)[1]),13)
            db.close()

    def test_recovery(self):
        from recover import recover
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'recovered'
            recover(self.db,self.load(),path)
            self.assertEqual((path/'journal.csv').read_bytes(),J)
            self.assertEqual((path/'controls.json').read_bytes(),C)
