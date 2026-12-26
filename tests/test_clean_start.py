"""Fresh first launch, relaunch and existing data, using disposable books."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import app
import operations


class CleanStart(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.folder = self.root / "data/workspaces"
        self.enterContext(patch.object(app, "ROOT", self.root))

    def launch(self):
        server = app.create_app(self.folder, app.BOOK_PORT, [])
        return {r.path: r.endpoint for r in server.routes if "GET" in getattr(r, "methods", ())}

    def assert_empty(self, routes):
        listing = routes["/api/books"]()
        self.assertEqual(listing["sources"], [])
        [book] = listing["books"]
        self.assertFalse(book["sample"])
        self.assertEqual(book["name"], "My business")
        state = operations.snapshot(self.folder / (book["id"] + ".sqlite"))
        for key in ("acts", "contacts", "sourceDirectory"):
            self.assertEqual(state[key], [])
        self.assertIsNone(state["company"]["source"])
        self.assertTrue(state["accounts"])
        self.assertTrue(all(row["net"] == 0 for row in state["reports"]["trial"]))
        return book["id"]

    def test_browser_and_reopen(self):
        routes = self.launch()
        self.assertEqual(routes["/api/books"]()["books"], [])
        routes["/"]()
        key = self.assert_empty(routes)
        routes = self.launch()
        routes["/"]()
        self.assertEqual(self.assert_empty(routes), key)

    def test_desktop_starts_empty_before_browser(self):
        (self.root / "data").mkdir()
        (self.root / "data/twenty.env").touch()
        self.assert_empty(self.launch())

    def test_existing_book_is_preserved(self):
        key = operations.initialize(self.folder, "Existing business")
        routes = self.launch()
        routes["/"]()
        [book] = routes["/api/books"]()["books"]
        self.assertEqual((book["id"], book["name"]), (key, "Existing business"))
