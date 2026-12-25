"""Run the pinned XeroTrust readers for one explicitly configured organisation."""

import json
import os
import tempfile
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from requests import RequestException

from connectors import XERO, store
from migration import require
from qbo_recovery import writer


def configured():
    uid = os.getenv("OWNBOOK_XERO_TENANT", os.getenv("LEDGERARCHIVE_XERO_TENANT", ""))
    path = Path(os.getenv("OWNBOOK_XERO_AUTH", os.getenv("LEDGERARCHIVE_XERO_AUTH", "")))
    return bool(
        uid
        and path.is_file()
        and not path.is_symlink()
        and path.stat().st_uid == os.getuid()
        and not path.stat().st_mode & 0o077
    )


def client(uid):
    from xero import Xero
    from xerotrust.authentication import credentials_from_file

    auth = credentials_from_file(Path((os.getenv("OWNBOOK_XERO_AUTH") or os.environ["LEDGERARCHIVE_XERO_AUTH"])))
    (tenant,) = [r for r in auth.get_tenants() if r["tenantId"] == uid]
    auth.tenant_id = uid
    return Xero(auth), tenant["tenantName"]


class _RateLimited(Exception):
    """End this capture without hitting the same limit on each endpoint."""


class _CheckedCollection:
    """Bound XeroTrust retries and check each pyxero page before archiving it."""

    def __init__(self, manager):
        self.manager = manager
        self.pages = set()
        self.retrying = False

    def _read(self, method, **kwargs):
        from xero.exceptions import XeroRateLimitExceeded

        try:
            rows = method(timeout=60, **kwargs)
        except XeroRateLimitExceeded as exc:
            delay = exc.response.headers.get("retry-after", "")
            if self.retrying or not delay.isdecimal() or int(delay) > 60:
                raise _RateLimited from None
            self.retrying = True
            raise  # XeroTrust honours the delay before retrying this request.
        self.retrying = False
        if not isinstance(rows, list) or any(
            not isinstance(r, dict) or not r for r in rows
        ):
            raise ValueError("Unexpected Xero collection.")
        return rows

    def all(self):
        return self._read(self.manager.all)

    def filter(self, **kwargs):
        from xerotrust.transform import DateTimeEncoder

        rows = self._read(self.manager.filter, **kwargs)
        if "offset" in kwargs:
            previous = kwargs["offset"]
            for row in rows:
                number = row["JournalNumber"]
                if type(number) is not int or number <= previous:
                    raise ValueError("Xero journal offset did not advance.")
                previous = number
        elif rows:
            digest = sha256(
                json.dumps(rows, sort_keys=True, cls=DateTimeEncoder).encode()
            ).digest()
            if digest in self.pages:
                raise ValueError("Xero returned a repeated page.")
            self.pages.add(digest)
        return rows


def save_connected(db, payload):
    from xerotrust.export import EXPORTS
    from xerotrust.transform import DateTimeEncoder

    require(
        configured() and payload.get("confirmed") is True,
        "Connect and confirm the Xero organisation.",
    )
    uid = (os.getenv("OWNBOOK_XERO_TENANT") or os.environ["LEDGERARCHIVE_XERO_TENANT"])
    require(
        payload.get("tenantId") == uid,
        "Xero organisation changed. Reload the importer.",
    )
    with writer(db), tempfile.TemporaryDirectory() as tmp:
        try:
            xero, name = client(uid)
        except Exception:  # noqa: BLE001 - Provider errors may include secrets.
            raise ValueError(
                "Cannot open this Xero organisation. Check the local connection or use exported files."
            ) from None
        folder = Path(tmp)
        failed = []
        for index, (kind, template) in enumerate(EXPORTS.items()):
            exporter = deepcopy(template)
            try:
                manager = _CheckedCollection(getattr(xero, kind.lower()))
                with (
                    folder / (exporter.file_name or exporter.files.replace("*", ""))
                ).open("xb") as out:
                    for row in exporter.items(manager, latest=None):
                        out.write(
                            (
                                json.dumps(row, cls=DateTimeEncoder, allow_nan=False)
                                + "\n"
                            ).encode()
                        )
            except _RateLimited:
                failed.extend(list(EXPORTS)[index:])
                break
            except RequestException:
                failed.append(kind)
            except OSError:
                raise ValueError(
                    "Could not store the Xero export. Check local storage and retry."
                ) from None
            except Exception:  # noqa: BLE001 - Preserve earlier categories on SDK failures.
                failed.append(kind)
        tenant = {"tenantId": uid, "tenantName": name, "failedCategories": failed}
        if failed:
            tenant["incompleteRecords"] = True
        (folder / "tenant.json").write_text(json.dumps(tenant, sort_keys=True))
        return store(db, XERO, folder), None
