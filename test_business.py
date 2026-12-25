import unittest
from unittest.mock import patch, call
from tempfile import TemporaryDirectory
from pathlib import Path
import workspace
from twenty.business import Business, private
from concurrent.futures import ThreadPoolExecutor


class BusinessTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.folder = self.data / "workspaces"
        self.folder.mkdir()
        self.primary = "a" * 32
        self.other = "b" * 32
        (self.folder / (self.primary + ".sqlite")).touch()
        self.registry = workspace.Registry(self.folder, True)

    def secondary(self):
        b = Business.new(self.data / "businesses" / self.other)
        private(b.root / "ready", self.other)
        (self.folder / (self.other + ".sqlite")).touch()
        return b

    def test_workspace_is_bound_to_book_not_newest_file(self):
        b = self.secondary()
        registry = workspace.Registry(self.folder, True)
        self.assertIsNone(registry.business(self.primary))
        self.assertEqual(registry.business(self.other).root, b.root)
        self.assertTrue(registry.allowed(b.origin))
        self.assertFalse(registry.allowed(b.origin + ".example"))
        self.assertFalse(registry.allowed("http://127.0.0.1:19326"))
        self.assertEqual((b.root / "password").stat().st_mode & 0o077, 0)
        self.assertEqual(registry.primary, self.primary)

    def test_incomplete_and_unassigned_never_use_primary_crm(self):
        for bad in (self.other, "../other", ""):
            with self.assertRaises(ValueError):
                self.registry.business(bad)
        Business.new(self.data / "businesses" / self.other)
        with self.assertRaises(ValueError):
            self.registry.business(self.other)

    def test_scope_is_request_local_for_directory_and_publisher(self):
        b = self.secondary()

        def run(key):
            token = workspace.active.set(self.registry.business(key))
            try:
                return [
                    workspace.target(self.data / name)
                    for name in ("twenty.key", "twenty-ledger.key")
                ]
            finally:
                workspace.active.reset(token)

        with ThreadPoolExecutor(max_workers=2) as pool:
            main, extra = pool.map(run, [self.primary, self.other])
        self.assertEqual(
            main, [(8325, self.data / n) for n in ("twenty.key", "twenty-ledger.key")]
        )
        self.assertEqual(
            extra, [(b.port, b.root / n) for n in ("twenty.key", "twenty-ledger.key")]
        )
        self.assertIsNone(workspace.active.get())

    def test_switch_ticket_once_and_expiration(self):
        first = self.registry.open(self.primary)
        self.assertEqual(
            self.registry.redeem(first), workspace.ORIGIN + "/accounting/overview"
        )
        self.assertIsNone(self.registry.redeem(first))
        with patch("workspace.time.monotonic", return_value=0):
            second = self.registry.open(self.primary)
        with patch("workspace.time.monotonic", return_value=46):
            self.assertIsNone(self.registry.redeem(second))

    def test_ambiguous_legacy_books_fail_closed(self):
        legacy = self.data / "legacy" / "workspaces"
        legacy.mkdir(parents=True)
        for key in [self.primary, self.other]:
            (legacy / (key + ".sqlite")).touch()
        with self.assertRaises(ValueError):
            workspace.Registry(legacy, True)

    def test_return_to_primary_does_not_suspend_another_tab(self):
        self.secondary()
        with patch.object(Business, "compose", return_value="running") as compose:
            ticket = self.registry.open(self.primary)
            self.assertEqual(self.registry.redeem(ticket), workspace.ORIGIN + "/accounting/overview")
            compose.assert_not_called()

    def test_switch_and_save_exclude_each_other_until_sync_finishes(self):
        from threading import Event

        started, release = Event(), Event()

        def saving():
            with self.registry.saving():
                started.set()
                self.assertTrue(release.wait(10))

        with ThreadPoolExecutor(1) as pool:
            pending = pool.submit(saving)
            try:
                self.assertTrue(started.wait(3))
                with self.registry.saving():
                    with self.assertRaisesRegex(ValueError, "saving"):
                        self.registry.open(self.primary)
                with self.assertRaisesRegex(ValueError, "saving"):
                    self.registry.open(self.primary)
                self.assertFalse(self.registry.tickets)
            finally:
                release.set()
            pending.result()
        self.assertIsNotNone(self.registry.redeem(self.registry.open(self.primary)))

    def test_failed_switch_or_save_releases_interlock(self):
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            with self.registry.saving():
                raise RuntimeError("interrupted")
        with self.assertRaisesRegex(RuntimeError, "setup failed"):
            with self.registry.switching():
                with self.assertRaisesRegex(ValueError, "opening"):
                    with self.registry.saving():
                        self.fail("competing save started")
                with self.assertRaisesRegex(ValueError, "opening"):
                    self.registry.open(self.primary)
                raise RuntimeError("setup failed")
        with self.registry.saving():
            pass
        self.assertIsNotNone(self.registry.redeem(self.registry.open(self.primary)))

    def test_new_routes_install_once_and_check_served_bytes_on_handoff(self):
        b = self.secondary()
        routes = "window.ledgerLists={};window.ledgerRoutes={};"
        with (
            patch.object(b, "compose") as compose,
            patch.object(b, "verify") as verify,
            patch("twenty.business.subprocess.run") as run,
            patch("twenty.business.http.client.HTTPConnection") as http,
        ):
            run.return_value.stdout = routes
            response = http.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = routes.encode()
            b.finish_setup(publish=True)
            b.finish_setup(publish=False)
            self.assertEqual(verify.call_count, 2)
            self.assertEqual(http.call_args.args, ("127.0.0.1", b.port))
            self.assertEqual(run.call_args.kwargs["env"]["LEDGER_CONFIG"], str(b.root))
            self.assertEqual(response.read.call_count, 2)
            up, write, handoff = compose.call_args_list
            self.assertEqual(up, handoff)
            self.assertIn("--no-recreate", up.args)
            self.assertIn("--wait", up.args)
            self.assertEqual(write.args[:3], ("exec", "-T", "server"))
            self.assertEqual(write.kwargs["stdin"], routes)
            response.read.return_value = b"stale"
            with self.assertRaisesRegex(ValueError, "routes need a refresh"):
                b.finish_setup(publish=False)
            self.assertIn("--no-recreate", compose.call_args.args)
            b.finish_setup(publish=True)
            self.assertNotIn("--no-recreate", compose.call_args.args)
            self.assertEqual(verify.call_count, 5)

    def test_already_running_after_accounting_restart_is_not_recreated(self):
        b = self.secondary()
        with (
            patch.object(self.registry, "business", return_value=b),
            patch.object(b, "compose", return_value="active"),
            patch.object(b, "start") as start,
            patch.object(b, "finish_setup") as finish,
        ):
            self.registry.open(self.other)
            start.assert_not_called()
            finish.assert_called_once_with(publish=False)

    def test_new_routes_never_published_on_identity_failure(self):
        b = self.secondary()
        with (
            patch.object(b, "compose") as compose,
            patch.object(b, "verify", side_effect=ValueError("wrong workspace")),
            patch.object(b, "refresh_new_routes") as refresh,
        ):
            with self.assertRaisesRegex(ValueError, "wrong workspace"):
                b.finish_setup(publish=True)
            refresh.assert_not_called()
            compose.assert_called_once()

    def test_same_book_handoffs_only_after_successful_provision(self):
        with (
            patch.object(self.registry, "pause_others"),
            patch("workspace.setup_capacity"),
            patch("twenty.accounting_workflows.templates"),
            patch.multiple(Business, **{name:lambda *args: None for name in (
                "onboard", "profile", "archive_examples", "wait_for_schema", "install",
                "session", "roles", "routes", "verify",
            )}),
            patch.object(Business, "compose", return_value=""),
            patch.object(Business, "start") as start,
            patch.object(Business, "finish_setup") as finish,
        ):
            finish.side_effect = [OSError("interrupted"), None, None, None, None]
            with self.assertRaisesRegex(ValueError, "setup failed"):
                self.registry.provision("c"*32, "Test")
            with self.assertRaisesRegex(ValueError, "setup incomplete"):
                self.registry.open("c"*32)
            self.registry.provision(self.other, "Test")
            self.registry.open(self.other)
            self.registry.open(self.other)
            self.registry.open(self.primary)
            self.registry.open(self.other)
            self.assertEqual(finish.call_args_list, [
                call(publish=True), call(publish=True), call(publish=False), call(publish=False),
                call(publish=False)
            ])
            self.assertEqual(start.call_count, 2)

    def test_seed_record_access_waits_for_identity_and_schema(self):
        b = Business.new(self.data / "businesses" / self.other)
        events = []

        def read(query, endpoint):
            self.assertEqual(events[:2], ["verified", "ready"])
            self.assertEqual(endpoint, "graphql")
            kind = query[1:].split("{")[0]
            events.append(kind)
            return {kind: {"edges": []}}

        with (
            patch.object(b, "verify", side_effect=lambda: events.append("verified")),
            patch.object(b, "wait_for_schema") as wait,
            patch.object(b, "query", side_effect=read) as query,
        ):
            wait.side_effect = ValueError("still initializing")
            with self.assertRaisesRegex(ValueError, "still initializing"):
                b.archive_examples()
            query.assert_not_called()
            events.clear()
            wait.side_effect = lambda: events.append("ready")
            b.archive_examples()
            self.assertEqual(events, ["verified", "ready", "opportunities", "people", "companies"])
