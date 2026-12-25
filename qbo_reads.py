"""Resilience for read-only accounting API calls within one backup."""

import hashlib
import json
import re
from datetime import date, timedelta
from time import sleep

import requests

from migration import require

LEDGER = {"JournalReport", "GeneralLedger"}
TRANSACTIONS = LEDGER | {
    "TransactionList",
    "TransactionListWithSplits",
    "ProfitAndLossDetail",
    "InventoryValuationDetail",
    "TransactionListByCustomer",
    "TransactionListByVendor",
}
TRANSPORT = (
    requests.Timeout,
    requests.ConnectionError,
    requests.exceptions.ChunkedEncodingError,
)


def status(error):
    response = getattr(error, "response", None)
    return response.status_code if response is not None else None


class Reads:
    """Replay exactly the same GET. Never retry a write or log a signed URL."""

    def __init__(self, get):
        self.get = get
        self.throttled = False
        self.auth_failed = False
        self.failures = 0
        self.offline = False

    @property
    def connection_error(self):
        if self.offline:
            return "QuickBooks could not be reached. Check your network and DNS, then retry or import your exported files."
        if self.auth_failed:
            return "QuickBooks authorization failed. Reconnect and retry the backup."
        if self.throttled:
            return "QuickBooks temporarily limited requests. Try again later."
        return "No QuickBooks data returned. Check the connection before retrying."

    def __call__(self, path, params, *args, on_retry=None):
        require(
            not self.throttled,
            "Paused after repeated QuickBooks rate limits. Retry backup later.",
        )
        require(
            not self.auth_failed,
            "Check the QuickBooks connection and retry the backup.",
        )
        require(not self.offline, self.connection_error)
        for attempt in range(3):
            try:
                result = self.get(path, params, *args)
            except requests.RequestException as exc:
                # The connector may refresh OAuth during GET preparation. Do
                # not replay or archive a failed token exchange.
                if getattr(exc.request, "method", "GET") != "GET":
                    self.auth_failed = True
                    raise ValueError(
                        "QuickBooks authorization failed. Reconnect and retry the backup."
                    ) from None
                if isinstance(exc, requests.ConnectionError) and any(
                    msg in str(exc).lower() for msg in ("nameresolutionerror", "failed to resolve", "name resolution")
                ) and attempt == 2:
                    self.offline = True
                    raise ValueError(self.connection_error) from None
                code = status(exc)
                if code == 429:
                    delay = exc.response.headers.get("Retry-After", "60")
                    delay = (
                        max(60, int(delay))
                        if re.fullmatch(r"[0-9]{1,8}", delay)
                        else 60
                    )
                    if attempt or delay > 120:
                        self.throttled = True
                        raise
                elif (
                    isinstance(exc, TRANSPORT)
                    and not isinstance(exc, requests.exceptions.SSLError)
                ) or code in (408, 500, 502, 503, 504):
                    self.failures += 1
                    if (
                        self.failures >= 4
                        or attempt == 2
                        or (attempt and isinstance(exc, requests.Timeout))
                    ):
                        raise
                    delay = 2**attempt
                else:
                    raise
                if on_retry is not None and exc.response is not None:
                    on_retry(exc.response)
                sleep(delay)
            else:
                self.failures = 0
                return result


class Oversize(ValueError):
    pass


def limited(body):
    """Recognize explicit incomplete-result signals, never infer from row counts."""
    if not isinstance(body, dict):
        return False
    fault = body.get("Fault")
    if isinstance(fault, dict):
        errors = fault.get("Error", [])
        for e in errors if isinstance(errors, list) else [errors]:
            if isinstance(e, dict) and re.search(
                r"(?:too (?:large|many (?:rows|columns|cells|transactions|records))|(?:report|rows|cells|size).{0,40}exceed|(?:reduce|narrow|shorten).{0,20}date range|report.{0,20}truncated)",
                str(e.get("Message", "")) + " " + str(e.get("Detail", "")),
                re.I,
            ):
                return True
    header = body.get("Header")
    if isinstance(header, dict):
        flags = header.get("Option") or []
        for option in flags if isinstance(flags, list) else [flags]:
            if (
                isinstance(option, dict)
                and str(option.get("Name", "")).lower()
                in (
                    "truncated",
                    "istruncated",
                    "reporttruncated",
                    "hasmorerows",
                    "rowlimitexceeded",
                )
                and str(option.get("Value", "")).lower() in ("true", "1", "yes")
            ):
                return True
    return False


def split(start, end):
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    mid = first + timedelta(days=(last - first).days // 2)
    return (start, mid.isoformat()), ((mid + timedelta(days=1)).isoformat(), end)


def digest(body):
    # Compare parsed values without retaining a second copy of the entire ledger.
    return hashlib.sha256(
        json.dumps(body, sort_keys=True, allow_nan=False).encode()
    ).digest()


def verify_windows(name, meta, reports, raw, expected):
    """Accept finer partitions while preserving each original period boundary."""
    info = meta["datasets"][name]
    windows = info.get("windows", [])
    require(len(windows) == len(reports) == info["count"], f"Incomplete {name} windows")
    responses = {r["path"]: r["params"] for r in info["responses"] if r.get("status", 200) == 200}
    intervals = []
    boundaries = iter(expected)
    current = next(boundaries, None)
    for window, report in zip(windows, reports):
        start, end = window["start"], window["end"]
        path = window["path"]
        params = responses.pop(path, {})
        require(
            current
            and start == current[0]
            and start <= end <= current[1]
            and params.get("start_date") == start
            and params.get("end_date") == end,
            f"Missing, overlapping or unexpected {name} dates",
        )
        require(
            path in raw
            and path.endswith("-" + name + ".json")
            and raw[path] == digest(report)
            and not limited(report),
            f"{name} differs from original response or is incomplete",
        )
        intervals.append((start, end))
        current = (
            next(boundaries, None)
            if end == current[1]
            else ((date.fromisoformat(end) + timedelta(days=1)).isoformat(), current[1])
        )
    require(current is None, f"Incomplete {name} dates")
    return intervals


def missing_message(source, unavailable):
    from source_categories import label

    issues = []
    for name in unavailable[:3]:
        issue = label(name)
        errors = source["datasets"].get(name, {}).get("errors") or []
        if errors:
            error = errors[0]
            if error.get("start") and error.get("end"):
                issue += " (" + str(error["start"])
                if error["end"] != error["start"]:
                    issue += " to " + str(error["end"])
                issue += ")"
            elif error.get("position"):
                issue += " from record " + str(error["position"])
        issues.append(issue)
    if len(unavailable) > 3:
        issues.append(f"{len(unavailable) - 3} more")
    return (
        "Archive only. Missing ledger inputs include "
        + ", ".join(issues)
        + ". Check Backup coverage and run a new backup."
    )
