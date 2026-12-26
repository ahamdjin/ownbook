"""One immutable book binding per local business. Never resolve by display name."""

import re
import threading
import secrets
import time
import logging
import json
from uuid import UUID
import subprocess
from collections import Counter
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from urllib.parse import urlencode

from twenty.business import Business, DATA, private
from twenty.launch import ORIGIN, sign_in_url
from twenty.workspace_config import TWENTY_PORT

active = ContextVar("business", default=None)
lock = threading.RLock()
HANDOFF_SECONDS = 45
BUSY_TAB = (
    "A workspace is open in another tab. Save your work there, then switch that tab "
    "to the main workspace or close it. Try again here."
)


class WorkspaceUnavailable(ValueError):
    """A known constraint with a safe, actionable message for the picker."""


def _start_workspace(business):
    try:
        business.start()
    except subprocess.TimeoutExpired as exc:
        raise WorkspaceUnavailable(
            "The workspace did not finish starting. Check local services and try opening it again."
        ) from exc
    except subprocess.CalledProcessError as exc:
        if "all predefined address pools have been fully subnetted" in (exc.stderr or ""):
            raise WorkspaceUnavailable(
                "Docker has no free network for this workspace. "
                "Check Docker’s network address pools before trying again."
            ) from exc
        raise WorkspaceUnavailable(
            "The workspace services could not start. Check the local server log and try again."
        ) from exc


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
        self._arrivals = {}
        self._activity = threading.Lock()
        self._saves = Counter()
        self._switching = 0
        self._destination = None
        self._departing = None
        self._tabs = {}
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
    def saving(self, key=None):
        """Keep the workspace available through commit and native projection."""
        # The primary is never suspended. A switch to the saving book
        # also keeps its server. Creation and unscoped writes must still
        # exclude each other even though both use None.
        if not self.enabled or key == self.primary:
            yield
            return
        with self._activity:
            if self._switching and (key is None or key != self._destination):
                raise ValueError("A workspace is opening. Wait for it to finish, then save again.")
            self._saves[key] += 1
        try:
            yield
        finally:
            with self._activity:
                self._saves[key] -= 1
                if not self._saves[key]:
                    del self._saves[key]

    @contextmanager
    def tab(self, origin, arrival=None):
        """One connection per secondary host document, regardless of widget count."""
        token = secrets.token_hex(16)
        with self._activity:
            # A reload in an unrelated tab must not claim a pending switch.
            if self._arrivals.get(arrival, (0, None))[1] == origin:
                del self._arrivals[arrival]
            self._tabs[token] = origin
        try:
            yield token
        finally:
            with self._activity:
                self._tabs.pop(token, None)

    @contextmanager
    def switching(self, *, target=None, tab=None):
        # Main workspace login never changes server capacity. Other opens
        # may share a destination, but only one can change services at a time.
        if not self.enabled or target == self.primary:
            yield
            return
        destination = self.origin(target) if target is not None else None
        with self._activity:
            if self._switching and (target is None or target != self._destination):
                raise ValueError("A workspace is already opening. Wait for it to finish, then try again.")
            if any(target is None or key != target for key in self._saves):
                raise ValueError("A book is saving. Wait for the save to finish, then try again.")
            if any(t != tab and origin != destination for t, origin in self._tabs.items()):
                raise WorkspaceUnavailable(BUSY_TAB)
            # The previous open can have returned a ticket while its browser
            # is still navigating. Do not suspend that server in the gap.
            now = time.monotonic()
            if any(expiry > now and origin and origin != destination
                   for expiry, _, origin in self.tickets.values()) or any(
                expiry > now and origin != destination
                for expiry, origin in self._arrivals.values()
            ):
                raise WorkspaceUnavailable(
                    "Another tab is opening a workspace. Wait for it to finish, then try again."
                )
            self._switching += 1
            self._destination = target
        try:
            with lock:
                self._departing = tab
                try:
                    yield
                finally:
                    self._departing = None
        finally:
            with self._activity:
                self._switching -= 1
                if not self._switching:
                    self._destination = None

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
            # Business resolves its path. Compare the immutable ID so an alias
            # such as /var versus /private/var never stops the target itself.
            if b and file.parent.name == b.root.name:
                continue
            other = Business(file.parent)
            if other.compose("ps", "-q").strip():
                # A new host may have connected during book creation or compose ps.
                with self._activity:
                    if any(t != self._departing and origin == other.origin
                           for t, origin in self._tabs.items()):
                        raise WorkspaceUnavailable(BUSY_TAB)
                other.compose("stop", "--timeout", "25")

    def provision(self, key, name, *, before_ready=None):
        with lock:
            b = Business.new(self.data / "businesses" / key)
            initializing_book = False
            try:
                self.pause_others(b)
                with setup_capacity():
                    _start_workspace(b)
                    b.onboard(name)
                    b.profile()
                    b.verify_empty_workspace()
                    b.wait_for_schema()
                    b.compose("stop", "--timeout", "20", "worker")
                    b.install()
                    b.session()
                    b.roles()
                    from twenty.accounting_workflows import templates
                    templates(b.query)
                    b.routes()
                    b.finish_setup(publish=True)
                if before_ready is not None:
                    initializing_book = True
                    before_ready(b)
                    initializing_book = False
                private(b.root / "ready", key)
            except Exception as exc:
                with suppress(Exception):
                    b.compose("stop", "--timeout", "15")
                if initializing_book or isinstance(exc, WorkspaceUnavailable):
                    # Keep import validation and known workspace recovery steps.
                    raise
                logging.warning(
                    "Workspace %s setup failed (%s)", key, type(exc).__name__
                )
                raise ValueError(
                    "Workspace setup failed. The current book is unchanged."
                ) from exc
            return b

    def open(self, key, refresh=None, *, tab=None):
        if not self.enabled:
            raise ValueError("Local OwnBook is not configured")
        if key == self.primary:
            if self.business(key) is not None:
                raise ValueError("Workspace identity mismatch")
            destination = (
                sign_in_url()
                if (self.data / "twenty-auto-open").is_file()
                else ORIGIN + "/accounting/overview"
            )
            return self._ticket(destination)

        with self.switching(target=key, tab=tab):
            b = self.business(key)
            if b is None:
                raise ValueError("Workspace identity mismatch")
            self.pause_others(b)
            # A provisioned server can stop while this process stays alive.
            # Only a running server needs the non-disruptive handoff. A
            # stopped server must receive the final route map on startup.
            if b.compose("ps", "--status", "running", "-q", "server").strip():
                b.finish_setup(publish=False)
            else:
                _start_workspace(b)
                b.verify()
                b.refresh_new_routes(publish=False)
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
            return self._ticket(destination, b.origin)

    def _ticket(self, destination, origin=None):
        with self._activity:
            now = time.monotonic()
            self.tickets = {k: v for k, v in self.tickets.items() if v[0] > now}
            self._arrivals = {k: v for k, v in self._arrivals.items() if v[0] > now}
            token = secrets.token_hex(32)
            self.tickets[token] = (now + HANDOFF_SECONDS, destination, origin)
            return token

    def redeem(self, ticket):
        with self._activity:
            now = time.monotonic()
            expiry, url, origin = self.tickets.pop(ticket, (0, None, None))
            if url is None or expiry <= now:
                return None
            if origin is None:
                return url
            # Correlate only this navigation. Never reuse the login or switch
            # ticket as a tab identifier. Abandoned navigations expire.
            arrival = secrets.token_hex(16)
            self._arrivals[arrival] = (now + HANDOFF_SECONDS, origin)
            return url + "#ownbook-arrival=" + arrival
