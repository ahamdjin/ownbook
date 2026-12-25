"""One immutable book binding per local business. Never resolve by display name."""

import re
import threading
import secrets
import time
import logging
import json
from uuid import UUID
import subprocess
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from urllib.parse import urlencode

from twenty.business import Business, DATA, private
from twenty.launch import ORIGIN, sign_in_url
from twenty.workspace_config import TWENTY_PORT

active = ContextVar("business", default=None)
lock = threading.Lock()


@contextmanager
def setup_capacity():
    # The 5 GiB local VM cannot run two workers plus the migration CLI reliably.
    # Queued tasks remain in Redis, and the original server stays accessible.
    from twenty.business import HERE

    def run(*args):
        return subprocess.run(
            [HERE / "compose", *args],
            check=True,
            timeout=60,
            text=True,
            capture_output=True,
        ).stdout

    running = run("ps", "--status", "running", "-q", "worker").strip()
    if running:
        run("stop", "--timeout", "30", "worker")
    try:
        yield
    finally:
        if running:
            run("start", "worker")


def next_cursor(page, seen):
    """Require confirmed completion or a new page before consuming local workspace rows."""
    info = page.get("pageInfo") if isinstance(page, dict) else None
    if not isinstance(info, dict) or type(info.get("hasNextPage")) is not bool or not isinstance(page.get("edges"), list):
        raise ValueError("Incomplete workspace page. Retry the lookup.")
    if not info["hasNextPage"]:
        return None
    cursor = info.get("endCursor")
    if not isinstance(cursor, str) or not cursor.strip() or cursor in seen or not page["edges"]:
        raise ValueError("Workspace pagination did not advance. Retry the lookup.")
    seen.add(cursor)
    return cursor


def target(default_key):
    business = active.get()
    if business is None:
        return TWENTY_PORT, default_key
    return business.port, business.root / default_key.name


def lookup(key, data=DATA):
    if not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("Invalid workspace")
    root = data / "businesses" / key
    if root.exists():
        if not (root / "ready").is_file() or (root / "ready").read_text() != key:
            raise ValueError("Workspace setup incomplete")
        return Business(root)
    if (data / "primary-book").read_text().strip() != key:
        raise ValueError("This book has no workspace binding")
    return None


class Registry:
    def __init__(self, folder, enabled):
        self.enabled = enabled
        self.data = folder.parent
        self.folder = folder
        self.tickets = {}
        self._prepared_key = None
        self._activity = threading.Lock()
        self._saves = 0
        self._switching = False
        if not enabled:
            return
        marker = self.data / "primary-book"
        if not marker.exists():
            books = [
                p.stem
                for p in folder.glob("*.sqlite")
                if re.fullmatch("[0-9a-f]{32}", p.stem)
            ]
            if len(books) != 1:
                raise ValueError("Identify the primary book before connecting OwnBook")
            private(marker, books[0])
        self.primary = marker.read_text().strip()
        if not (folder / (self.primary + ".sqlite")).is_file():
            raise ValueError("The primary book is missing")

    def business(self, key):
        return lookup(key, self.data) if self.enabled else None

    @contextmanager
    def saving(self):
        """Keep the workspace available through commit and native projection."""
        if not self.enabled:
            yield
            return
        with self._activity:
            if self._switching:
                raise ValueError("A workspace is opening. Wait for it to finish, then save again.")
            self._saves += 1
        try:
            yield
        finally:
            with self._activity:
                self._saves -= 1

    @contextmanager
    def switching(self):
        # Do not queue a delayed switch behind a write. The user may have
        # resumed editing by then. Hold the mutex only for admission.
        if not self.enabled:
            yield
            return
        with self._activity:
            if self._saves:
                raise ValueError("A book is saving. Wait for the save to finish, then try again.")
            if self._switching:
                raise ValueError("A workspace is already opening. Please wait.")
            self._switching = True
        try:
            yield
        finally:
            with self._activity:
                self._switching = False

    def origin(self, key):
        b = self.business(key)
        return b.origin if b else ORIGIN

    def allowed(self, origin):
        if origin == ORIGIN:
            return True
        if not self.enabled or not re.fullmatch(
            "http://127[.]0[.]0[.]1:1[89][0-9]{3}", origin
        ):
            return False
        return any(
            self.origin(p.stem) == origin
            for p in self.folder.glob("*.sqlite")
            if re.fullmatch("[0-9a-f]{32}", p.stem)
        )

    def pause_others(self, b):
        # Only manage instances we provisioned. Never stop the original workspace.
        for file in (self.data / "businesses").glob("*/port"):
            if b and file.parent == b.root:
                continue
            other = Business(file.parent)
            if other.compose("ps", "-q").strip():
                other.compose("stop", "--timeout", "25")

    def provision(self, key, name):
        with lock:
            self._prepared_key = None
            b = Business.new(self.data / "businesses" / key)
            try:
                self.pause_others(b)
                with setup_capacity():
                    b.start()
                    b.onboard(name)
                    b.profile()
                    b.archive_examples()
                    b.wait_for_schema()
                    b.compose("stop", "--timeout", "20", "worker")
                    b.install()
                    b.session()
                    b.roles()
                    from twenty.accounting_workflows import templates
                    templates(b.query)
                    b.routes()
                    b.finish_setup(publish=True)
                private(b.root / "ready", key)
                self._prepared_key = key
            except Exception as exc:
                with suppress(Exception):
                    b.compose("stop", "--timeout", "15")
                logging.warning(
                    "Workspace %s setup failed (%s)", key, type(exc).__name__
                )
                raise ValueError(
                    "Workspace setup failed. The current book is unchanged."
                ) from exc
            return b

    def open(self, key, refresh=None):
        if not self.enabled:
            raise ValueError("Local OwnBook is not configured")
        with self.switching(), lock:
            b = self.business(key)
            prepared = self._prepared_key == key
            if b:
                self._prepared_key = None
                self.pause_others(b)
                # A second tab can open the same freshly created workspace.
                # Starting a different secondary invalidates this shortcut.
                # The accounting process can restart while native tabs remain
                # open. A normal compose up may recreate their healthy server.
                if prepared or b.compose("ps", "--status", "running", "-q", "server").strip():
                    b.finish_setup(publish=False)
                    self._prepared_key = key
                else:
                    b.start()
                    b.verify()
                if refresh:
                    refresh()
                destination = b.origin + "/accounting/overview"
                if (self.data / "twenty-auto-open").is_file():
                    destination = (
                        b.origin
                        + "/verify?"
                        + urlencode(
                            dict(
                                loginToken=b.login(),
                                # Twenty's internal router needs its native path on the login redirect.
                                returnToPath="/object/dashboard/"
                                + str(
                                    UUID(
                                        json.loads(
                                            (
                                                b.root / "accounting-home.json"
                                            ).read_text()
                                        )["id"]
                                    )
                                ),
                            )
                        )
                    )
            else:
                # The primary is already running. No capacity is needed and
                # the secondary may still serve editors in other tabs.
                destination = (
                    sign_in_url()
                    if (self.data / "twenty-auto-open").is_file()
                    else ORIGIN + "/accounting/overview"
                )
            now = time.monotonic()
            self.tickets = {k: v for k, v in self.tickets.items() if v[0] > now}
            token = secrets.token_hex(32)
            self.tickets[token] = (now + 45, destination)
            return token

    def redeem(self, ticket):
        expiry, url = self.tickets.pop(ticket, (0, None))
        return url if expiry > time.monotonic() else None
