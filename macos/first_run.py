"""Single-user Mac beta, run from a private installed copy with a local Docker context."""

import fcntl
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json
from urllib.request import urlopen

from startup_control import StartupControl
from twenty.workspace_config import BOOK_PORT, BOOK_ORIGIN, TWENTY_ORIGIN, TWENTY_PORT
from twenty.accounting_workflows import activate, templates
from twenty.business import DATA, EMAIL, LEGACY_EMAIL, Business, private

control = StartupControl()
ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
os.umask(0o077)
DATA.mkdir(exist_ok=True)
lock = (DATA / "launcher.lock").open("a")
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    raise SystemExit(
        "OwnBook is already running. Use its window to open the workspace."
    )


def status(message):
    print("STATUS " + message, flush=True)


def run(*args):
    return subprocess.run(args, check=True, stdin=subprocess.DEVNULL)


def once(filename, value):
    if not (DATA / filename).exists():
        private(DATA / filename, value)


def check_port(port):
    # Docker's local forwarder can outlive its container for a few seconds.
    # Reuse closed connections, but never assume an existing listener is ours.
    import errno

    for attempt in range(75):
        control.checkpoint()
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                sock.listen()
                return
            except OSError as error:
                if error.errno != errno.EADDRINUSE:
                    raise
        if attempt == 1:
            status("Waiting for local services to finish closing…")
        time.sleep(1)
    print(
        f"ERROR Port {port} is busy. Close the other local service and retry.",
        flush=True,
    )
    raise SystemExit(1)


PREFIX = os.environ["LA_PREFIX"]
if PREFIX not in {"ownbook-preview", "ownbook-blank", "ledgerarchive-preview", "ledgerarchive-blank"}:
    raise SystemExit("Unknown local workspace")
DOCKER = ["docker", "--context", os.environ["LA_DOCKER_CONTEXT"]]


class Primary(Business):
    def __init__(self):
        self.root = DATA
        self.port = TWENTY_PORT
        self.origin = TWENTY_ORIGIN
        self.project = PREFIX + "-twenty"
        self.access = None

    def database_identity(self):
        # A new database container or new Twenty image must always run setup.
        try:
            db_id = subprocess.check_output(
                [
                    *DOCKER,
                    "container",
                    "inspect",
                    "--format",
                    "{{.Id}}",
                    self.project + "-db-1",
                ],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=8,
            ).strip()
            image_id = subprocess.check_output(
                [
                    *DOCKER,
                    "image",
                    "inspect",
                    "--format",
                    "{{.Id}}",
                    "twentycrm/twenty:v2.70.0",
                ],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=8,
            ).strip()
        except (subprocess.SubprocessError, OSError):
            return None
        return json.dumps([db_id, image_id]) if db_id and image_id else None

    def start(self, *, routes_updated=False):
        # Compose may replace a container when its configuration changes.
        # Resolve database identity after that step, before starting Twenty.
        self.compose("up", "-d", "--pull", "never", "db", "redis")
        control.checkpoint()
        marker = DATA / "initialized-db.json"
        prior = marker.read_text() if marker.is_file() else None
        current = self.database_identity()
        reuse = bool(current and current == prior and (DATA / "workspace").is_file())
        status("Starting the saved workspace…" if reuse else "Preparing the workspace database…")
        if reuse:
            os.environ["LA_DB_CURRENT"] = "true"
            # The server already registered schedules on first setup.
            # Leave its running worker intact during the routes reload.
            if not routes_updated:
                os.environ["LA_WORKER_SKIP_CRON"] = "false"
        try:
            super().start()
        finally:
            os.environ.pop("LA_DB_CURRENT", None)
            os.environ.pop("LA_WORKER_SKIP_CRON", None)
        self.initialized = self.database_identity()
        if reuse and self.initialized != current:
            raise RuntimeError("Workspace database changed during startup. Retry.")

    def remember_database(self):
        if getattr(self, "initialized", None):
            marker = DATA / "initialized-db.json"
            marker.write_text(self.initialized)

    def configure(self):
        once(
            "twenty.env",
            f"PG_PASSWORD={secrets.token_hex(24)}\nAPP_SECRET={secrets.token_hex(48)}\nENCRYPTION_KEY={secrets.token_hex(16)}\nLEDGER_PORT={self.port}\nLEDGER_RESTART=no\n",
        )
        once("password", secrets.token_urlsafe(32) + "!Aa3")
        once(
            "twenty-login.txt",
            f"{self.origin}\n{LEGACY_EMAIL if PREFIX.startswith('ledgerarchive-') else EMAIL}\n{(DATA / 'password').read_text()}\n",
        )
        once("twenty-auto-open", "enabled")
        if not self.compose("ps", "--status", "running", "-q", "server").strip():
            check_port(self.port)
        control.checkpoint()
        self.start()
        # Wait for Compose health and migrations. Never stop between an
        # onboarding mutation and its matching local workspace ID.
        control.checkpoint()
        if not (DATA / "workspace").exists():
            self.onboard("OwnBook")
        self.verify()
        self.remember_database()
        control.checkpoint()
        if not (DATA / "extension-installed").exists():
            status("Connecting the accounting pages to OwnBook…")
            self.profile()
            self.verify_empty_workspace()
            self.wait_for_schema()
            control.checkpoint()
            self.install()
            once("extension-installed", "1")
            control.checkpoint()
        if not (DATA / "routes.json").exists():
            status("Setting up the dashboard and workflows…")
            self.session()
            self.roles()
            templates(self.query)
            control.checkpoint()
            self.routes()
            control.checkpoint()
            self.start(routes_updated=True)
            self.verify()


def check_accounting_libraries():
    # First load of the unpacked native libraries can take several seconds
    # on macOS. Check them in the actual posting interpreter while the CRM
    # starts. This process never opens a book or connects to PostgreSQL.
    if sys.platform == "darwin":
        try:
            run(
                ROOT / "engine/bin/python", "-I", "-B", "-c",
                "import psycopg, markupsafe; from lxml import etree, objectify",
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            raise RuntimeError(
                "OwnBook could not load the accounting libraries. Check the local launch log."
            ) from exc


def prepare():
    check_port(BOOK_PORT)
    context = os.environ["LA_DOCKER_CONTEXT"]
    if context not in ("desktop-linux", "colima-ownbook-mac", "colima-ledgerarchive-mac"):
        raise ValueError("Expected local Docker")
    docker = ["docker", "--context", context]
    images = ("postgres:16-alpine", "redis:8-alpine", "twentycrm/twenty:v2.70.0")

    def ensure_image(image):
        found = subprocess.run(
            [*docker, "image", "inspect", image],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if found.returncode:
            control.download(*docker, "pull", image)

    status("Checking local services and downloading missing components…")
    try:
        with ThreadPoolExecutor(max_workers=len(images)) as pool:
            list(pool.map(ensure_image, images))
    except subprocess.CalledProcessError:
        print("ERROR Download failed. Check your internet connection, then retry.", flush=True)
        raise SystemExit(1) from None
    control.checkpoint()
    if not (DATA / "tryton/pg.env").exists():
        check_port(25488)
        for name in (
            PREFIX + "-pg-data",
            PREFIX + "-twenty_database",
        ):
            if (
                subprocess.run(
                    [*docker, "volume", "inspect", name],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                ).returncode
                == 0
            ):
                raise RuntimeError(
                    "Existing local volumes need their original configuration folder."
                )
    first = not (DATA / "primary-book").exists()
    status(
        "Preparing your first workspace and accounting database…"
        if first
        else "Starting your workspace…"
    )
    control.checkpoint()
    primary = Primary()
    # Exiting this pool also joins the accounting template transaction.
    with ThreadPoolExecutor(max_workers=2) as pool:
        libraries = pool.submit(check_accounting_libraries)
        accounting = pool.submit(run, "sh", "tryton_engine/start.sh")
        primary.configure()
        accounting.result()
        libraries.result()
    control.checkpoint()
    status("Creating your empty book…" if first else "Checking your local book…")
    import ledger_views

    # The serving process constructs its own app. Only the first run
    # needs a bootstrap instance to create the initial empty workspace.
    if first:
        import app

        app.create_app(DATA / "workspaces", BOOK_PORT, [])
        control.checkpoint()
    book = (DATA / "primary-book").read_text().strip()
    status("Updating accounting views…")
    ledger_views.sync(DATA / "workspaces" / (book + ".sqlite"))
    control.checkpoint()
    if not (DATA / "workflows-installed").exists():
        primary.session()
        activate(primary.query)
        once("workflows-installed", "1")
    return primary


def stop():
    status("Stopping local services…")
    if (DATA / "twenty.env").exists():
        for f in (DATA / "businesses").glob("*/port"):
            Business(f.parent).compose("stop", "--timeout", "25")
        Primary().compose("stop", "--timeout", "25")
    if (DATA / "tryton/initialized").exists():
        run("sh", "tryton_engine/start.sh", "stop")


def serve():
    from twenty.launch import launch

    server = subprocess.Popen(
        [sys.executable, "-B", "app.py"], stdin=subprocess.DEVNULL
    )
    try:
        for _ in range(120):
            control.checkpoint()
            if server.poll() is not None:
                raise RuntimeError("Ledger service exited")
            try:
                with urlopen(
                    BOOK_ORIGIN + "/twenty/overview", timeout=2
                ) as response:
                    if b"OwnBook" in response.read():
                        break
            except OSError:
                pass
            time.sleep(0.5)
        else:
            raise RuntimeError("Ledger service did not respond")
        control.checkpoint()
        status("Ready")
        if "--check" in sys.argv:
            return
        import threading

        def browse():
            launch(lambda url: run("/usr/bin/open", url))

        while server.poll() is None:
            if control.command(timeout=1) == "open":
                threading.Thread(target=browse, daemon=True).start()
        raise RuntimeError("The ledger stopped unexpectedly")
    finally:
        if server.poll() is None:
            server.terminate()
            server.wait(timeout=60)


if __name__ == "__main__":
    os.environ["OWNBOOK_ENGINE"] = "tryton"
    os.environ["OWNBOOK_QBO_EXTRAS"] = "0"
    if "--check" not in sys.argv:
        control.take_stdin()
    try:
        prepare()
        control.checkpoint()
        serve()
    finally:
        stop()
