"""Exercise production routing through the local API with no external transport."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests

from tests.test_qbo_backup import ENV, START, END, FILE, Source, api, b, crm, response, server


class ProductionRehearsal(unittest.TestCase):
    def test_confirm_capture_and_refresh(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "books"
        source = Source()
        tokens = []
        calls = []

        def offline(request, **kwargs):
            url = urlsplit(request.url)
            self.assertEqual(url.scheme, "https")
            if url.hostname == "oauth.platform.intuit.com":
                self.assertEqual(request.method, "POST")
                self.assertEqual(url.path, "/oauth2/v1/tokens/bearer")
                tokens.append(parse_qs(request.body)["refresh_token"][0])
                return response(dict(access_token="test-access", expires_in=3600,
                                     refresh_token="rotated", token_type="bearer"))
            self.assertEqual(request.headers["Authorization"], "Bearer test-access")
            calls.append(url.path)
            if request.url == "https://qb.api.intuit.com/graphql":
                return response({"data":{"projectManagementProjects":{"edges":[]}}})
            self.assertEqual(url.hostname, "quickbooks.api.intuit.com")
            self.assertEqual(request.method, "GET")
            if url.path == "/manage/entitlements/v3/123":
                return source("entitlements", {}, request.headers["Accept"])
            prefix = "/v3/company/123/"
            self.assertTrue(url.path.startswith(prefix))
            params = {k:v[0] for k,v in parse_qs(url.query).items()}
            return source(url.path[len(prefix):], params, request.headers["Accept"])

        with (
            patch.dict(os.environ, ENV, OWNBOOK_QBO_ENVIRONMENT="production"),
            patch.object(b, "_sandbox", None),
            patch.object(b, "signed_file", return_value=FILE),
            patch.object(crm, "KEY", folder.parent / "offline.key"),
            patch.object(requests.adapters.HTTPAdapter, "send", side_effect=offline),
            server.serve(folder) as port,
        ):
            setup = api.issue(folder, "setup", "provision")
            def call(route, body=None, status=None):
                return server.http(port, setup, "/imports/" + route, body, status)

            self.assertEqual(call("connection")["environment"], "production")
            dates = {"from": START, "through": END}
            call("backup", dates, 400)
            call("backup", dict(dates, environment="sandbox"), 400)
            self.assertEqual(tokens + calls, [])
            confirmed = dict(dates, environment="production")
            saved = call("backup", confirmed)
            receipt = call("review/" + saved["id"])["receipt"]
            self.assertEqual(receipt["documents"]["saved"], 5)
            self.assertTrue(call("download/" + saved["id"]).startswith(b"PK"))
            self.assertIn("/v3/company/123/query", calls)
            self.assertIn("/manage/entitlements/v3/123", calls)
            self.assertEqual(call("verify/" + saved["id"], {})["journals"], 5)
            self.assertTrue((folder / "imports/production-123.token").is_file())
            self.assertFalse((folder / "imports/sandbox-123.token").exists())
            call("backup", confirmed)
            self.assertEqual(tokens, ["mock", "rotated"])
