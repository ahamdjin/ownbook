"""Replay ledger regression scenarios through real loopback HTTP, on temporary books."""

import json
import socket
import sys
import threading
import time
import unittest
import uuid
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import accounting_api as api
import app
import crm
from tests import test_custom_fields
from tests import test_delivery
from tests import test_invoicing
from tests import test_operations
from tests import test_workflows

tested = set()
delivered = set()
calls = 0


@contextmanager
def serve(folder, archives=(), *, integrated=False):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        application = app.create_app(
            folder,
            port,
            archives,
            registry=app.workspace.Registry(folder, True) if integrated else None,
        )
        server = uvicorn.Server(
            uvicorn.Config(
                application,
                log_level="error",
                access_log=False,
                lifespan="on" if integrated else "off",
            )
        )
        runner = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        runner.start()
        try:
            for _ in range(500):
                if server.started:
                    break
                time.sleep(0.01)
            assert server.started
            yield port
        finally:
            server.should_exit = True
            runner.join(10)
            assert not runner.is_alive()


def http(port, token, route, body=None, status=None, extra=None):
    global calls
    conn = HTTPConnection("127.0.0.1", port, timeout=80)
    try:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        conn.request(
            "GET" if body is None else "POST",
            "/api/v1" + route,
            None if body is None else json.dumps(body),
            dict(headers, **(extra or {})),
        )
        res = conn.getresponse()
        raw = res.read()
        calls += 1
        if status is not None:
            assert res.status == status, (route, res.status, status)
            if status >= 400:
                return
        if res.status in (400, 422, 409):
            obj = json.loads(raw)
            raise ValueError(obj.get("error") or str(obj.get("detail")))
        assert res.status == 200, (route, res.status, raw[:90])
        return json.loads(raw) if "json" in res.getheader("Content-Type", "") else raw
    finally:
        conn.close()


class Client:
    def call(self, suffix="", body=None, scope="write"):
        path = getattr(self, "path", None) or self.file
        if not hasattr(self, "port"):
            self.enterContext(patch.object(crm, "KEY", path.parent / "offline.key"))
            self.port = self.enterContext(serve(path.parent))
            self.keys = {}
        if (path.stem, scope) not in self.keys:
            self.keys[path.stem, scope] = api.issue(path.parent, path.stem, scope)
        return http(
            self.port, self.keys[path.stem, scope], "/books/" + path.stem + suffix, body
        )

    def view(self):
        return self.call()

    def save(self, op, **args):
        payload = dict(
            args,
            op=op,
            version=self.view()["company"]["version"],
            request=uuid.uuid4().hex,
        )
        endpoint = "actions"
        if op == "post":
            endpoint = next(k for k, v in api.RESOURCES.items() if v == args["kind"])
        if op == "draft":
            endpoint = "drafts"
        result = self.call("/" + endpoint, payload)["id"]
        tested.add(op)
        if hasattr(self, "version"):
            self.version += 1
        return result

    def cmd(self, op, **args):
        current = self.view()
        payload = dict(
            {
                "id": self.ident,
                "op": op,
                "version": current["company"]["version"],
                "revision": current["delivery"]["revision"],
            },
            **args,
        )
        result = self.call("/delivery", payload, "delivery")
        delivered.add(op)
        return result


class InterruptedLink(Client, test_delivery.DeliveryTests):
    def test_clear_interrupted_link(self):
        self.cmd("stripe", key="rk_test_abcdefghijklmn")
        self.stripe.side_effect = ValueError("Interrupted")
        with self.assertRaises(ValueError):
            self.cmd("createLink")
        with self.assertRaises(ValueError):
            self.cmd("clearLink", checked=False)
        self.cmd("clearLink", checked=True)
        self.assertNotIn(
            "creating", self.view()["delivery"]["records"][str(self.ident)]
        )


def run():
    suite = unittest.TestSuite()
    for parent in (
        test_operations.Workflows,
        test_workflows.ExtendedWorkflows,
        test_custom_fields.BookFields,
        test_invoicing.InvoiceTests,
        test_delivery.DeliveryTests,
    ):
        case = type("API" + parent.__name__, (Client, parent), {})
        for name in unittest.defaultTestLoader.getTestCaseNames(case):
            # These tests exercise only direct database migration/parsing or worker internals.
            if name in {
                "test_old_workspace_without_extensions",
                "test_qif_ofx_and_ambiguous_dates",
                "test_capture_preserves_scoped_values",
                "test_twenty_reads_only_mapped_fields",
                "test_background_worker_scans_persisted_books_once_per_reminder",
            }:
                continue
            suite.addTest(case(name))
    suite.addTest(InterruptedLink("test_clear_interrupted_link"))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(
        "HTTP calls",
        calls,
        "saved actions",
        sorted(tested),
        "delivery commands",
        sorted(delivered),
    )
    assert set(api.ACTIONS) - tested == {"linkParty", "syncViews"}
    print("Covered separately by check_connected_api.py: linkParty, syncViews")
    return result.wasSuccessful()


if __name__ == "__main__":
    sys.exit(0 if run() else 1)
