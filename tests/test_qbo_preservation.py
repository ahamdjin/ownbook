"""Test source-specific permissions, older backups and alternate ledger exports."""

import io
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import archive
import import_review
import portable
import qbo_backup as b
from qbo_features import parse_features
from tests.test_qbo_backup import END, ENV, FILE, START, Source, response
from tests.test_qbo_reads import failure


class Preserve(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(closing(archive.connect(self.root / "db.sqlite")))
        self.original_file = b.signed_file
        self.enterContext(patch.object(b, "signed_file", return_value=FILE))
        self.src = Source()

    def save(self, get):
        folder = self.root / "source"
        folder.mkdir()
        info = b.Capture(folder, "123", "sandbox", START, END, get).run()
        return b.c.store(self.db, b.c.QBO, folder), info

    def test_old_manifest_preserves_links_and_reports_skipped_pdfs(self):
        with patch.object(
            b, "PDF_TYPES", tuple(t for t in b.PDF_TYPES if t != "Payment")
        ):
            key, info = self.save(self.src)
        self.assertEqual(info["documents"], dict(saved=4, requested=4))
        out = io.BytesIO()
        portable.write_zip(self.db, key, out)
        with closing(archive.connect(self.root / "restore.sqlite")) as restored:
            portable.import_zip(restored, out, key)
            r = import_review.review(restored, key)["receipt"]
            self.assertEqual(
                r["documentCoverage"]["Payment"],
                dict(saved=0, notRequested=1, unavailable=0),
            )
            (item,) = r["documentErrors"]
            self.assertEqual(item["links"][0]["title"], "P1")
            self.assertEqual(item["index"], 5)
            with self.assertRaisesRegex(ValueError, "Unknown document"):
                import_review.source_documents.download(restored, key, item["index"])
            self.assertEqual(
                import_review.verify_workspace(restored, key, self.root)["journals"], 5
            )

    def test_different_permissions(self):
        def restricted(path, params, *extra):
            if path in ("entitlements", "payment/12/pdf"):
                raise failure(403)
            return self.src(path, params, *extra)

        key, info = self.save(restricted)
        self.assertIn("Entitlements", info["blocked"])
        r = import_review.review(self.db, key)["receipt"]
        self.assertEqual(
            r["documentCoverage"]["Payment"],
            dict(saved=0, notRequested=0, unavailable=1),
        )
        self.assertEqual(r["documentErrors"][0]["reason"], "HTTP 403")
        self.assertNotIn("secret", str(r))
        self.assertEqual(
            import_review.verify_workspace(self.db, key, self.root)["journals"], 5
        )

    def test_xml_feature_list_and_invalid_envelopes(self):
        obj = parse_features(
            b'<EntitlementsResponse xmlns="urn:example"><Entitlement id="1"><name>Class</name><term>Off</term></Entitlement><Entitlement id="2"><name>Location</name><term>On</term></Entitlement></EntitlementsResponse>',
            False,
        )
        self.assertEqual([f["@id"] for f in obj["Entitlement"]], ["1", "2"])
        for xml in [
            b"<!DOCTYPE e><EntitlementsResponse/>",
            b"<EntitlementsResponse>",
            b"<EntitlementsResponse><QboCompany>false</QboCompany></EntitlementsResponse>",
            b"<html/>",
        ]:
            with self.assertRaises(ValueError):
                parse_features(xml, False)
        self.assertEqual(
            parse_features(b'{"EntitlementsResponse":{"PlanName":"Test"}}', True)[
                "PlanName"
            ],
            "Test",
        )

    def test_same_host_management_read(self):
        with (
            patch.dict("os.environ", ENV),
            patch.object(b, "QboRefreshTokenAuth"),
            patch.object(b.requests.Session, "get", autospec=True, return_value=response(b"")) as get,
        ):
            client = b.connection("123", "sandbox", self.root / "token")
            self.addCleanup(client.close)
            client("entitlements", {}, "application/xml")
            pool = get.call_args.args[0]
            self.assertEqual(
                get.call_args.args[1],
                "https://sandbox-quickbooks.api.intuit.com/manage/entitlements/v3/123",
            )
            self.assertEqual(get.call_args.kwargs["params"], {})
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
            client("payment/12/pdf", {}, "application/pdf")
            self.assertIs(get.call_args.args[0], pool)
            self.assertEqual(
                get.call_args.args[1],
                "https://sandbox-quickbooks.api.intuit.com/v3/company/123/payment/12/pdf",
            )

    def test_alternate_ledger_and_original_bytes(self):
        def alternative(path, params, *extra):
            if path == "reports/GeneralLedger":
                raise failure(404)
            if path == "reports/GeneralLedgerDetail":
                data = self.src("reports/GeneralLedger", params).json()
                data["Header"]["ReportName"] = "GeneralLedgerDetail"
                return response(data)
            return self.src(path, params, *extra)

        key, info = self.save(alternative)
        gl = info["datasets"]["GeneralLedger"]
        self.assertEqual(
            [r["endpoint"] for r in gl["responses"]],
            ["reports/GeneralLedger", "reports/GeneralLedgerDetail"],
        )
        self.assertEqual(gl["windows"][0]["path"], gl["responses"][1]["path"])
        self.assertEqual(
            import_review.verify_workspace(self.db, key, self.root)["journals"], 5
        )

    def test_summary_is_never_substituted_for_detail(self):
        def summary(path, params, *extra):
            if path == "reports/GeneralLedgerDetail":
                raise failure(404)
            if path == "reports/GeneralLedger":
                body = self.src(path, params).json()
                body["Columns"]["Column"] = []
                return response(body)
            return self.src(path, params, *extra)

        key, info = self.save(summary)
        gl = info["datasets"]["GeneralLedger"]
        self.assertEqual(gl["windows"][0]["path"], gl["responses"][-2]["path"])
        with self.assertRaisesRegex(ValueError, "columns"):
            import_review.verify_workspace(self.db, key, self.root)

    def test_intercepted_transport_with_rotated_token(self):
        import re
        from urllib.parse import parse_qsl, urlsplit
        import requests_mock
        from quickbooks.settings import INTUIT_TOKEN_URL
        from tests.test_qbo import URL

        token = self.root / "test.token"
        storage = "https://fixture.intuit.com/attachment"
        self.src.rows["Attachable"][0]["TempDownloadUri"] = storage

        def serve(req, ctx):
            url = urlsplit(req.url)
            if req.url == storage:
                self.assertNotIn("Authorization", req.headers)
                return FILE
            self.assertEqual(req.headers["Authorization"], "Bearer offline-token")
            if url.path == "/manage/entitlements/v3/123":
                self.assertFalse(url.query)
                return self.src("entitlements", {}, req.headers["Accept"]).content
            self.assertTrue(req.url.startswith(URL))
            params = dict(parse_qsl(url.query))
            self.assertEqual(params.pop("minorversion"), str(b.MINOR_VERSION))
            path = url.path.removeprefix("/v3/company/123/")
            return self.src(path, params, req.headers["Accept"]).content

        with (
            requests_mock.Mocker() as network,
            patch.dict("os.environ", ENV),
            patch.object(b, "signed_file", self.original_file),
        ):
            network.post(
                INTUIT_TOKEN_URL,
                json={
                    "access_token": "offline-token",
                    "refresh_token": "offline-rotated",
                    "expires_in": 3600,
                },
            )
            project_url = "https://qb-sandbox.api.intuit.com/graphql"

            def projects(req, ctx):
                self.assertEqual(req.headers["Authorization"], "Bearer offline-token")
                self.assertFalse(urlsplit(req.url).query)
                payload = req.json()
                self.assertTrue(payload["query"].startswith("query Projects("))
                self.assertNotIn("mutation", payload["query"])
                self.assertEqual(payload["variables"], {"first": 50, "after": None})
                return {"data": {"projectManagementProjects": {
                    "edges": [{"node": {"id": "81", "name": "New site"}}],
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                }}}

            network.post(project_url, json=projects)
            network.get(re.compile("^https://"), content=serve)
            key, info = b.backup(self.db, "123", "sandbox", START, END, token)
            self.assertEqual(b.FileTokenStore(str(token)).load(), "offline-rotated")
            self.assertEqual(
                [r.url for r in network.request_history if r.method != "GET"],
                [INTUIT_TOKEN_URL, project_url],
            )
            self.assertEqual(info["counts"]["Project"], 1)
            self.assertEqual(sum(r.url == storage for r in network.request_history), 1)
        self.assertEqual(set(info["blocked"]), {"ChangeOrder", "InventoryAdjustment"})
        self.assertEqual(info["documents"], {"requested": 5, "saved": 5})
        for _, raw in b.c.verified_files(self.db, key):
            self.assertNotIn(b"offline-rotated", raw)
            self.assertNotIn(b"offline-token", raw)
        self.assertEqual(
            import_review.verify_workspace(self.db, key, self.root)["journals"], 5
        )

    def test_throttled_pdfs_do_not_prevent_reconciliation(self):
        def throttle(path, params, *extra):
            if path.endswith("/pdf"):
                err = failure(429)
                err.response.headers["Retry-After"] = "300"
                raise err
            return self.src(path, params, *extra)

        key, info = self.save(throttle)
        self.assertEqual(info["documents"], dict(saved=1, requested=2))
        receipt = import_review.review(self.db, key)["receipt"]
        self.assertEqual(receipt["documentCoverage"]["Payment"]["unavailable"], 1)
        self.assertEqual(receipt["documentCoverage"]["Invoice"]["notRequested"], 2)
        self.assertEqual(receipt["documentCoverage"]["Attachable"]["saved"], 1)
        self.assertEqual(
            import_review.verify_workspace(self.db, key, self.root)["journals"], 5
        )
