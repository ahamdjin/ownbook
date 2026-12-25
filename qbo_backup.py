"""QuickBooks Online source archive. Capture is independent of ledger conversion."""

import hashlib
import json
import os
import re
import tempfile
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import requests

import connectors as c
import qbo_aging
import qbo_queries
from preservation import additional, by_id, changes, links, pagination, projects, rates
from preservation.fields import ENHANCED, INCLUDE
import qbo_reads as reads
from quickbooks import FileTokenStore, QboRefreshTokenAuth
from quickbooks.settings import (
    BASE_URLS,
    ENTITIES,
    MAX_PAGE_SIZE,
    MINOR_VERSION,
    REPORTS,
)
from qbo_migration import LISTS, TXNS, filename, require

PROFILE = "qbo-backup-v2"
ENTITIES_ALL = tuple(x.name for x in ENTITIES) + (
    "InventoryAdjustment",
    "TaxPayment",
    "ReimburseCharge",
    "TaxClassification",
    "ChangeOrder",
    "Entitlements",
)
REPORTS_ALL = (*REPORTS, "TransactionListWithSplits", by_id.REPORT)
PDF_TYPES = (
    "Payment",
    "Invoice",
    "Estimate",
    "SalesReceipt",
    "CreditMemo",
    "PurchaseOrder",
    "RefundReceipt",
)
ACTIVE = {
    *LISTS,
    "CompanyCurrency",
    "Class",
    "Department",
    "Employee",
    "Item",
    "PaymentMethod",
    "Term",
    "CustomerType",
    "TaxCode",
    "TaxRate",
}
CORE = {*LISTS, *TXNS, "CompanyInfo", "JournalReport", "GeneralLedger"}
COLUMNS = "tx_date,txn_type,doc_num,name,memo,account_name,debt_amt,credit_amt"
GAPS = [
    "Recent changes can include deletion notices. Earlier deletions, original contents of deleted records, payroll, audit history and bank-feed matching history are outside this backup.",
    "Only current records available to the connected company and app are requested.",
    "The ledger includes earlier supported history for opening balances. Later records stay in the archive.",
    "Changes during export can affect consistency. Source counts are unknown unless supplied.",
    "Rendered PDFs may differ from the original sent copies.",
]


_sandbox = None


def use_local_sandbox(config):
    global _sandbox
    from preservation.sandbox_keychain import local_store

    if any(os.getenv("QBO_" + name) for name in ("REALM_ID","CLIENT_ID","CLIENT_SECRET","REFRESH_TOKEN")):
        return
    store = local_store(config)
    if store:
        os.environ["QBO_REALM_ID"] = store.credentials()["QBO_REALM_ID"]
        _sandbox = store


def configured():
    return _sandbox is not None or all(
        os.getenv(n)
        for n in ("QBO_CLIENT_ID", "QBO_CLIENT_SECRET", "QBO_REFRESH_TOKEN")
    )


def connection(realm, environment, token):
    require(
        configured(), "QuickBooks credentials are not configured on this server"
    )
    require(
        environment in BASE_URLS and re.fullmatch("[0-9]+", realm),
        "Invalid company context",
    )
    credentials = os.environ
    if _sandbox is not None:
        require(environment == "sandbox", "Keychain connection is sandbox only")
        credentials = _sandbox.credentials()
        require(realm == credentials["QBO_REALM_ID"], "Different QuickBooks sandbox company")
    # Keep connections alive within this backup only. OAuth and object downloads
    # have independent sessions and never inherit company cookies or headers.
    api_session = requests.Session()
    oauth_session = requests.Session()
    auth = QboRefreshTokenAuth(
        client_id=credentials["QBO_CLIENT_ID"],
        client_secret=credentials["QBO_CLIENT_SECRET"],
        refresh_token=credentials["QBO_REFRESH_TOKEN"],
        token_store=_sandbox or FileTokenStore(str(token)),
        session=oauth_session,
    )
    base = f"{BASE_URLS[environment]}/v3/company/{realm}/"

    def get(path, params, accept="application/json"):
        # Intuit's management resource has its own route on the same OAuth2 host.
        features = path == "entitlements"
        url = (
            f"{BASE_URLS[environment]}/manage/entitlements/v3/{realm}"
            if features
            else base + path
        )
        response = api_session.get(
            url,
            params={} if features else {"minorversion": MINOR_VERSION, **params},
            auth=auth,
            headers={"Accept": accept, **({"Content-Type": "text/plain"} if path == "cdc" else {})},
            timeout=60,
            allow_redirects=False,
        )
        response.raise_for_status()
        require(response.status_code == 200, "Unexpected HTTP response")
        return response

    def close():
        api_session.close()
        oauth_session.close()

    get.close = close
    get.projects = projects.reader(auth, environment)
    return get


FAULTS = {
    "5030": "This API is unavailable in the company region.",
    "5020": "Access denied. Check report permissions with the company administrator.",
    "9347": "Change orders require an eligible plan with the Construction add-on.",
    "610": "Intuit could not find this record. Check inactive or deleted records.",
}


def fault_code(response):
    try:
        errors = response.json()["Fault"]["Error"]
        if len(errors) == 1:
            return str(errors[0]["code"])
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        pass
    return None


def reason(exc):
    # Never store request headers, signed download URLs or OAuth errors in diagnostics.
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        status = f"HTTP {exc.response.status_code}"
        # Only local messages for recognized faults. Never echo Intuit payloads.
        code = fault_code(exc.response)
        if code in FAULTS:
            return f"{status} · Intuit {code} · {FAULTS[code]}"
        return status
    if type(exc) in (ValueError, reads.Oversize):
        return str(exc)[:120]
    return type(exc).__name__


def signed_file(uri):
    require(
        isinstance(uri, str) and uri.startswith("https://"),
        "Invalid temporary file URL",
    )
    target = urlsplit(uri)
    host = target.hostname or ""
    require(
        target.scheme == "https"
        and not target.username
        and not target.password
        and target.port in (None, 443)
        and (
            host.endswith(".intuit.com")
            or re.fullmatch(
                r"intuit-[a-z0-9.-]+\.s3[.-][a-z0-9.-]*amazonaws\.com", host
            )
        ),
        "File host needs review",
    )
    with requests.Session() as session:
        session.trust_env = False
        r = session.get(uri, timeout=60, allow_redirects=False)
        r.raise_for_status()
        require(r.status_code == 200, "Unexpected file redirect")
        return r.content


def has_file(obj):
    return (
        any(
            obj.get(k)
            for k in (
                "FileName",
                "FileAccessUri",
                "TempDownloadUri",
                "TempDownloadUrl",
                "ContentType",
            )
        )
        or obj.get("Size") is not None
    )


def download_attachment(get, obj, entry):
    # A query can finish long after the first temporary links have expired.
    # Retry with an authenticated URL lookup, never with OAuth on the storage host.
    uid = entry["id"]
    url = obj.get("TempDownloadUri") or obj.get("TempDownloadUrl")
    for attempt in range(2):
        try:
            if not url or attempt:
                response = get("download/" + uid, {}, "text/plain")
                url = response.text.strip()
                if url.startswith(('"', "{")):
                    value = json.loads(url)
                    url = (
                        (value.get("TempDownloadUrl") or value.get("TempDownloadUri"))
                        if isinstance(value, dict)
                        else value
                    )
            body = signed_file(url)
            require(
                body and (obj.get("Size") is None or int(obj["Size"]) == len(body)),
                "Attachment size mismatch",
            )
            if attempt:
                entry["refreshed"] = True
            return body
        except (requests.RequestException, ValueError, TypeError, AttributeError):
            if attempt:
                raise


def periods(start, end):
    first, last = map(date.fromisoformat, (start, end))
    require(first <= last and first > date.min, "Invalid report period")
    while first <= last:
        stop = min(first + timedelta(days=min(179, (last - first).days)), last)
        yield first.isoformat(), stop.isoformat()
        if stop == last:
            break
        first = stop + timedelta(days=1)


CHECKPOINTS = {"OpeningTrialBalance": "from", "HistoryTrialBalance": "historyFrom"}


def prior_day(day):
    return (date.fromisoformat(day) - timedelta(days=1)).isoformat()


def ledger_windows(meta):
    if "historyFrom" in meta:
        yield from periods(meta["historyFrom"], prior_day(meta["from"]))
    yield from periods(meta["from"], meta["through"])


def ledger_detail(body):
    from qbo_reports import column

    keys = {column(c) for c in body.get("Columns", {}).get("Column", [])}
    return {"date", "type"} <= keys and (
        "natural" in keys or {"debit", "credit"} <= keys
    )


class Capture:
    def __init__(self, folder, realm, environment, start, end, get):
        self.folder, self.get = folder, reads.Reads(get)
        self.windows = list(periods(start, end))
        self.meta = {
            "profile": PROFILE,
            "realm": realm,
            "environment": environment,
            "from": start,
            "through": end,
            "counts": {},
            "datasets": {},
            "limitations": GAPS,
            "minorVersion": MINOR_VERSION,
            "agingCheck": 1,
            "reportWindows": 1,
            "queryEvidence": 1,
            "changeCheck": 1,
            "individualReads": 1,
        }
        self.checkpoint = None
        self.serial = 0
        self.project_reader = getattr(get, "projects", None)
        self.project_ids = set()
        self.references = {kind: set() for kind in by_id.KINDS}
        self.individual_attempts = {kind: set() for kind in by_id.KINDS}
        self.files = []
        for name in ("raw", "files"):
            (folder / name).mkdir(mode=0o700)

    def preserve(self, name, params, resp, *, suffix="json", endpoint=None):
        self.serial += 1
        key = f"raw/{self.serial:06d}-{name}.{suffix}"
        (self.folder / key).write_bytes(resp.content)
        entry = {"path": key, "params": params}
        if endpoint:
            entry["endpoint"] = endpoint
            if endpoint.startswith("reports/") or endpoint in ("query", "graphql"):
                entry["status"] = resp.status_code
        self.meta["datasets"][name]["responses"].append(entry)
        if self.checkpoint:
            self.checkpoint.raw(name, entry, resp.content)
        return key

    def fetch(self, name, path, **params):
        try:
            return self.fetch_once(name, path, params)
        except requests.exceptions.JSONDecodeError:
            # Preserve the incomplete body, then try the exact same page once.
            return self.fetch_once(name, path, params)

    def fetch_once(self, name, path, params):
        track_attempts = path.startswith("reports/") or path == "query"
        keep_endpoint = track_attempts or path == "cdc" or name == links.NAME or name in self.references

        def keep_error(response):
            # Never save OAuth exchanges, request headers or HTML error pages.
            try:
                data = response.json()
            except ValueError:
                return
            if not isinstance(data,dict):
                return
            report=path.startswith("reports/")
            if isinstance(data.get("Fault"),dict) or (report and "Header" in data and "Rows" in data):
                self.preserve(name, params, response, endpoint=path)
                if report and reads.limited(data):
                    raise reads.Oversize("QuickBooks report exceeds a source limit")

        try:
            resp = self.get(path, params, on_retry=keep_error if track_attempts else None)
        except requests.HTTPError as exc:
            if keep_endpoint and exc.response is not None:
                keep_error(exc.response)
            raise
        self.preserve(
            name, params, resp, endpoint=path if keep_endpoint else None
        )
        body = resp.json(parse_float=str)
        if path.startswith("reports/") and reads.limited(body):
            raise reads.Oversize("QuickBooks marked this report incomplete")
        require(
            isinstance(body, dict) and "Fault" not in body,
            "QuickBooks returned a fault",
        )
        return body

    def discover(self, value, kind="", report=False):
        by_id.discover({**self.references, projects.NAME: self.project_ids}, value, kind, report)

    def check_count(self, name, where, info):
        # Use the *same* active/inactive predicate as the page. Currency
        # queries explicitly do not support COUNT(*).
        if name == "CompanyCurrency":
            info["countMethod"] = "unsupported"
        else:
            try:
                result = self.fetch(name, "query", query=f"SELECT COUNT(*) FROM {name}{where}")
                value = qbo_queries.count_result(result["QueryResponse"])
            except (requests.RequestException, ValueError, KeyError, TypeError):
                info["countMethod"] = "unavailable"
            else:
                if info.get("sourceCount", value) != value:
                    info.setdefault("errors", []).append(
                        dict(reason="QuickBooks returned conflicting counts. Run a new backup.")
                    )
                info["countMethod"] = "query"
                info["sourceCount"] = value
                return
        info.setdefault("warnings", []).append(
            dict(reason="QuickBooks did not confirm the total. Check this list against the source.")
        )

    def query_page(self, name, info, query, offset):
        # Preserve the active/inactive filter if Intuit rejects extra fields.
        # Acceptance of the parameter alone is not proof of field coverage.
        if name in ENHANCED and info.get("fieldRead") != "standard":
            try:
                body = self.fetch(name, "query", query=query, include=INCLUDE)
            except requests.HTTPError as exc:
                if reads.status(exc) not in (400, 403, 422):
                    raise
            except ValueError as exc:
                if str(exc) != "QuickBooks returned a fault":
                    raise
            else:
                page = body.get("QueryResponse")
                if isinstance(page, dict) and "Fault" not in page:
                    info["fieldRead"] = "expandedRequested"
                    return page
            info["fieldRead"] = "standard"
            info.setdefault("warnings", []).append(dict(
                position=offset, reason="Expanded custom fields unavailable. Retried with standard fields."
            ))
        return self.fetch(name, "query", query=query)["QueryResponse"]

    def records(self, name, info):
        if name == projects.NAME:
            yield from projects.capture(self, info)
            return
        if name == links.NAME:
            yield from links.recover(self, info)
            return
        if name == changes.NAME:
            yield from changes.capture(self, info, ENTITIES_ALL)
            return
        if name in self.references:
            yield from by_id.capture(self, name, info)
            return
        if name == "CompanyInfo":
            company = self.fetch(name, "companyinfo/" + self.meta["realm"])[
                "CompanyInfo"
            ]
            self.meta["company"] = company.get("CompanyName")
            yield company
            return
        if name == "Entitlements":
            from qbo_features import parse_features

            resp = self.get("entitlements", {}, "application/xml")
            is_json = resp.content.lstrip().startswith(b"{")
            self.preserve(name, {}, resp, suffix="json" if is_json else "xml")
            yield parse_features(resp.content, is_json)
            return
        if name == "Preferences":
            yield self.fetch(name, "preferences")["Preferences"]
            return
        if name == "TaxClassification":
            payload = self.fetch(name, "taxclassification")
            yield from payload["QueryResponse"][name]
            return
        if name == rates.NAME and (codes := rates.currencies(self)):
            yield from rates.capture(self, info, codes, MAX_PAGE_SIZE)
            return
        pages = pagination.Pages(self, name, info)
        offset = 1
        where = " WHERE Active IN (true, false)" if name in ACTIVE else ""
        while True:
            query = f"SELECT * FROM {name}{where} STARTPOSITION {offset} MAXRESULTS {MAX_PAGE_SIZE}"
            try:
                page = self.query_page(name, info, query, offset)
            except requests.HTTPError as exc:
                if (
                    offset == 1
                    and where
                    and exc.response is not None
                    and exc.response.status_code == 400
                ):
                    info.setdefault("errors", []).append(
                        dict(reason="Inactive records could not be requested")
                    )
                    where = ""
                    continue
                info.setdefault("errors", []).append(
                    dict(position=offset, reason=reason(exc))
                )
                return
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                info.setdefault("errors", []).append(
                    dict(position=offset, reason=reason(exc))
                )
                return
            require(isinstance(page, dict), "Unexpected query response")
            keys = set(page) - qbo_queries.PAGING
            aliases = qbo_queries.aliases(name)
            additional.collect(self, name, page, info["responses"][-1])
            require(not keys or len(keys & aliases) == 1, "Unexpected query response")
            keys &= aliases
            rows = page[next(iter(keys))] if keys else []
            require(
                isinstance(rows, list)
                and page.get("startPosition", offset) == offset
                and len(rows) <= MAX_PAGE_SIZE,
                "Unexpected page size or offset",
            )
            yield from pages.collect(rows, offset, info["responses"][-1]["path"])
            if "totalCount" in page:
                try:
                    count = qbo_queries.total(page["totalCount"])
                except ValueError:
                    pages.problem(offset, "Invalid QuickBooks record count")
                else:
                    if info.get("sourceCount", count) != count:
                        pages.problem(offset, "Source count changed. Check the list and back up again.")
                    info.setdefault("sourceCount", count)
                    info.setdefault("countMethod", "page")
            if offset == 1 and (
                "sourceCount" not in info
                or info["sourceCount"] == len(rows) == MAX_PAGE_SIZE
            ):
                inline = info.get("sourceCount")
                self.check_count(name, where, info)
                if inline is not None and inline != info.get("sourceCount"):
                    pages.uncertain = True
            if not pages.more(offset, page, rows, MAX_PAGE_SIZE):
                return
            offset += len(rows)

    def reports(self, name, info):
        report = "TrialBalance" if name in CHECKPOINTS else name
        windows = self.windows
        if name == by_id.REPORT:
            report = "TransactionList"
            windows = ledger_windows(self.meta)
        elif name in ("JournalReport", "GeneralLedger"):
            windows = ledger_windows(self.meta)
        elif name in CHECKPOINTS:
            prior = prior_day(self.meta[CHECKPOINTS[name]])
            windows = [(prior, prior)]
        elif name in {
            "BalanceSheet",
            "TrialBalance",
            "AgedPayables",
            "AgedReceivables",
            "AgedPayableDetail",
            "AgedReceivableDetail",
            "InventoryValuationSummary",
            "AccountList",
        }:
            windows = [(self.meta["from"], self.meta["through"])]
        info["windows"] = []
        for interval in windows:
            pending = [interval]
            # Limit extra calls during a service outage. Only explicit size
            # failures can lead to deep partitioning.
            splits, timeouts = 0, 0
            while pending:
                start, end = pending.pop()
                try:
                    body, selected = self.report_part(name, report, start, end, info)
                except (
                    requests.RequestException,
                    ValueError,
                    KeyError,
                    TypeError,
                ) as exc:
                    timeout = isinstance(exc, requests.ReadTimeout) or reads.status(
                        exc
                    ) in (408, 504)
                    oversize = (
                        isinstance(exc, reads.Oversize) or reads.status(exc) == 413
                    )
                    if (
                        (name in reads.TRANSACTIONS or name == by_id.REPORT)
                        and start < end
                        and splits < 64
                        and (oversize or (timeout and timeouts < 2))
                    ):
                        splits += 1
                        timeouts += int(timeout)
                        pending.extend(reversed(reads.split(start, end)))
                        info.setdefault("warnings", []).append(
                            dict(
                                start=start,
                                end=end,
                                reason="Retried in shorter periods after "
                                + ("a timeout" if timeout else "a report limit"),
                            )
                        )
                        continue
                    info.setdefault("errors", []).append(
                        dict(start=start, end=end, reason=reason(exc))
                    )
                    continue
                window = dict(start=start, end=end, path=selected)
                if self.checkpoint:
                    self.checkpoint.report_period(name,window)
                info["windows"].append(window)
                yield body

    def report_part(self, name, report, start, end, info):
        # Intuit names this report GeneralLedger in the reference and
        # GeneralLedgerDetail in the report guide. Keep each response and
        # explicitly select the raw file for reconciliation.
        primary = None
        try:
            body = self.request_report(name, report, start, end, info)
            primary = body, info["responses"][-1]["path"]
            if (
                name != "GeneralLedger"
                or ledger_detail(body)
                or not body["Rows"].get("Row")
            ):
                return primary
        except requests.HTTPError as exc:
            if name != "GeneralLedger" or reads.status(exc) not in (400, 404):
                raise
        try:
            detail = self.request_report(name, "GeneralLedgerDetail", start, end, info)
            if primary and (not ledger_detail(detail) or not detail["Rows"].get("Row")):
                raise ValueError("No transaction detail returned")
        except (ValueError, requests.RequestException, KeyError, TypeError) as exc:
            if (
                not primary
                or isinstance(exc, reads.Oversize)
                or reads.status(exc) == 413
            ):
                raise
            info.setdefault("warnings", []).append(
                dict(
                    start=start,
                    end=end,
                    reason="Kept summary only. Ledger detail unavailable.",
                )
            )
            return primary
        info.setdefault("warnings", []).append(
            dict(
                start=start,
                end=end,
                reason="Used GeneralLedgerDetail for transaction detail",
            )
        )
        return detail, info["responses"][-1]["path"]

    def request_report(self, name, report, start, end, info):
        params = dict(start_date=start, end_date=end, accounting_method="Accrual")
        if report == "TransactionList":
            params.pop("accounting_method", None)
        if name == by_id.REPORT:
            params = dict(start_date=start, end_date=end, transaction_type=by_id.FILTER)
        if name in qbo_aging.REPORTS:
            params = qbo_aging.params(name, end)
        if name == "JournalReport":
            params.pop("accounting_method")
            params["columns"] = COLUMNS
        options = [params.pop("columns", None)]
        if report == "GeneralLedger":
            # Intuit's public sample uses subt_nat_amount. Some companies
            # return explicit debit/credit columns with the standard fields.
            base = "tx_date,txn_type,doc_num,name,memo,account_name"
            options = [base + ",subt_nat_amount", base, None]
        elif name == "JournalReport":
            options.append(None)
        for i, columns in enumerate(options):
            try:
                fields = {"columns": columns} if columns else {}
                body = self.fetch(name, "reports/" + report, **params, **fields)
            except requests.HTTPError as exc:
                if not columns or reads.status(exc) != 400:
                    raise
                continue
            if name == "GeneralLedger" and columns and body.get("Rows", {}).get("Row"):
                if not ledger_detail(body):
                    continue
            if i:
                info.setdefault("warnings", []).append(
                    dict(
                        start=start,
                        end=end,
                        reason="Used alternate columns"
                        if columns
                        else "Only default columns available",
                    )
                )
            break
        require("Header" in body and "Rows" in body, "Missing report envelope")
        return body

    def attachment_details(self, obj, info):
        if not obj.get("sparse") and (has_file(obj) or obj.get("Note")):
            return obj
        uid = obj.get("Id")
        try:
            require(isinstance(uid, str) and uid.isdigit(), "Invalid attachment ID")
            detail = self.fetch("Attachable", "attachable/" + uid).get("Attachable")
            require(
                isinstance(detail, dict) and detail.get("Id") == uid,
                "Attachment details do not match the requested ID",
            )
            merged = {**obj, **detail}
            require(
                has_file(merged) or merged.get("Note"), "Attachment metadata incomplete"
            )
            return merged
        except (
            requests.RequestException,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
        ) as exc:
            info.setdefault("errors", []).append(
                dict(id=uid, reason="Attachment details unavailable · " + reason(exc))
            )
            return obj

    def dataset(self, name, is_report=False):
        info = self.meta["datasets"][name] = dict(
            kind="report" if is_report else {changes.NAME: "changes", links.NAME: "linked"}.get(name,"entity"),
            count=0, responses=[]
        )
        with (self.folder / filename(name)).open("x", encoding="utf-8") as out:
            try:
                for obj in (self.reports if is_report else self.records)(name, info):
                    if name == "Attachable":
                        obj = self.attachment_details(obj, info)
                    self.discover(obj, name, is_report)
                    out.write(json.dumps(obj, allow_nan=False) + "\n")
                    info["count"] += 1
                    inventory_date = (
                        name == "Item"
                        and obj.get("Type") == "Inventory"
                        and obj.get("InvStartDate")
                    )
                    if name in TXNS or inventory_date:
                        # Retain even malformed rows. Do not derive unbounded report
                        # requests from invalid dates or change the chosen report range.
                        try:
                            day = date.fromisoformat(inventory_date or obj["TxnDate"])
                            if day > date.min and day.isoformat() < self.meta.get(
                                "historyFrom", self.meta["from"]
                            ):
                                self.meta["historyFrom"] = day.isoformat()
                        except (ValueError, TypeError, KeyError):
                            info.setdefault("errors", []).append(
                                dict(
                                    reason="Invalid transaction date", id=obj.get("Id")
                                )
                            )
            except (
                requests.RequestException,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
            ) as e:
                info.setdefault("errors", []).append(dict(reason=reason(e)))
        info["state"] = (
            ("partial" if info["count"] else "unavailable")
            if info.get("errors")
            else "saved"
        )
        self.meta["counts"][name] = info["count"]
        if self.checkpoint:
            self.checkpoint.datasets(self, name)

    def binary(self, name, obj, *, validate=None):
        uid = obj.get("Id")
        attachment = name == "Attachable"
        entry = {
            "entity": name,
            "id": uid,
            "name": obj.get("FileName") if attachment else f"{name}-{uid}.pdf",
        }
        if attachment:
            entry["links"] = obj.get("AttachableRef") or []
            entry["name"] = entry["name"] or f"Attachment-{uid}.bin"
            if not has_file(obj) and obj.get("Note") and not obj.get("sparse"):
                return
        self.files.append(entry)
        if not attachment and (self.get.throttled or self.get.auth_failed):
            entry.update(
                state="unavailable",
                notRequested=True,
                reason="QuickBooks rate limit. Retry the backup later."
                if self.get.throttled
                else "Reconnect QuickBooks and retry the backup.",
            )
            return
        try:
            require(isinstance(uid, str) and uid.isdigit(), "Invalid file reference")
            if attachment:
                body = download_attachment(self.get, obj, entry)
            else:
                for _ in range(2):
                    body = self.get(
                        f"{name.lower()}/{uid}/pdf", {}, "application/pdf"
                    ).content
                    if body.startswith(b"%PDF-") and b"%%EOF" in body[-1024:]:
                        break
                else:
                    raise ValueError("Incomplete PDF after retry")
            if validate:
                validate()
            digest = hashlib.sha256(body).hexdigest()
            path = "files/" + digest + (".bin" if attachment else ".pdf")
            (self.folder / path).write_bytes(body)
            entry.update(path=path, sha256=digest, size=len(body), state="saved")
        except (requests.RequestException, ValueError, TypeError, AttributeError) as e:
            entry.update(state="unavailable", reason=reason(e))

    def run(self):
        # Finish the financial controls before per-record downloads can exhaust
        # the request budget. Resolve original files before generated copies.
        for name in ENTITIES_ALL:
            if name not in self.references and name not in (
                "Attachable",
                "Entitlements",
                rates.NAME,
            ):
                self.dataset(name)
        if rates.NAME in ENTITIES_ALL:
            self.dataset(rates.NAME)
        checks = [
            "JournalReport",
            "GeneralLedger",
            "TrialBalance",
            "OpeningTrialBalance",
        ]
        if "historyFrom" in self.meta:
            checks.append("HistoryTrialBalance")
        for name in checks:
            self.dataset(name, True)
        for name in REPORTS_ALL:
            if name not in checks:
                self.dataset(name, True)
        self.dataset("Attachable")
        for name in self.references:
            self.dataset(name)
        self.dataset("Entitlements")
        if self.project_reader is not None:
            self.dataset(projects.NAME)
        self.missing_links = links.missing(self)
        if self.missing_links[1]:
            self.dataset(links.NAME)
        del self.missing_links
        if self.checkpoint:
            self.checkpoint.ready(self)
        for name, obj in links.documents(self.folder, ("Attachable", *PDF_TYPES)):
            before = len(self.files)
            self.binary(name, obj)
            if self.checkpoint and len(self.files) > before:
                self.checkpoint.document(self, self.files[-1])
        # Read changes last so optional queries cannot crowd out original files.
        self.dataset(changes.NAME)
        return self.finish()

    def finish(self):
        with (self.folder / "documents.jsonl").open("x") as out:
            for entry in self.files:
                out.write(json.dumps(entry) + "\n")
        self.meta["documents"] = {
            "requested": sum(not e.get("notRequested") for e in self.files),
            "saved": sum(e["state"] == "saved" for e in self.files),
        }
        self.meta["blocked"] = [
            n for n, v in self.meta["datasets"].items() if v["state"] != "saved"
        ]
        (self.folder / "source.json").write_text(json.dumps(self.meta, sort_keys=True))
        return self.meta


def backup(db, realm, environment, start, end, token, *, on_start=None):
    c.check(c.QBO)
    get = connection(realm, environment, token)
    from qbo_recovery import Checkpoint, seal, writer

    from contextlib import ExitStack

    with ExitStack() as resources:
        if hasattr(get, "close"):
            resources.callback(get.close)
        resources.enter_context(writer(db))
        folder = resources.enter_context(tempfile.TemporaryDirectory())
        cap = Capture(Path(folder), realm, environment, start, end, get)
        cap.checkpoint = Checkpoint(db, cap.meta)
        if on_start:
            on_start(cap.checkpoint.key)
        info = cap.run()
        require(
            any(info["counts"].values())
            or any(d["responses"] for d in info["datasets"].values()),
            cap.get.connection_error,
        )
        return seal(db, cap.checkpoint.key, cap)
