"""Run the isolated Tryton interpreter. Never send credentials via argv or stdout."""

import configparser
import json
import os
import re
import sys

import psycopg
from psycopg import sql

if __package__:
    from .cluster import STORE, check_uri
else:
    from cluster import STORE, check_uri

CONF = STORE / "tryton.conf"


def connect(db):
    cfg = configparser.ConfigParser()
    cfg.read(CONF)
    uri = cfg.get("database", "uri")
    check_uri(uri)
    return psycopg.connect(uri + db, autocommit=True, connect_timeout=5)


def run(payload):
    key = payload["key"]
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Invalid workspace")
    database = "la_" + key
    action = payload["action"]
    if action == "create":
        with connect("postgres") as admin:
            admin.execute("SELECT pg_advisory_lock(201022)")
            admin.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE la_template").format(
                    sql.Identifier(database)
                )
            )
        return {}
    if action == "preview":
        database = "la_preview"
        with connect("postgres") as admin:
            admin.execute("SELECT pg_advisory_lock(201022)")
            if not admin.execute(
                "SELECT 1 FROM pg_database WHERE datname='la_preview'"
            ).fetchone():
                admin.execute("CREATE DATABASE la_preview TEMPLATE la_template")
    if action == "resolve":
        tid = payload["tid"]
        if not re.fullmatch("la_" + key + "_[0-9a-f]{32}", tid):
            raise ValueError("Invalid batch")
        with connect(database) as conn:
            if conn.execute(
                "SELECT 1 FROM pg_prepared_xacts WHERE gid=%s AND database=current_database()",
                (tid,),
            ).fetchone():
                query = (
                    "COMMIT PREPARED {}"
                    if payload["commit"]
                    else "ROLLBACK PREPARED {}"
                )
                conn.execute(sql.SQL(query).format(sql.Literal(tid)))
            if payload["commit"]:
                if not conn.execute(
                    "SELECT 1 FROM la_book WHERE tid=%s", (tid,)
                ).fetchone():
                    raise ValueError("Missing committed batch")
        return {}
    if action not in ("prepare", "preview", "audit"):
        raise ValueError("Unknown operation")
    if action == "preview":
        # Every dry run uses the same scratch schema until process() rolls
        # back. A session lock survives Tryton retries and releases on exit.
        with connect(database) as guard:
            guard.execute("SELECT pg_advisory_lock(201023)")
            return run_tryton(database, payload)
    return run_tryton(database, payload)


def run_tryton(database, payload):
    os.environ["TRYTOND_CONFIG"] = str(CONF)
    os.environ["DB_NAME"] = database
    from proteus import config

    cfg = config.set_trytond(database=database, config_file=str(CONF))
    from posting import process

    return process(cfg, database, payload)


if __name__ == "__main__":
    print(json.dumps(run(json.load(sys.stdin))))
