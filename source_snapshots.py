"""Store and read OwnBook snapshot tables even when conversion extras are absent.

Only local persistence lives here. Source-specific mapping stays in qbo_conversion.
"""

import json

from migration import require


def seed_stock(conn, originals):
    rows = (originals.get("_stock") or {}).get("rows", [])
    if not rows:
        return
    assets = dict(
        conn.exec_driver_sql(
            "SELECT source_id,local_id FROM source_directory WHERE kind='Account' AND active=1"
        ).all()
    )
    conn.exec_driver_sql(
        "CREATE TABLE source_stock (source_id TEXT PRIMARY KEY, asset INTEGER NOT NULL, body TEXT NOT NULL)"
    )
    for row in rows:
        local = assets.get(row["asset"])
        require(local, "Inventory account is missing from the destination book.")
        conn.exec_driver_sql(
            "INSERT INTO source_stock VALUES(?,?,?)",
            (row["id"], local, json.dumps(row)),
        )


def stock_snapshot(conn):
    if not conn.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE name='source_stock'"
    ).scalar():
        return []
    return [
        dict(json.loads(body), account=asset)
        for asset, body in conn.exec_driver_sql(
            "SELECT asset,body FROM source_stock ORDER BY rowid"
        )
    ]


def verify_stock(conn, originals, directory):
    expected = [
        dict(row, account=directory.get(row["asset"]))
        for row in (originals.get("_stock") or {}).get("rows", [])
    ]
    require(
        stock_snapshot(conn) == expected,
        "Reopened stock differs from verified QuickBooks quantities or values.",
    )


def seed_workforce(conn, originals):
    data = originals.get("_workforce")
    if not data:
        return
    conn.exec_driver_sql(
        "CREATE TABLE source_workforce (kind TEXT, position INTEGER, body TEXT NOT NULL, PRIMARY KEY(kind, position))"
    )
    conn.exec_driver_sql(
        "INSERT INTO source_workforce VALUES ('workforceSummary',0,?)",
        (json.dumps(data["summary"]),),
    )
    for key in ("sourceEmployees", "sourceTime"):
        if data[key]:
            conn.exec_driver_sql(
                "INSERT INTO source_workforce VALUES (?,?,?)",
                [(key, row["id"], json.dumps(row)) for row in data[key]],
            )


def workforce_snapshot(conn):
    result = dict(sourceEmployees=[], sourceTime=[])
    if conn.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE name='source_workforce'"
    ).scalar():
        for key, body in conn.exec_driver_sql(
            "SELECT kind,body FROM source_workforce ORDER BY kind,position"
        ):
            if key == "workforceSummary":
                result[key] = json.loads(body)
            else:
                result[key].append(json.loads(body))
    return result


def verify_workforce(state, originals):
    data = originals.get("_workforce")
    if data:
        require(
            state.get("workforceSummary") == data["summary"],
            "Workforce summary differs from QuickBooks.",
        )
        for key in ("sourceEmployees", "sourceTime"):
            require(
                state[key] == data[key],
                "Reopened employee or time records differ from QuickBooks.",
            )
