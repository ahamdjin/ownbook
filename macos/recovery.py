"""Offline recovery of a standard OwnBook Mac installation. See macos/RECOVERY.md."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
from uuid import UUID, uuid4

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import archive
import capture

PG = "postgres:16-alpine"
IMAGES = [PG, "twentycrm/twenty:v2.70.0", "redis:8-alpine"]
PREFIX = "ownbook-preview"
PG_PATH = "/var/lib/postgresql/data"
FILES = "/app/packages/twenty-server/.local-storage"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(folder):
    files = {}
    for item in folder.rglob("*"):
        require(
            not item.is_symlink() and (item.is_dir() or item.is_file()),
            f"Unsupported backup entry {item.name}",
        )
        if item.is_file():
            files[str(item.relative_to(folder))] = digest(item)
    return files


def paired_backup(data, key, tid, db):
    """Match the live commercial records with the quiescent accounting export."""
    root = data / "tryton/backups" / key
    folder = None
    for path in sorted(root.glob("*/manifest.json"), reverse=True):
        manifest = json.loads(path.read_text())
        if manifest.get("tid") == tid and manifest.get("book") == key:
            folder = path.parent
            break
    require(folder is not None, "Run tryton_engine.backup for the current book " + key)
    for name in (key + ".sqlite", "accounting.dump"):
        require(digest(folder / name) == manifest["sha256"][name], "Damaged accounting pair")
    with closing(
        sqlite3.connect((folder / (key + ".sqlite")).as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as saved:
        require(
            all(a == b for a, b in zip_longest(db.iterdump(), saved.iterdump())),
            "The live book differs from the accounting backup",
        )
    require(
        db.execute("SELECT count(*) FROM tryton_moves").fetchone()[0]
        == manifest["proof"]["postedMoves"],
        "Accounting move count differs",
    )


def verify_archive(path, sources):
    if not sources and not path.exists():
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        require(
            sources <= {r[0] for r in db.execute("SELECT id FROM sources")},
            "Missing provider evidence",
        )
        captures = set()
        for source in sources:
            adapter, journal, controls = db.execute(
                "SELECT adapter,journal,controls FROM sources WHERE id=?", (source,)
            ).fetchone()
            require(
                archive.digest(adapter, journal, controls) == source,
                "Corrupt source snapshot",
            )
            meta = json.loads(controls)
            for provider in ("xero", "qbo"):
                if provider in meta:
                    captures.add(meta[provider]["capture"])
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='captures'"
        ).fetchone():
            captures.update(row[0] for row in db.execute("SELECT id FROM captures"))
        for key in captures:
            for _ in capture.verified_files(db, key):
                pass


def identify(data):
    def read(root, name):
        return (root / name).read_text().strip()

    primary = read(data, "primary-book")
    require(
        read(data, "docker-context") in ("desktop-linux", "colima-ownbook-mac"),
        "Expected the standard Mac runtime",
    )
    for name in (
        "tryton/initialized",
        "tryton/pg.env",
        "tryton/tryton.conf",
        "tryton/admin.pass",
        "twenty-login.txt",
        "launcher.lock",
    ):
        require((data / name).is_file(), f"Missing {name}")
    require(
        not any(f.stat().st_size for f in (data / "tryton").glob("*.pending")),
        "Resolve the interrupted accounting commit before capturing",
    )
    books = {}
    paths = list((data / "workspaces").glob("*.sqlite"))
    for path in paths:
        key = path.stem
        require(re.fullmatch("[0-9a-f]{32}", key), "Unknown workspace file")
        main = key == primary
        root = data if main else data / "businesses" / key
        if not main:
            require(read(root, "ready") == key, "Unfinished workspace")
        for name in (
            "twenty.env",
            "password",
            "accounting-home.json",
            "twenty.key",
            "twenty-ledger.key",
            "routes.json",
        ):
            require((root / name).stat().st_size, f"Missing {name}")
        port = 28325 if main else int(read(root, "port"))
        require(main or 18325 <= port < 19325, "Wrong workspace port")
        require(
            f"LEDGER_PORT={port}" in read(root, "twenty.env").splitlines(),
            "Workspace origin mismatch",
        )
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            ((bound, tid, preview),) = db.execute("SELECT key,tid,preview FROM tryton_book")
            require(bound == key and not preview, "Unexpected book binding")
            paired_backup(data, key, tid, db)
            ((source,),) = db.execute("SELECT source FROM company")
            require(
                db.execute("SELECT snapshot FROM archive_snapshot").fetchall()
                == [(source or "local-" + key,)],
                "Mismatched source snapshot",
            )
        books[key] = {
            "workspace": str(UUID(read(root, "workspace"))),
            "port": port,
            "project": PREFIX + "-twenty" if main else "ownbook-" + key,
            "tid": tid,
            "source": source,
        }
    require(primary in books, "Missing primary workspace")
    for field in ("workspace", "port"):
        require(len({v[field] for v in books.values()}) == len(books), f"Duplicate {field}")
    require(
        {p.parent.name for p in (data / "businesses").glob("*/ready")} == set(books) - {primary},
        "Missing company",
    )
    for path in data.rglob("*.sqlite"):
        for suffix in ("-wal", "-journal"):
            side = Path(str(path) + suffix)
            require(
                not side.exists() or not side.stat().st_size,
                "Close and checkpoint SQLite first",
            )
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            require(
                db.execute("pragma integrity_check").fetchall() == [("ok",)]
                and not db.execute("pragma foreign_key_check").fetchone(),
                "Invalid SQLite store",
            )
    sources = {v["source"] for v in books.values() if v["source"]}
    verify_archive(data / "workspaces/imports/archive.sqlite", sources)
    return books


def components(books):
    volumes = {PREFIX + "-pg-data": (PREFIX + "-pg", PG_PATH)}
    queues = []
    for book in books.values():
        project = book["project"]
        volumes[project + "_database"] = (project + "-db-1", PG_PATH)
        volumes[project + "_files"] = (project + "-server-1", FILES)
        queues.append(project + "-redis-1")
    return volumes, queues


def verify(folder, checksum):
    manifest = folder / "manifest.json"
    require(digest(manifest) == checksum, "Wrong checkpoint ID")
    meta = json.loads(manifest.read_text())
    require(
        meta["format"] == 1 and inventory(folder / "snapshot") == meta["files"],
        "Incomplete or mismatched checkpoint",
    )
    books = identify(folder / "snapshot/data")
    require(meta["books"] == books, "Company identities differ")
    volumes, queues = components(books)
    expected = {n + ".tar" for n in [*volumes, *queues]}
    require(
        {p.name for p in (folder / "snapshot/docker").iterdir()} == expected,
        "Missing service storage",
    )
    return meta


class Installation:
    """Use the exact release tools with an explicit local engine and no inherited context."""

    def __init__(self, runtime, home, context):
        self.base = home / "Library/Application Support/OwnBook Mac"
        self.data = self.base / "data"
        require(
            not (self.base / "clean/data").exists(),
            "Multiple Mac data roots need separate recovery",
        )
        require(not self.data.is_symlink(), "Use a standard installation data directory")
        self.runtime = runtime
        require(context in ("desktop-linux", "colima-ownbook-mac"), "Unsupported engine")
        self.context = context
        sock = home / (
            ".docker/run/docker.sock"
            if context == "desktop-linux"
            else ".colima/ownbook-mac/docker.sock"
        )
        require(sock.is_socket(), "Start the selected local engine")
        self.cmd = [runtime / "tools/bin/docker", "--host", "unix://" + str(sock)]
        self.env = {
            "HOME": str(home),
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
            "DOCKER_CONFIG": str(runtime / "tools/docker-config"),
            "LA_PREFIX": PREFIX,
        }
        self.images = {
            tag: self.d("image", "inspect", tag, "--format", "{{.Id}}") for tag in IMAGES
        }

    def d(self, *args, **kwargs):
        result = subprocess.run(
            [*self.cmd, *args],
            env=self.env,
            check=True,
            stdout=kwargs.pop("stdout", subprocess.PIPE),
            **kwargs,
        )
        return (result.stdout or b"").decode().strip()

    def volume(self, name, script, *, recovery_label=None, **kwargs):
        self.d("volume", "inspect", name)
        return self.d(
            "run",
            "--rm",
            "-i",
            *(["--label", recovery_label] if recovery_label else []),
            "--pull",
            "never",
            "--network",
            "none",
            "--mount",
            "type=volume,source="
            + name
            + ",target=/store"
            + ("" if recovery_label else ",readonly"),
            "--entrypoint",
            "sh",
            PG,
            "-ec",
            "cd /store; " + script,
            **kwargs,
        )

    def stopped(self, volumes, queues):
        for name, (container, path) in volumes.items():
            (info,) = json.loads(self.d("inspect", container))
            image = PG if path == PG_PATH else IMAGES[1]
            require(
                info["Image"] == self.images[image],
                "Source image mismatch for " + container,
            )
            require(
                info["State"]["Status"] == "exited"
                and any(m["Destination"] == path and m.get("Name") == name for m in info["Mounts"])
                and not self.d("ps", "-q", "--filter", "volume=" + name),
                "Stop OwnBook and verify volume " + name,
            )
        for queue in queues:
            require(
                self.d("inspect", queue, "--format", "{{.Image}}") == self.images[IMAGES[2]],
                "Source image mismatch for " + queue,
            )
            require(
                self.d("inspect", queue, "--format", "{{.State.Status}}") == "exited",
                "Stop OwnBook before capture",
            )

    def backup(self, dest):
        require(
            not dest.exists() and not dest.is_relative_to(self.data),
            "Choose a new backup path",
        )
        require(
            (self.data / "docker-context").read_text().strip() == self.context,
            "Engine mismatch",
        )
        with (self.data / "launcher.lock").open("rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Quit OwnBook before capturing a checkpoint") from exc
            books = identify(self.data)
            volumes, queues = components(books)
            self.stopped(volumes, queues)
            before = inventory(self.data)
            with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".capture-") as scratch:
                stage = Path(scratch) / "checkpoint"
                snap = stage / "snapshot"
                store = snap / "docker"
                store.mkdir(parents=True)
                shutil.copytree(self.data, snap / "data")
                for name, (_, path) in volumes.items():
                    check = ""
                    if path == PG_PATH:
                        check = (
                            'test "$(cat PG_VERSION)" = 16; test ! -e postmaster.pid; '
                            "pg_controldata . | grep -Eq '^Database cluster state: +shut down$'; "
                        )
                    with (store / (name + ".tar")).open("xb") as f:
                        self.volume(name, check + "tar cf - .", stdout=f)
                for name in queues:
                    with (store / (name + ".tar")).open("xb") as f:
                        self.d("cp", name + ":/data/.", "-", stdout=f)
                self.stopped(volumes, queues)
                require(
                    before == inventory(self.data) == inventory(snap / "data"),
                    "Data changed during capture",
                )
                manifest = stage / "manifest.json"
                manifest.write_text(
                    json.dumps(
                        {
                            "format": 1,
                            "books": books,
                            "files": inventory(snap),
                            "images": self.images,
                            "release": self.runtime.name,
                        },
                        sort_keys=True,
                    )
                )
                checksum = digest(manifest)
                verify(stage, checksum)
                stage.rename(dest)
                return checksum

    def check_databases(self, books, working, operation):
        """Inspect only the newly populated volumes, with no published ports."""
        targets = [(PREFIX + "-pg-data", None)]
        targets.extend((b["project"] + "_database", b) for b in books.values())
        for volume, book in targets:
            name = "ownbook-verify-" + operation
            self.d(
                "run",
                "--rm",
                "-d",
                "--pull",
                "never",
                "--network",
                "none",
                "--label",
                "ownbook.recovery=" + operation,
                "--name",
                name,
                "--mount",
                "type=volume,src=" + volume + ",target=" + PG_PATH,
                PG,
                "-c",
                "max_prepared_transactions=64",
            )
            try:
                user = "postgres" if book else "tryton"
                self.d(
                    "exec",
                    name,
                    "sh",
                    "-ec",
                    "for i in $(seq 1 40); do pg_isready -U " + user + " -d postgres && exit 0; "
                    "sleep 1; done; exit 1",
                    timeout=50,
                )

                def query(db, sql, name=name, user=user):
                    return self.d(
                        "exec",
                        "-e",
                        "PGOPTIONS=-c default_transaction_read_only=on",
                        name,
                        "psql",
                        "-v",
                        "ON_ERROR_STOP=1",
                        "-XAt",
                        "-U",
                        user,
                        "-d",
                        db,
                        "-c",
                        sql,
                    )

                require(
                    query("postgres", "SELECT count(*) FROM pg_prepared_xacts") == "0",
                    "Unresolved accounting commit",
                )
                if book:
                    require(
                        query("default", "SELECT id FROM core.workspace") == book["workspace"],
                        "Wrong CRM workspace",
                    )
                else:
                    for key, info in books.items():
                        database = "la_" + key
                        require(
                            query(database, "SELECT tid FROM la_book") == info["tid"],
                            "Wrong accounting commit",
                        )
                        path = working / "workspaces" / (key + ".sqlite")
                        with closing(
                            sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
                        ) as db:
                            moves = db.execute(
                                "SELECT txn,move FROM tryton_moves ORDER BY txn"
                            ).fetchall()
                            expected = "\n".join(f"{tx}|{mid}" for tx, mid in moves)
                            require(
                                query(
                                    database,
                                    "SELECT local_id,move FROM la_move ORDER BY local_id",
                                )
                                == expected,
                                "Mismatched postings",
                            )
            finally:
                self.d("stop", "-t", "40", name)

    def restore(self, src, checksum):
        meta = verify(src, checksum)
        require(
            meta["release"] == self.runtime.name and meta["images"] == self.images,
            "Use the release and service images from this checkpoint",
        )
        require(
            not self.data.exists() and not self.data.is_symlink(),
            "Use an empty destination",
        )
        require(
            not (self.base.parent / "LedgerArchive Mac/data").exists(),
            "Legacy Mac data exists. Use a fresh user account.",
        )
        require(
            not self.d("ps", "-aq") and not self.d("volume", "ls", "-q"),
            "Restore requires an empty dedicated engine",
        )
        volumes, _queues = components(meta["books"])
        for project in [b["project"] for b in meta["books"].values()]:
            require(
                project + "_default"
                not in self.d("network", "ls", "--format", "{{.Name}}").split(),
                "Destination network exists",
            )
        self.base.mkdir(parents=True, exist_ok=True)
        operation = uuid4().hex
        label = "ownbook.recovery=" + operation
        with tempfile.TemporaryDirectory(dir=self.base, prefix=".restore-") as scratch:
            snap = src / "snapshot"
            working = Path(scratch) / "data"
            shutil.copytree(snap / "data", working)
            require(
                inventory(working)
                == {k[5:]: v for k, v in meta["files"].items() if k.startswith("data/")},
                "Staged files differ",
            )
            config = working / "tryton/tryton.conf"
            text, count = re.subn(
                r"(?m)^path=.*$",
                lambda m: "path=" + str(self.data / "tryton"),
                config.read_text(),
            )
            require(count == 1, "Unknown accounting configuration")
            config.write_text(text)
            (working / "docker-context").write_text(self.context)
            projects = []
            try:
                for name in volumes:
                    labels = ["--label", label]
                    if "_" in name:
                        project, role = name.rsplit("_", 1)
                        labels.extend(
                            [
                                "--label",
                                "com.docker.compose.project=" + project,
                                "--label",
                                "com.docker.compose.volume=" + role,
                            ]
                        )
                    self.d("volume", "create", *labels, name)
                    with (snap / "docker" / (name + ".tar")).open("rb") as f:
                        self.volume(
                            name,
                            'test -z "$(ls -A)"; tar xpf -',
                            recovery_label=label,
                            stdin=f,
                        )
                self.check_databases(meta["books"], working, operation)
                # Redis 8 keeps pending jobs in the stopped container, not a named volume.
                for key, book in meta["books"].items():
                    project = book["project"]
                    root = working if book["port"] == 28325 else working / "businesses" / key
                    projects.append(project)
                    self.env.update(
                        {
                            k: "unused"
                            for k in (
                                "BOOK_PAGES",
                                "BOOK_NAVIGATION",
                                "BOOK_PAGE",
                                "BOOK_INSTALL",
                                "LEDGER_ACCOUNTING_ROUTES",
                            )
                        }
                    )
                    self.d(
                        "compose",
                        "--env-file",
                        root / "twenty.env",
                        "-f",
                        self.runtime / "twenty/compose.yaml",
                        "-p",
                        project,
                        "create",
                        "--pull",
                        "never",
                        "redis",
                    )
                    queue = project + "-redis-1"
                    with (snap / "docker" / (queue + ".tar")).open("rb") as f:
                        self.d("cp", "-a", "-", queue + ":/data", stdin=f)
                verify(src, checksum)
                require(not self.data.exists(), "Destination changed during restore")
                working.rename(self.data)
            except BaseException:
                if not self.data.exists():
                    helpers = self.d("ps", "-aq", "--filter", "label=" + label)
                    if helpers:
                        self.d("container", "rm", "-f", "-v", *helpers.split())
                    for project in reversed(projects):
                        for kind, args in (
                            ("container", ["ls", "-aq"]),
                            ("network", ["ls", "-q"]),
                        ):
                            ids = self.d(
                                kind,
                                *args,
                                "--filter",
                                "label=com.docker.compose.project=" + project,
                            )
                            if ids:
                                self.d(kind, "rm", *ids.split())
                    own = self.d("volume", "ls", "-q", "--filter", "label=" + label)
                    if own:
                        self.d("volume", "rm", *own.split())
                raise


def interrupt(*_):
    raise InterruptedError("Recovery interrupted")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backup", "verify", "restore"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("--id")
    parser.add_argument("--resources", type=Path)
    parser.add_argument("--context", choices=("desktop-linux", "colima-ownbook-mac"))
    args = parser.parse_args()
    os.umask(0o077)
    folder = args.folder.resolve()
    if args.action != "backup":
        verify(folder, args.id)
        if args.action == "verify":
            print("Checkpoint verified")
            return
    require(args.resources and args.context, "Specify the local app resources and context")
    resources = args.resources.resolve()
    version = (resources / "version").read_text().strip()
    archive = resources / "runtime.tar.gz"
    require(digest(archive) == version, "Bad release archive")
    signal.signal(signal.SIGTERM, interrupt)
    with tempfile.TemporaryDirectory() as tmp:
        runtime = Path(tmp) / version
        runtime.mkdir()
        subprocess.run(
            [
                "/usr/bin/tar",
                "-xzf",
                archive,
                "-C",
                runtime,
                "./tools/bin/docker",
                "./tools/docker-config",
                "./twenty/compose.yaml",
            ],
            check=True,
        )
        installation = Installation(runtime, Path.home().resolve(), args.context)
        if args.action == "backup":
            print(installation.backup(folder))
        else:
            installation.restore(folder, args.id)
            print("Restored. Start the same version of OwnBook.")


if __name__ == "__main__":
    main()
