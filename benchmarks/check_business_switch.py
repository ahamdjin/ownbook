"""Exercise an existing isolated two-book scratch server. No production ledger writes."""

import http.client
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from twenty.launch import sign_in_url

if __name__ == "__main__":
    # Run only against the test registry. Its port mapping must not resolve
    # to any real secondary workspace on this machine.
    c = http.client.HTTPConnection("127.0.0.1", 18317, timeout=5)
    c.request("GET", "/api/books", headers={"Host": "127.0.0.1:8317"})
    books = json.load(c.getresponse())["books"]
    c.close()
    if (
        len(books) != 2
        or set(b["name"] for b in books) != {"Northstar Studio", "New studio QA"}
        or any(
            (ROOT / "data/workspaces" / (b["id"] + ".sqlite")).exists() for b in books
        )
    ):
        raise SystemExit("Expected an isolated two-book test registry on 18317.")
    result = subprocess.run(
        ["node", ROOT / "benchmarks/check_business_switch.mjs"],
        input=sign_in_url(),
        text=True,
        timeout=340,
    )
    raise SystemExit(result.returncode)
