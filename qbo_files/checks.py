"""Exact cents validation common to both QBO ingestion paths."""

import re

from migration import FIELDS, require


STAMP = re.compile(
    r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), [A-Za-z]+ "
    r"\d{1,2}, \d{4} \d{1,2}:\d{2}(?::\d{2})? [AP]M GMT(?:Z|[+-]\d{1,2}(?::\d{2})?)"
    r"(?: - (?:Accrual|Cash) Basis)?"
)


def movements(lines):
    import pandera.polars as pa
    import polars as pl

    require(lines, "No journal postings were found.")
    frame = pl.DataFrame(lines, schema=FIELDS, orient="row", infer_schema_length=None)
    schema = pa.DataFrameSchema(
        {
            "id": pa.Column(str, pa.Check.str_length(min_value=1)),
            "account": pa.Column(str, pa.Check.str_length(min_value=1)),
            "debit": pa.Column(int, pa.Check.in_range(0, 999999999999999)),
            "credit": pa.Column(int, pa.Check.in_range(0, 999999999999999)),
        }
    )
    try:
        schema.validate(frame)
    except pa.errors.SchemaError as e:
        raise ValueError("Invalid posting column or amount.") from e
    require(
        not frame.filter((pl.col("debit") == 0) == (pl.col("credit") == 0)).height,
        "Use a positive debit or credit on each line.",
    )
    frame = frame.with_columns(
        (pl.col("debit").cast(pl.Int128) - pl.col("credit")).alias("net")
    )
    bad = frame.group_by("id").agg(pl.col("net").sum()).filter(pl.col("net") != 0)
    require(
        bad.is_empty(),
        "Unbalanced QuickBooks transaction " + str(bad["id"].head(1).to_list()),
    )
    return dict(frame.group_by("account").agg(pl.col("net").sum()).iter_rows())


def report_header(rows, meta, title):
    """Reject conflicting company headers and closing dates on recognizable US exports."""
    from datetime import datetime
    from qbo_reports import token

    if len(rows) < 3 or not all(len([s for s in r if s]) == 1 for r in rows[:2]):
        return
    heading = token("".join(rows[1]))
    if heading not in {
        "trialbalance", "journal", "generalledger", "accountlist", "balancesheet",
        "profitandloss", "openinvoicesreport", "unpaidbillsreport",
        "vendorcontactlist", "customercontactlist", "employeecontactlist",
    }:
        return
    name = " ".join("".join(rows[0]).split()).casefold()
    require(name == " ".join(meta["company"].split()).casefold(),
            title + " belongs to a different company. Check the company name and exported files.")
    label = "".join(rows[2]).strip()
    if label.startswith("As of "):
        numeric = "%d/%m/%Y" if meta.get("dateOrder") == "DMY" else "%m/%d/%Y"
        for fmt in ("%b %d, %Y", "%B %d, %Y", numeric, "%Y-%m-%d"):
            try:
                closing = datetime.strptime(label[6:], fmt).date().isoformat()
            except ValueError:
                continue
            require(closing == meta["through"], title + " closes on " + closing +
                    ". Export all balance reports for " + meta["through"] + ".")
            break
        else:
            raise ValueError(title + " has an unreadable closing date. Check the date format.")


def report_totals(rows, dr, cr, title):
    """If the vendor supplied a two-column grand total, compare both sides."""
    from .normalize import total
    from preservation.financial_columns import check_total

    for row in rows:
        if (row["_label"].casefold() in {"total", "grand total"} and total(row)
                and ("debit" in row or "credit" in row)):
            check_total(row, dr, cr, title)
