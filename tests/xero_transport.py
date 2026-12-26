"""Test-only Xero HTTP transport. No actual organisation or network required."""

import json
import os
from contextlib import contextmanager
from time import time
from unittest.mock import patch
from urllib.parse import urlsplit

import requests

TRIAL = b"Code,Debit,Credit\ncash,225,\nar,100,\nap,,55\ncapital,,200\nsales,,125\nfees,55,\n"


@contextmanager
def connected_demo(folder, on_response=None):
    """Run XeroTrust + pyxero with local test credentials and intercept SDK requests."""
    import xero.auth
    import xero.basemanager

    from tests.test_xero_migration import fixture

    auth = folder / "offline-xero.json"
    auth.write_text(
        json.dumps(
            {
                "client_id": "offline",
                "client_secret": None,
                "token": {
                    "access_token": "offline",
                    "token_type": "Bearer",
                    "expires_at": time() + 3600,
                },
            }
        )
    )
    auth.chmod(0o600)
    data = fixture()
    data["journals"] = data.pop("journals-2026-01")
    calls = []

    class Transport:
        utils = requests.utils

        @staticmethod
        def get(url, *, headers, params=None, **kwargs):
            kind = urlsplit(url).path.rsplit("/", 1)[-1]
            response = requests.Response()
            response.status_code = 200
            response.headers["Content-Type"] = "application/json"
            if kind == "connections":
                result = [
                    {"tenantId": "another", "tenantName": "Wrong tenant"},
                    {"tenantId": "demo", "tenantName": "Offline Xero demo"},
                ]
            else:
                assert kwargs["timeout"] == 60
                assert headers["Xero-tenant-id"] == "demo"
                params = params or {}
                calls.append((kind, params))
                rows = data.get(kind.lower(), [])
                if kind == "Journals":
                    offset = int(params["offset"])
                    rows = [r for r in rows if r["JournalNumber"] > offset][:2]
                elif "page" in params:
                    page = int(params["page"])
                    rows = rows[page - 1 : page]
                result = {"Status": "OK", kind: rows}
            response._content = json.dumps(result).encode()
            if on_response and kind != "connections":
                on_response(kind, params, response)
            return response

    with (
        patch.dict(
            os.environ,
            OWNBOOK_XERO_AUTH=str(auth),
            OWNBOOK_XERO_TENANT="demo",
        ),
        patch.object(xero.auth, "requests", Transport),
        patch.object(xero.basemanager, "requests", Transport),
    ):
        yield calls
