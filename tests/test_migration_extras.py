"""OwnBook must keep working without the optional QuickBooks package."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import migration_extras
import source_forms
import import_review


class OptionalConversion(unittest.TestCase):
    def test_without_package(self):
        # Fresh interpreter catches even transitive imports during app startup.
        code = """
from pathlib import Path
import sys, unittest
class RejectProvider:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] == 'qbo_conversion':
            raise AssertionError('Core imported ' + fullname)
sys.meta_path.insert(0, RejectProvider())
import migration_extras
migration_extras._PACKAGE = Path(sys.argv.pop()) / 'absent'
import app, operations
assert not migration_extras.enabled()
suite=unittest.defaultTestLoader.loadTestsFromNames([
    'tests.test_qbo_backup.Backup.test_http_round_trip',
    'tests.test_source_forms.Forms.test_reopen_and_convert',
])
result=unittest.TextTestRunner().run(suite)
sys.exit(0 if result.wasSuccessful() and result.testsRun == 2 and not result.skipped else 1)
"""
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, "-B", "-c", code, directory],
                cwd=Path(__file__).resolve().parents[1],
                env={**os.environ, "OWNBOOK_QBO_EXTRAS": "1"},
                capture_output=True,
                text=True,
                timeout=180,
            )
        self.assertEqual(result.returncode, 0, result.stderr[-1800:])

    def test_disabled(self):
        with patch.dict(os.environ, OWNBOOK_QBO_EXTRAS="0"):
            self.assertEqual(
                migration_extras.preview({}, {}, {}), {"conversionExtras": "disabled"}
            )
            self.assertNotEqual(import_review._form_cache_key("original"), "original")
            with self.assertRaisesRegex(ValueError, "optional"):
                migration_extras.desktop_lists(None, None)
            for extra in (
                dict(SalesTermRef={"value": "7"}),
                dict(TxnTaxDetail={"TotalTax": 50}),
                dict(ExchangeRate=2),
            ):
                form = dict(
                    kind="Estimate",
                    contact=1,
                    links=[],
                    currency="USD",
                    status="Accepted",
                    raw=extra,
                )
                with self.assertRaisesRegex(ValueError, "conversion is off"):
                    source_forms.template(form, {}, {})
