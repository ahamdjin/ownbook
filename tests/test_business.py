import unittest
from unittest.mock import Mock, call, patch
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

    def test_in_flight_handoffs_protect_the_destination_until_each_tab_connects(self):
        b = self.secondary()
        with patch.object(Business, "compose", return_value="running"), patch.object(Business, "finish_setup"):
            first = self.registry.open(self.other)
            # The first browser has not reached the redirect yet. Returning
            # home and joining it are safe. Creating a third book is not.
            self.registry.open(self.primary)
            with self.assertRaisesRegex(workspace.WorkspaceUnavailable, "opening"):
                with self.registry.switching():
                    self.fail("would stop the destination before redirect")
            second = self.registry.open(self.other)
            a = self.registry.redeem(first).split("#ownbook-arrival=")[1]
            self.assertIsNone(self.registry.redeem(first))
            c = self.registry.redeem(second).split("#ownbook-arrival=")[1]
            self.assertNotEqual(a, c)
            with self.registry.tab(b.origin), self.registry.tab(workspace.ORIGIN, c):
                pass  # Neither a reload nor a mismatched origin can claim c.
            with self.registry.tab(b.origin, a) as tab:
                with self.assertRaisesRegex(workspace.WorkspaceUnavailable, "opening"):
                    with self.registry.switching(tab=tab):
                        self.fail("the second tab is still loading")
            with self.registry.tab(b.origin, c) as tab:
                with self.registry.switching(tab=tab):
                    pass

    def test_abandoned_workspace_handoffs_expire_without_blocking_saves(self):
        self.secondary()
        with (
            patch.object(Business, "compose", return_value="running"),
            patch.object(Business, "finish_setup"),
            patch("workspace.time.monotonic", return_value=0) as now,
        ):
            lost = self.registry.open(self.other)
            loading = self.registry.open(self.other)
            now.return_value = 40
            self.assertIsNotNone(self.registry.redeem(loading))
            now.return_value = 46
            self.assertIsNone(self.registry.redeem(lost))
            with self.registry.saving():
                pass
            with self.assertRaisesRegex(workspace.WorkspaceUnavailable, "opening"):
                with self.registry.switching():
                    self.fail("loading tab lost protection after a slow redirect")
            now.return_value = 86
            with self.registry.switching():
                pass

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

    def test_only_a_switch_that_can_suspend_a_server_waits_for_saves(self):
        from threading import Event

        self.secondary()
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
                    ticket = self.registry.open(self.primary)
                    self.assertEqual(self.registry.redeem(ticket), workspace.ORIGIN + "/accounting/overview")
                    with self.assertRaisesRegex(ValueError, "saving"):
                        self.registry.open(self.other)
                with self.assertRaisesRegex(ValueError, "saving"):
                    self.registry.open(self.other)
                self.assertFalse(self.registry.tickets)
            finally:
                release.set()
            pending.result()
        self.assertIsNotNone(self.registry.redeem(self.registry.open(self.primary)))

    def test_saves_only_conflict_with_switches_that_can_pause_their_book(self):
        self.secondary()
        third = "c" * 32
        with self.registry.saving(self.primary):
            with self.registry.switching():
                with self.registry.saving(self.primary):
                    pass
                with self.assertRaisesRegex(ValueError, "opening"):
                    with self.registry.saving(self.other):
                        self.fail("secondary may be paused during creation")
            with self.registry.switching(target=self.other):
                with self.registry.saving(self.other):
                    pass
                with self.assertRaisesRegex(ValueError, "opening"):
                    with self.registry.saving(third):
                        self.fail("another secondary may be paused")
        with self.registry.saving(self.other):
            with self.registry.saving(self.other):
                with self.registry.switching(target=self.other):
                    pass
            with self.assertRaisesRegex(ValueError, "saving"):
                with self.registry.switching():
                    self.fail("first save is still active")
            with self.registry.saving(third):
                with self.assertRaisesRegex(ValueError, "saving"):
                    with self.registry.switching(target=self.other):
                        self.fail("would pause the third book")
        with self.registry.switching():
            pass

    def test_another_live_tab_protects_its_workspace_until_disconnect(self):
        b = self.secondary()
        with self.registry.tab(b.origin) as first:
            with self.registry.tab(b.origin) as second:
                self.assertNotEqual(first, second)
                with self.assertRaisesRegex(ValueError, "another tab"):
                    with self.registry.switching(tab=first):
                        self.fail("would have suspended the editor")
                with self.registry.switching(target=self.other):
                    pass  # Reopening the same workspace has no competing tenant.
                self.registry.open(self.primary)
            with self.assertRaisesRegex(ValueError, "another tab"):
                with self.registry.switching(tab=second):
                    self.fail("stale tab bypassed the guard")
            with self.registry.switching(tab=first):
                pass
        with self.registry.switching():
            pass

    def test_saving_can_start_during_primary_handoff(self):
        with self.registry.switching(target=self.primary):
            with self.registry.saving():
                pass
            ticket = self.registry.open(self.primary)
            self.assertEqual(self.registry.redeem(ticket), workspace.ORIGIN + "/accounting/overview")

    def test_host_disconnect_releases_only_its_own_tab(self):
        import asyncio
        from app import create_app, BOOK_PORT

        origin = self.secondary().origin
        app = create_app(self.folder, BOOK_PORT, [], registry=self.registry)

        async def visit(query=b""):
            inbound = asyncio.Queue()
            outbound = asyncio.Queue()
            scope = dict(type="websocket", scheme="ws", path="/workspace-tab",
                         query_string=query, headers=[
                             (b"host", f"127.0.0.1:{BOOK_PORT}".encode()),
                             (b"origin", origin.encode()),
                         ])
            await inbound.put({"type": "websocket.connect"})
            task = asyncio.create_task(app(scope, inbound.get, outbound.put))
            try:
                self.assertEqual((await asyncio.wait_for(outbound.get(), 3))["type"], "websocket.accept")
                token = (await asyncio.wait_for(outbound.get(), 3))["text"]
                with self.assertRaisesRegex(ValueError, "another tab"):
                    with self.registry.switching():
                        self.fail("would suspend an open workspace")
                with self.registry.switching(tab=token):
                    pass
            finally:
                await inbound.put({"type": "websocket.disconnect", "code": 1000})
                await task
            with self.registry.switching():
                pass

        asyncio.run(visit())
        with patch.object(Business, "compose", return_value="running"), patch.object(Business, "finish_setup"):
            ticket = self.registry.open(self.other)
            arrival = self.registry.redeem(ticket).split("#ownbook-arrival=")[1]
            asyncio.run(visit(("arrival=" + arrival).encode()))

    def test_pause_rechecks_tabs_and_resolves_path_aliases(self):
        b = self.secondary()
        alias = self.data / "alias"
        alias.symlink_to(self.data, target_is_directory=True)
        registry = workspace.Registry(alias / self.folder.name, True)
        with patch.object(Business, "compose", return_value="running") as compose:
            registry.pause_others(b)
            compose.assert_not_called()
            with registry.switching():
                with registry.tab(b.origin):
                    with self.assertRaisesRegex(ValueError, "another tab"):
                        registry.pause_others(None)
            compose.assert_called_once_with("ps", "-q")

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
                    with self.registry.switching():
                        self.fail("competing creation started")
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

    def test_startup_errors_release_switch_without_issuing_a_ticket(self):
        import subprocess

        self.secondary()
        for error, message in (
            (subprocess.TimeoutExpired(["compose"], 300), "did not finish starting"),
            (subprocess.CalledProcessError(1, ["compose"], stderr="private"), "could not start"),
        ):
            with (
                patch.object(self.registry, "pause_others"),
                patch.object(Business, "compose", return_value=""),
                patch.object(Business, "start", side_effect=error),
                self.assertRaisesRegex(workspace.WorkspaceUnavailable, message) as caught,
            ):
                self.registry.open(self.other)
            self.assertNotIn("private", str(caught.exception))
            self.assertFalse(self.registry.tickets)
            with self.registry.saving():
                pass

    def test_network_capacity_error_on_create_and_reopen(self):
        import subprocess

        failure = subprocess.CalledProcessError(
            1, ["compose", "up"],
            stderr="private details: all predefined address pools have been fully subnetted",
        )
        self.secondary()
        with (
            patch.object(self.registry, "pause_others"),
            patch("workspace.setup_capacity"),
            patch.object(Business, "compose", return_value=""),
            patch.object(Business, "start", side_effect=failure),
        ):
            for action in (
                lambda: self.registry.provision("c" * 32, "Third"),
                lambda: self.registry.open(self.other),
            ):
                with self.assertRaisesRegex(ValueError, "Docker has no free network") as caught:
                    action()
                self.assertNotIn("private details", str(caught.exception))
                self.assertFalse(self.registry.tickets)
            with self.registry.saving():
                pass

    def test_late_tab_during_provision_keeps_recovery_instructions(self):
        b = self.secondary()
        with patch.object(Business, "compose", return_value="running"):
            with self.registry.switching():
                with self.registry.tab(b.origin):
                    with self.assertRaisesRegex(ValueError, "another tab"):
                        self.registry.provision("c" * 32, "Third")

    def test_same_book_handoffs_only_after_successful_provision(self):
        with (
            patch.object(self.registry, "pause_others"),
            patch("workspace.setup_capacity"),
            patch("twenty.accounting_workflows.templates"),
            patch.multiple(Business, **{name:lambda *args: None for name in (
                "onboard", "profile", "verify_empty_workspace", "wait_for_schema", "install",
                "session", "roles", "routes", "verify",
            )}),
            patch.object(Business, "compose", return_value="running"),
            patch.object(Business, "start") as start,
            patch.object(Business, "finish_setup") as finish,
        ):
            finish.side_effect = [OSError("interrupted"), None, None, None, None]
            post = Mock()
            with self.assertRaisesRegex(ValueError, "setup failed"):
                self.registry.provision("c"*32, "Test", before_ready=post)
            post.assert_not_called()
            with self.assertRaisesRegex(ValueError, "setup incomplete"):
                self.registry.open("c"*32)
            post.side_effect = lambda b: self.assertFalse((b.root / "ready").exists())
            business = self.registry.provision(self.other, "Test", before_ready=post)
            post.assert_called_once_with(business)
            self.assertEqual((business.root / "ready").read_text(), self.other)
            self.registry.open(self.other)
            self.registry.open(self.other)
            self.registry.open(self.primary)
            self.registry.open(self.other)
            self.assertEqual(finish.call_args_list, [
                call(publish=True), call(publish=True), call(publish=False), call(publish=False),
                call(publish=False)
            ])
            self.assertEqual(start.call_count, 2)

    def test_book_failure_after_setup_stops_unpublished_workspace(self):
        with (
            patch.object(self.registry, "pause_others"),
            patch("workspace.setup_capacity"),
            patch("twenty.accounting_workflows.templates"),
            patch.multiple(Business, **{name: lambda *args, **kwargs: None for name in (
                "start", "onboard", "profile", "verify_empty_workspace", "wait_for_schema",
                "install", "session", "roles", "routes", "finish_setup",
            )}),
            patch.object(Business, "compose") as compose,
        ):
            post = Mock(side_effect=ValueError("Source failed validation"))
            with self.assertRaisesRegex(ValueError, "Source failed validation"):
                self.registry.provision(self.other, "Test", before_ready=post)
            post.assert_called_once()
            compose.assert_called_with("stop", "--timeout", "15")
            self.assertFalse((post.call_args.args[0].root / "ready").exists())

    def test_stopped_server_after_warm_handoff_reloads_final_routes(self):
        b = self.secondary()
        with (
            patch.object(self.registry, "business", return_value=b),
            patch.object(b, "compose", side_effect=["running", "", ""]),
            patch.object(b, "finish_setup") as warm,
            patch.object(b, "start") as start,
            patch.object(b, "verify") as verify,
            patch.object(b, "refresh_new_routes", side_effect=[ValueError("stale"), None]) as routes,
        ):
            first = self.registry.open(self.other)
            self.assertIsNotNone(self.registry.redeem(first))
            with self.assertRaisesRegex(ValueError, "stale"):
                self.registry.open(self.other)
            self.assertFalse(self.registry.tickets)
            retry = self.registry.open(self.other)
            self.assertEqual(self.registry.redeem(retry).split("#")[0], b.origin + "/accounting/overview")
            warm.assert_called_once_with(publish=False)
            self.assertEqual(start.call_count, 2)
            self.assertEqual(verify.call_count, 2)
            self.assertEqual(routes.call_args_list, [call(publish=False)] * 2)

    def test_empty_workspace_check_waits_for_identity_and_schema(self):
        b = Business.new(self.data / "businesses" / self.other)
        events = []

        def read(query, endpoint):
            self.assertEqual(events[:2], ["verified", "ready"])
            self.assertEqual(endpoint, "graphql")
            kind = query[1:].split("(")[0]
            events.append(kind)
            return {kind: {"edges": []}}

        with (
            patch.object(b, "verify", side_effect=lambda: events.append("verified")),
            patch.object(b, "wait_for_schema") as wait,
            patch.object(b, "query", side_effect=read) as query,
        ):
            wait.side_effect = ValueError("still initializing")
            with self.assertRaisesRegex(ValueError, "still initializing"):
                b.verify_empty_workspace()
            query.assert_not_called()
            events.clear()
            wait.side_effect = lambda: events.append("ready")
            b.verify_empty_workspace()
            self.assertEqual(events, ["verified", "ready"] + [k for k in ("companies", "people", "opportunities", "dashboards") for _ in range(2)])

    def test_fresh_record_api_can_outlast_three_failed_reads(self):
        b = Business.new(self.data / "businesses" / self.other)
        responses = [ValueError("initializing")] * 3 + [
            {kind: {"edges": []}} for kind in ("companies", "people", "opportunities", "dashboards") for _ in range(2)
        ]
        with (
            patch("twenty.business.time.sleep") as sleep,
            patch.object(b, "verify") as verify,
            patch.object(b, "wait_for_schema") as wait,
            patch.object(b, "query", side_effect=responses) as query,
        ):
            b.verify_empty_workspace()
            self.assertEqual(query.call_args_list[:4], [query.call_args_list[0]] * 4)
            self.assertEqual(verify.call_count, 4)
            self.assertEqual(wait.call_count, 4)
            self.assertEqual(sleep.call_count, 3)
            self.assertEqual(query.call_count, 11)

    def test_setup_retries_reads_only_and_rechecks_identity(self):
        b = Business.new(self.data / "businesses" / self.other)
        with (
            patch("twenty.business.time.sleep"),
            patch.object(b, "wait_for_schema") as wait,
            patch.object(b, "verify") as verify,
            patch.object(b, "query") as query,
        ):
            query.side_effect = [
                ValueError("record API initializing"),
                {"companies": {"edges": []}},
                {"companies": {"edges": [{"node": {"id": "archived"}}]}},
            ]
            with self.assertRaisesRegex(ValueError, "Unexpected companies"):
                b.verify_empty_workspace()
            self.assertEqual(verify.call_count, 2)
            self.assertEqual(wait.call_count, 2)
            self.assertEqual(query.call_count, 3)
            self.assertEqual(query.call_args_list[0], query.call_args_list[1])
            self.assertIn("deletedAt:{is:NOT_NULL}", query.call_args.args[0])
            self.assertFalse(any("mutation" in c.args[0] for c in query.call_args_list))
            query.reset_mock()
            query.side_effect = [{"companies": {"edges": [{"node": {"id": "active"}}]}}]
            with self.assertRaisesRegex(ValueError, "Unexpected companies"):
                b.verify_empty_workspace()
            query.assert_called_once()
            query.reset_mock()
            query.side_effect = ValueError("persistent error")
            with self.assertRaisesRegex(ValueError, "persistent"):
                b.verify_empty_workspace()
            self.assertEqual(query.call_count, 6)
            query.reset_mock()
            verify.side_effect = [None, ValueError("identity mismatch")]
            with self.assertRaisesRegex(ValueError, "identity mismatch"):
                b.verify_empty_workspace()
            query.assert_called_once()

    def test_simultaneous_tabs_get_distinct_tickets_without_releasing_other_guards(self):
        from threading import Event

        b = self.secondary()
        entered, release = Event(), Event()

        def pause():
            entered.set()
            self.assertTrue(release.wait(10))

        with (
            patch.object(Business, "compose", return_value="running"),
            patch.object(Business, "finish_setup"),
            ThreadPoolExecutor(4) as pool,
        ):
            first = pool.submit(self.registry.open, self.other, pause)
            try:
                self.assertTrue(entered.wait(5))
                second = pool.submit(self.registry.open, self.other)
                primary = pool.submit(self.registry.open, self.primary).result(timeout=3)
                self.assertEqual(self.registry.redeem(primary), workspace.ORIGIN + "/accounting/overview")
                with self.assertRaisesRegex(ValueError, "opening"):
                    with self.registry.saving():
                        self.fail("competing save started")
                with self.assertRaisesRegex(ValueError, "opening"):
                    with self.registry.switching():
                        self.fail("competing creation started")
            finally:
                release.set()
            tokens = [first.result(), second.result()]
            self.assertNotEqual(*tokens)
            for token in tokens:
                self.assertEqual(self.registry.redeem(token).split("#")[0], b.origin + "/accounting/overview")
                self.assertIsNone(self.registry.redeem(token))
            with self.registry.saving():
                pass
