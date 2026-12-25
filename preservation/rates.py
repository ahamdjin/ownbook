"""Read the rate history for currencies of the company, by effective date.

Intuit's ExchangeRate list also includes unrelated global currencies. Its
totalCount can be the page length and COUNT(*) can return a default page size.
Split full windows by date and preserve every original response.
"""
import json
import re
from datetime import date, timedelta

import requests

from migration import require
from qbo_migration import filename
from qbo_reads import digest


NAME = "ExchangeRate"


def currencies(cap):
    codes = set()

    def add(value):
        if isinstance(value, str) and re.fullmatch("[A-Z]{3}", value):
            codes.add(value)

    def inspect(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key in ("CurrencyRef", "HomeCurrency") and isinstance(child, dict):
                    add(child.get("value"))
                elif key in ("CurrencyCode", "SourceCurrencyCode", "TargetCurrencyCode"):
                    add(child)
                elif key != "CustomField":
                    inspect(child)
        elif isinstance(value, list):
            for item in value:
                inspect(item)

    for name, info in cap.meta["datasets"].items():
        if name == NAME or info.get("kind") != "entity":
            continue
        with (cap.folder / filename(name)).open() as src:
            for line in src:
                row = json.loads(line)
                if name == "CompanyCurrency":
                    add(row.get("Code"))
                inspect(row)
    return sorted(codes)


def capture(cap, info, codes, limit):
    from qbo_backup import reason
    from preservation import additional

    info.update(countMethod="dateWindows", currencies=codes, finishedCurrencies=[], rateWindows=[])
    info.setdefault("warnings", []).append(dict(
        reason="Rate history covers currencies found in company records only. "
               "See the original rate queries for date coverage."
    ))

    def read(code, first, last):
        query = f"SELECT * FROM ExchangeRate WHERE SourceCurrencyCode='{code}'"
        if first:
            query += f" AND AsOfDate >= '{first}'"
        if last:
            query += f" AND AsOfDate <= '{last}'"
        query += f" STARTPOSITION 1 MAXRESULTS {limit}"
        page = cap.query_page(NAME, info, query, 1)
        require(isinstance(page, dict) and "Fault" not in page, "Invalid rate response")
        response = info["responses"][-1]
        additional.collect(cap, NAME, page, response)
        rows = page.get(NAME, [])
        require(isinstance(rows, list) and len(rows) <= limit
                and page.get("startPosition", 1) == 1
                and page.get("maxResults", len(rows)) == len(rows)
                and (rows or not set(page) - {NAME, "startPosition", "maxResults", "totalCount"}),
                "Unexpected exchange rate page")
        days = []
        for row in rows:
            require(isinstance(row, dict) and row.get("SourceCurrencyCode") == code
                    and re.fullmatch("[A-Z]{3}", str(row.get("TargetCurrencyCode", "")))
                    and row.get("Rate") is not None,
                    "Exchange rate currency or value missing or inconsistent")
            day = date.fromisoformat(row["AsOfDate"])
            require((not first or day >= first) and (not last or day <= last),
                    "QuickBooks returned rates outside the requested dates")
            days.append(day)
        total = page.get("totalCount", len(rows))
        require(type(total) is int and total >= len(rows), "Invalid exchange rate count")
        if len(rows) == limit or total > len(rows):
            # The service can round an arbitrary offset down to a page boundary.
            # Use inclusive, disjoint date windows covering both open ends.
            require(days and min(days) < max(days), "Cannot separate exchange rates by date")
            pivot = min(days) + (max(days) - min(days)) // 2
            observed = {digest(row) for row in rows}
            for bounds in ((first, pivot), (pivot + timedelta(days=1), last)):
                for row in read(code, *bounds):
                    observed.discard(digest(row))
                    yield row
            require(not observed, "Some rates changed or disappeared between date queries")
            return
        info["rateWindows"].append(dict(currency=code, path=response["path"],
            start=first.isoformat() if first else None, end=last.isoformat() if last else None,
            count=len(rows)))
        yield from rows

    for code in codes:
        try:
            seen = set()
            for row in read(code, None, None):
                key = (row["TargetCurrencyCode"], row["AsOfDate"])
                if key in seen:
                    info.setdefault("errors", []).append(dict(
                        reason=f"Duplicate exchange rate for {code} to {key[0]} on {key[1]}"
                    ))
                seen.add(key)
                yield row
            info["finishedCurrencies"].append(code)
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            info.setdefault("errors", []).append(dict(reason=f"{code} · {reason(exc)}"))
