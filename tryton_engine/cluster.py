"""Keep disposable migration test databases and pending markers outside working books."""

import os
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "data/tryton"
TEST = os.getenv("OWNBOOK_TEST_CLUSTER", os.getenv("LEDGERARCHIVE_TEST_CLUSTER"))
STORE = LOCAL
PORT = 15488
if TEST is not None:
    STORE = Path(TEST).resolve(strict=True)
    if (
        STORE.parent != ROOT / "data/migration-audit"
        or not STORE.name.startswith("isolated-")
        or STORE.stat().st_uid != os.getuid()
        or STORE.stat().st_mode & 0o077
    ):
        raise ValueError("Invalid temporary test cluster")
    PORT = int((STORE / "port").read_text())
    if not 49152 <= PORT <= 65535:
        raise ValueError("Expected a private test port")


def check_uri(uri):
    if not re.fullmatch(
        rf"postgresql://tryton:[a-f0-9]{{48}}@127\.0\.0\.1:{PORT}/", uri
    ):
        raise ValueError("Expected the selected local accounting cluster")


# Keep headroom for WAL, checkpoints and Twenty on the shared local volume.
# This is a minimum, not a prediction of the final size of an imported book.
MIN_FREE_MIB = 512


def database_free_bytes():
    if TEST is not None:
        return shutil.disk_usage(STORE).free
    # The Mac and the Colima volume can have very different amounts of space.
    try:
        result = subprocess.run(
            [
                "docker",
                "--context",
                "colima-ledgerarchive",
                "exec",
                "ledgerarchive-accounting-pg",
                "df",
                "-Pk",
                "/var/lib/postgresql/data",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=8,
        )
        _, row = result.stdout.strip().splitlines()
        columns = row.split()
        return int(columns[3]) * 1024
    except (OSError, subprocess.SubprocessError, IndexError, ValueError):
        raise ValueError(
            "Could not check accounting database space. Check the local OwnBook "
            "database service and retry. Your saved backup is unchanged."
        ) from None


def require_book_space(folder):
    for label, available in (
        ("local storage", shutil.disk_usage(folder).free),
        ("the accounting database", database_free_bytes()),
    ):
        if available < MIN_FREE_MIB * 1024**2:
            raise ValueError(
                f"Low space on {label}. Make at least {MIN_FREE_MIB} MiB available "
                "before verifying or creating a book. Keep your original backup and retry."
            )
