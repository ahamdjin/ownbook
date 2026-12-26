"""Access this container's PostgreSQL tools without a host Docker socket."""
import os
from pathlib import Path

STORE = Path(__file__).resolve().parent / "data/tryton"


def postgres(tool, *args):
    if tool == "pg_restore":
        return [tool, *args], None
    password = (STORE / "pg.env").read_text().splitlines()[0].split("=", 1)[1]
    return [tool, "-h", "127.0.0.1", "-p", "25488", "-w", *args], dict(os.environ, PGPASSWORD=password)
