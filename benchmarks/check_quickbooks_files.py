"""Browser smoke check in Twenty, with all accounting HTTP requests routed to a disposable book."""

import base64, json, os, subprocess, sys, tempfile
from pathlib import Path
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from qbo_files.test_files import fixture
from tests.test_qbo_backup import crm, ENV, Source, FILE, START, END
import qbo_backup
from twenty.launch import sign_in_url
from tests.sample_book import initialize_sample
import workspace, check_qbo_twenty

if __name__ == "__main__":
    if "--help" in sys.argv:
        print(__doc__)
        raise SystemExit(0)
    if "OWNBOOK_TEST_CLUSTER" not in os.environ:
        from isolated_tryton import execute

        execute([["benchmarks/check_quickbooks_files.py", *sys.argv[1:]]])
        raise SystemExit(0)
    with (
        tempfile.TemporaryDirectory() as temp,
        patch.object(crm, "KEY", Path(temp) / "offline.key"),
    ):
        folder = Path(temp)
        initialize_sample(folder, "Files test")
        files = []
        for item in fixture()["files"]:
            path = folder / item["name"]
            path.write_bytes(base64.b64decode(item["data"]))
            files.append(str(path))
        with (
            patch.dict(os.environ, dict(ENV, OWNBOOK_QBO_ENVIRONMENT="sandbox")),
            patch.object(qbo_backup, "connection", return_value=Source()) as provider,
            patch.object(qbo_backup, "signed_file", return_value=FILE),
            patch.object(check_qbo_twenty, "BOOKS", folder),
            check_qbo_twenty.local(workspace.Registry(folder, False)) as port,
        ):
            subprocess.run(
                ["node", "benchmarks/check_quickbooks_files.mjs"],
                input=json.dumps(
                    dict(
                        port=port,
                        login=sign_in_url(),
                        files=files,
                        start=START,
                        end=END,
                    )
                ),
                text=True,
                cwd=root,
                check=True,
            )
            assert provider.call_count == 1 and provider.call_args.args[1] == "sandbox"
