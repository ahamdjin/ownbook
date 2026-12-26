"""Exercise the manual import review in Chrome against an isolated book."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from operations import initialize
from qbo_files.test_files import fixture
from tests.test_qbo_backup import server
from xero_files.test_files import example


def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "books"
        folder.mkdir()
        initialize(folder, "Isolated migration test", False)
        with server.serve(folder) as port:
            subprocess.run(
                ["node", str(Path(__file__).with_suffix(".mjs")), str(port)],
                input=json.dumps([fixture(), example()]).encode(),
                check=True,
            )


if __name__ == "__main__":
    main()
