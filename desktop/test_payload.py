"""Exercise portable assembly without launching an app or provisioning services."""

import ast
from contextlib import chdir
import json
from pathlib import Path
import re
import tempfile
from unittest import TestCase, skipUnless
from unittest.mock import patch

from desktop.payload import stage_application
from macos.verify_stage import verify_stage

ROOT = Path(__file__).resolve().parents[1]


class DesktopPayload(TestCase):
    def test_fixtures_are_rejected_on_desktop_and_in_docker(self):
        for docker in (False, True):
            with self.subTest(docker=docker), tempfile.TemporaryDirectory() as tmp:
                tree = Path(tmp)
                app = tree
                if docker:
                    (tree / "Dockerfile").touch()
                    app = tree / "app"
                (app / "tests").mkdir(parents=True)
                (app / "tests/sample_book.py").touch()
                with self.assertRaisesRegex(ValueError, "test fixture"):
                    verify_stage(tree)

    def test_existing_tree_is_never_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                stage_application(Path(tmp))

    @skipUnless((ROOT / "web/dist/app.js").exists() and
                (ROOT / "web/node_modules/playwright-core").exists(), "build the web client first")
    def test_current_app_and_registry_are_packaged_together(self):
        with tempfile.TemporaryDirectory() as tmp, chdir(ROOT):
            tree = Path(tmp) / "payload"
            # Exercise the real file selection, using the existing web test build.
            with patch("desktop.payload.subprocess.run") as build:
                stage_application(tree)
                build.assert_called_once_with(["npm", "run", "build"], cwd="web", check=True)
            verify_stage(tree)
            for notice in [Path("LICENSE"), Path("THIRD_PARTY_NOTICES.md"),
                           *Path("licenses").glob("*.txt"), *Path("macos/notices").glob("*-LICENSE"),
                           *Path("macos/notices").glob("*-NOTICE")]:
                self.assertEqual((tree / notice).read_bytes(), notice.read_bytes(), notice)
            config = json.loads((tree / "twenty/workspace.json").read_text())
            self.assertEqual(config["bookOrigin"], "http://127.0.0.1:28317")
            self.assertEqual(config["defaultHost"], "http://127.0.0.1:28325")
            for name in ("qbo_files/reader.py", "xero_files/reports.py", "preservation/reader.py",
                         "preservation/intake.py", "web/settings/pages.json", "web/dist/app.css"):
                self.assertEqual((tree / name).read_bytes(), Path(name).read_bytes(), name)
            for name in ("data", "qbo_conversion", "web/.env", "tests", "examples",
                         "preservation/test_manual.py", "preservation/generated_companies.py",
                         "preservation/mutations.py", "xero_files/offline.py"):
                self.assertFalse((tree / name).exists())
            css = (tree / "web/dist/app.css").read_text()
            for font in re.findall(r"[\w-]+\.woff2", css):
                self.assertTrue((tree / "web/dist" / font).is_file(), font)
            self.assertIn('initialize(folder, "My business", False)', (tree / "app.py").read_text())
            self.assertNotIn("Cedar & Finch", (tree / "operations.py").read_text())
            self.assertNotIn("archive_examples", (tree / "first_run.py").read_text())
            self.assertIn("onboarding/empty-workspace.cjs", (tree / "twenty/compose").read_text())
            self.assertTrue((tree / "twenty/onboarding/empty-workspace.cjs").is_file())
            for path in tree.rglob("*.py"):
                ast.parse(path.read_bytes(), filename=str(path))
