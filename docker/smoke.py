"""Release gate for an empty disposable Compose project only."""
from datetime import date
import json
from pathlib import Path
import sys
from urllib.request import Request, urlopen
from uuid import uuid4

ORIGIN = "http://127.0.0.1:28317"
NAME = "OwnBook release fixture"


def api(path="", body=None):
    req = Request(ORIGIN + "/api/books" + path,
                  data=json.dumps(body).encode() if body is not None else None,
                  headers={"Content-Type": "application/json", "X-Ledger": "local", "Origin": ORIGIN})
    with urlopen(req, timeout=180) as response:
        return json.load(response)


def smoke(mode, path):
    if mode == "create":
        if path.exists() or api()["books"]:
            raise RuntimeError("The release smoke test needs an empty test volume.")
        # Browser first launch has a separate path from explicit API creation.
        with urlopen(ORIGIN + "/", timeout=180) as response:
            assert b"/assets/app.js" in response.read()
        [default] = api()["books"]
        assert default["name"] == "My business" and not default["sample"]
        key = "/" + api("", {"name": NAME})["id"]
        book = api(key)
        accounts = {a["name"]: a["id"] for a in book["accounts"]}
        assert not book["acts"] and book["engine"] == "Tryton / PostgreSQL"

        def write(op, **payload):
            return api(key, dict(op=op, request=uuid4().hex,
                                 version=api(key)["company"]["version"], **payload))["id"]

        customer = write("contact", kind="Customer", name="Example customer")
        write("post", kind="Sale", contact=customer, day=date.today().isoformat(),
              bank=accounts["Checking"], items=[{"account": accounts["Service revenue"], "amount": "37.25"}])
    elif mode != "verify":
        raise ValueError("Choose create or verify")
    listing = api()
    assert not listing["sources"] and len(listing["books"]) == 2
    [default] = [row for row in listing["books"] if row["name"] == "My business"]
    blank = api("/" + default["id"])
    assert not default["sample"] and not blank["company"]["source"]
    assert not blank["contacts"] and not blank["acts"] and not blank["sourceDirectory"]
    assert blank["accounts"] and all(row["net"] == 0 for row in blank["reports"]["trial"])
    [company] = [row for row in listing["books"] if row["name"] == NAME]
    assert company["name"] == NAME and not company["sample"]
    key = "/" + company["id"]
    result = api(key)
    [sale] = result["acts"]
    assert sale["kind"] == "Sale" and sale["total"] == 3725
    audit = api(key + "/check")
    assert audit["entries"] == 1 and audit["engine"] == "Tryton / PostgreSQL" and audit["tryton"]
    snapshot = json.dumps([default, company, sale, audit], sort_keys=True)
    if mode == "create":
        path.write_text(snapshot)
    else:
        assert snapshot == path.read_text()
    with urlopen(ORIGIN + "/", timeout=60) as response:
        assert b"/assets/app.js" in response.read()
    print("PASS", mode, "USD 37.25, journal and native posting verified")


if __name__ == "__main__":
    smoke(sys.argv[1], Path(sys.argv[2]))
