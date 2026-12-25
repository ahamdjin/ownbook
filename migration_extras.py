"""Optional conversion features. No imports from the provider on app startup."""

import os
from pathlib import Path

from migration import require

_PACKAGE = Path(__file__).resolve().parent / "qbo_conversion"
REVIEW = "Optional QuickBooks conversion is off. Review the original in the backup."


def enabled():
    return (
        os.getenv("OWNBOOK_QBO_EXTRAS", os.getenv("LEDGERARCHIVE_QBO_EXTRAS", "1")) != "0"
        and (_PACKAGE / "__init__.py").is_file()
    )


def preview(files, meta, reports):
    if not enabled():
        return {"conversionExtras": "disabled"}
    from qbo_conversion import stock, workforce

    return {
        "stockAtClose": stock.preview(files, meta, reports),
        "workforce": workforce.project(files, meta)["summary"],
    }


def enrich(result, files, meta, reports, verified):
    if not enabled():
        return
    from qbo_conversion import stock, terms, workforce

    if verified:
        result["_stock"] = stock.preview(files, meta, reports)
    result["_workforce"] = workforce.project(files, meta)
    terms.index(files, result)


def order_tools():
    if not enabled():
        return None, None
    from qbo_conversion import orders, terms

    return orders, terms.due_days


def desktop_lists(source, folder):
    require(
        enabled(),
        "Desktop IIF lists require the optional QuickBooks conversion package.",
    )
    from qbo_conversion.provenance import REVISION, verify_vendor

    verify_vendor()
    from qbo_conversion import desktop

    return desktop.PROVIDER, REVISION, desktop.stage(source, folder)
