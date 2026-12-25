"""Archive unexpected QuickBooks collections under stable, private file names."""

import hashlib
import json

from qbo_migration import filename
from qbo_queries import PAGING, aliases


def collect(cap, kind, page, response):
    # The remote collection name is display data. Never make it a resource
    # identifier, a ledger type, a filename, or a substitute for a main list.
    for name in sorted(page.keys() - PAGING - aliases(kind) - {"Fault"}):
        if not isinstance(name, str):
            continue
        key = (
            "Extra" + hashlib.sha256(name.encode("utf-8", "surrogatepass")).hexdigest()
        )
        info = cap.meta["datasets"].setdefault(
            key,
            dict(
                sourceName=name,
                kind="entity",
                count=0,
                state="partial",
                responses=[],
                errors=[
                    dict(
                        reason="Additional data returned with a different list. Review the original response."
                    )
                ],
            ),
        )
        info["responses"].append(response)
        values = page[name]
        with (cap.folder / filename(key)).open("a", encoding="utf-8") as out:
            for obj in values if isinstance(values, list) else [values]:
                row = obj if isinstance(obj, dict) else {"value": obj}
                out.write(json.dumps(row, allow_nan=False) + "\n")
                info["count"] += 1
                cap.discover(row)
        cap.meta["counts"][key] = info["count"]
