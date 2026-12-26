"""Guard the boundaries shared by the host, book client and writer."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest
from unittest.mock import patch
from uuid import UUID

import custom_fields
import operations
import tryton_engine
from twenty import app_menu, book_navigation, workflow_navigation
from twenty.workspace_config import BOOK_ORIGIN, CONFIG, SECTIONS, TWENTY_ORIGIN

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


class SharedWorkspaceTests(unittest.TestCase):
    def test_registered_pages_keep_installed_layout_identities(self):
        pages = CONFIG["pages"]
        self.assertEqual(len({p["slug"] for p in pages.values()}), len(pages))
        self.assertEqual(len({p["label"] for p in pages.values()}), len(pages))
        self.assertEqual(set(pages) - SECTIONS, {"contacts"})
        self.assertIn("settings", SECTIONS)
        # Reordering the menu must never point a saved Twenty layout at a different book tool.
        self.assertEqual({name: item["layout"] for name, item in pages.items() if "layout" in item},
                         dict(overview=0, invoices=1, bills=2, transactions=3, accounts=5,
                              register=6, reconciliation=7, recurring=8, reports=9, planning=10,
                              portfolio=11, migration=12))
        UUID(app_menu.APP_SECTION)
        for origin in (BOOK_ORIGIN, TWENTY_ORIGIN):
            self.assertRegex(origin, r"^http://127\.0\.0\.1:\d+$")
        self.assertNotEqual(BOOK_ORIGIN, TWENTY_ORIGIN)
        for item in pages.values():
            if "layout" in item:
                UUID(item["fallback"].split("/")[-1])
                self.assertTrue(item["color"] and item["icon"])

    def test_all_menu_targets_resolve_once(self):
        slugs = [p["slug"] for p in CONFIG["pages"].values()]
        slugs.extend(x["slug"] for x in CONFIG["workflows"])
        slugs.extend(workflow_navigation.WORKSHEETS)
        slugs.extend(x[0] for x in book_navigation.EXTRA.values())
        self.assertEqual(len(set(slugs)), len(slugs))
        targets = [slug for *_, group in workflow_navigation.GROUPS for slug in group]
        self.assertEqual(len(targets), len(set(targets)))
        self.assertFalse(set(targets) - set(slugs))
        tabs = {folder["name"]: folder.get("slugs", []) for folder in CONFIG["folders"].values()}
        assigned = CONFIG["rootSlugs"] + [slug for group in tabs.values() for slug in group]
        self.assertCountEqual(assigned, set(slugs) - {"contacts", "overview", "settings", "import-data"})
        self.assertEqual(tabs["Accounting"], ["bank-transactions", "reconcile", "chart-of-accounts",
                                             "sales-and-expenses", "recurring"])
        self.assertEqual(tabs["Sales & Get Paid"], ["invoices", "payments-received", "sales-receipts",
                                                   "products-and-services"])
        self.assertEqual(tabs["Expenses & Bills"], ["bills", "expenses", "bill-payments"])
        self.assertEqual(tabs["Planning"], ["planning", "portfolio"])
        self.assertEqual(tabs["Time"], ["employees-and-time"])
        for group, page in (("Sales & Get Paid", "invoices"), ("Expenses & Bills", "bills")):
            kinds = [w["kind"] for w in CONFIG["workflows"] if w["slug"] in tabs[group]]
            self.assertCountEqual(CONFIG["pages"][page]["actions"], kinds)
        self.assertEqual(CONFIG["rootSlugs"], ["reports"])
        self.assertEqual({w["kind"] for w in CONFIG["workflows"] if w["source"]},
                         {"Estimate", "PurchaseOrder"})
        self.assertFalse(set(workflow_navigation.FILTERED) - set(targets))
        self.assertEqual({k: v[2] for k, v in workflow_navigation.FILTERED.items()},
                         {"estimates": "Estimate", "purchase-orders": "PurchaseOrder",
                          "payments-received": "Receipt", "sales-receipts": "Sale",
                          "expenses": "Expense", "bill-payments": "Payment"})

    def test_writer_choice_covers_managed_subdirectories_without_prefix_matches(self):
        with patch.object(tryton_engine, "ROOT", ROOT), patch.dict(os.environ, OWNBOOK_ENGINE="sqlite"):
            for path in ("data/workspaces", "data/workspaces/checks/preview"):
                self.assertTrue(tryton_engine.uses_native_writer(ROOT / path))
            for path in ("data/workspaces-copy", "data/workspaces/../scratch"):
                self.assertFalse(tryton_engine.uses_native_writer(ROOT / path))
            with patch.dict(os.environ, OWNBOOK_ENGINE="tryton"):
                self.assertTrue(tryton_engine.uses_native_writer(ROOT / "scratch"))

    def test_settings_and_workflows_match_the_book(self):
        scopes = CONFIG["fieldScopes"]
        self.assertEqual(set(scopes), custom_fields.KINDS)
        for page in CONFIG["pages"].values():
            if "fieldKind" in page:
                self.assertIn(page["fieldKind"], scopes)
            if "actions" in page:
                self.assertEqual(scopes[page["kind"]], page["label"])
                self.assertIn(page["payment"], page["actions"])
        documents = [p for p in CONFIG["pages"].values() if "actions" in p]
        self.assertEqual({p["payment"]: p["kind"] for p in documents}, operations.TARGET)
        self.assertEqual({p[k]: p["kind"] for p in documents for k in ("payment", "credit")},
                         operations.APPLICATIONS)
        for workflow in CONFIG["workflows"]:
            if not workflow["source"]:
                self.assertEqual(scopes[workflow["kind"]], workflow["title"])
        settings = WEB / "settings"
        items = json.loads((settings / "pages.json").read_text())
        pages = {p["path"]: p for p in items}
        self.assertEqual(len(items), len(pages))
        for key, item in pages.items():
            owner = WEB / "pages" if key == CONFIG["pages"]["migration"]["slug"] else settings
            self.assertTrue((owner / key / "README.md").is_file(), key)
            related = item.get("related", [])
            self.assertEqual(len(set(related)), len(related))
            self.assertNotIn(key, related)
            for target in related:
                dest = pages[target]
                self.assertFalse(dest.get("admin"))
                self.assertTrue(dest["detail"] and dest["icon"])

    def test_page_and_settings_guides_are_reachable(self):
        for area in ("pages", "settings", "preservation", "shared"):
            for path in (WEB / area).rglob("*"):
                if path.is_dir() and not path.is_symlink():
                    with self.subTest(path=path.relative_to(WEB)):
                        self.assertTrue((path / "README.md").is_file())
                        self.assertIn(f"({path.name}/README.md)", (path.parent / "README.md").read_text())

    def test_shared_web_boundaries(self):
        patterns = {
            "ui.tsx": r"<(?:button|Button|dialog)\b|<input\b[^>]*\btype=[\x22\x27]checkbox[\x22\x27]|from [\x22\x27]twenty-ui/(?:components|primitives)/",
            "shared/api.ts": r"\bfetch\s*\(|/api/books\b",
            "host.ts": r"\bparent\.postMessage\s*\(",
            "shared/transactions.ts": r"\bfunction (?:canCorrect|canPay|canEdit|canCopy|canVoid|canApply)\(",
            "movement.ts": r"\bfunction (?:partyFor|matchesFlow|bankState)\(",
            "shared/Toolbar.tsx": r"ledger:size",
        }
        files = list(WEB.glob("*.ts*"))
        for folder in ("pages", "settings", "preservation", "shared"):
            files.extend((WEB / folder).rglob("*.ts*"))
        for file in files:
            path = file.relative_to(WEB).as_posix()
            source = file.read_text()
            for owner, pattern in patterns.items():
                if owner != path:
                    self.assertNotRegex(source, pattern, f"{path} should use {owner}")

    @unittest.skipUnless(shutil.which("node") and (WEB / "node_modules/esbuild").exists(),
                         "web build dependencies unavailable")
    def test_browser_client_contracts(self):
        result = subprocess.run(["node", "--test", "shared/contracts.test.mjs"], cwd=WEB,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout[-2000:])
