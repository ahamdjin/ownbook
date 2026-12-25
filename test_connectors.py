import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import connectors as c


class ConnectorTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)/('a'*32)
        self.folder.mkdir()
        self.db=c.connect(':memory:')
        self.addCleanup(self.db.close)

    def check_capture(self,repo,folder):
        key=c.store(self.db,repo,folder)
        self.assertEqual(key,c.store(self.db,repo,folder))
        self.assertEqual(self.db.execute('SELECT count(*) FROM captures').fetchone()[0],1)
        self.assertEqual(self.db.execute('SELECT count(*) FROM lines').fetchone()[0],0)
        dest=folder.parent/'recovered'
        c.restore(self.db,key,dest)
        for file in folder.iterdir():
            self.assertEqual(file.read_bytes(),(dest/file.name).read_bytes())

    def test_qbo(self):
        import requests_mock
        from quickbooks.settings import INTUIT_TOKEN_URL
        with requests_mock.Mocker() as mock, patch.dict(os.environ,dict(
            QBO_CLIENT_ID='test',QBO_CLIENT_SECRET='test',QBO_REFRESH_TOKEN='test')):
            mock.post(INTUIT_TOKEN_URL,json=dict(access_token='test',refresh_token='test',expires_in=3600))
            mock.get('https://sandbox-quickbooks.api.intuit.com/v3/company/123/query',
                     json={'QueryResponse':{'Invoice':[{'Id':'12','MetaData':{'LastUpdatedTime':'2026-01-01T00:00:00Z'}}]}})
            c.qbo_export(self.folder,'123',self.folder.parent/'token',['Invoice'])
        self.check_capture(c.QBO,self.folder)

    def test_xero(self):
        import xerotrust.main as x
        auth=Mock()
        auth.get_tenants.return_value=[dict(tenantId='123',tenantName='Example')]
        with patch.object(x,'credentials_from_file',return_value=auth),patch.object(x,'Xero'),patch.dict(
                x.EXPORTS,{'Accounts':x.EXPORTS['Accounts']},clear=True),patch.object(
                x.EXPORTS['Accounts'],'items',return_value=[{'AccountID':'123'}]):
            folder=c.xero_export(self.folder,'123',self.folder.parent/'auth')
        self.check_capture(c.XERO,folder)

    def test_desktop_contract(self):
        m=dict(SnapshotId=self.folder.name,FormatVersion=2,CatalogVersion=13,ExportMode='full',
               ExportProfile='source-data-no-reports',HasUnavailableEntities=False)
        manifest=self.folder/'manifest.json'
        manifest.write_text(json.dumps(m))
        (self.folder/'Invoice.jsonl').write_text('{"RecordId":"123"}\n')
        (self.folder/'Invoice.xml').write_text('<Invoice/>')
        with patch('subprocess.run') as command:
            c.desktop_files(self.folder,'probe')
            command.assert_called_once_with(['probe','verify','--snapshot',str(self.folder)],check=True)
            self.check_capture(c.DESKTOP,self.folder)
            manifest.write_text(json.dumps(dict(m,HasUnavailableEntities=True)))
            with self.assertRaises(ValueError):
                c.desktop_files(self.folder,'probe')
