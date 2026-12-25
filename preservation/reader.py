"""Bounded local decoding. Preserve upload bytes separately from parsed values."""

import csv
from codecs import BOM_UTF8
from itertools import islice
import io
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import PurePosixPath

from defusedxml import ElementTree

from migration import cents, require
from preservation.limits import BATCH_FILES
from qbo_reports import token

MAX_EXPANDED = 128 * 1024**2
MAX_CELLS = 3_000_000
MAX_ZIP_DEPTH = 4


def amount(val):
    s = str(val).strip()
    if not s or s in ("—", "-"):
        return 0
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    s = re.sub(r"^(-?)\$\s*", r"\1", s)
    # QBO can omit the leading zero, just as in qbo_reports.report_cents.
    s = re.sub(r"^(-?)\.(?=\d)", r"\g<1>0.", s)
    require(len(s) <= 32, "Amount outside the supported range.")
    require(
        re.fullmatch(r"-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", s),
        f"Invalid amount {s[:40]}",
    )
    s = Decimal(s.replace(",", ""))
    require(
        abs(s) < 10**13 and s == s.quantize(Decimal("0.01")),
        "Fractional cent in amount.",
    )
    return cents(format(s, ".2f"))


def day(val):
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%b %d, %Y",
                "%B %d, %Y", "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%d-%B-%Y"):
        try:
            return datetime.strptime(val, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError("Use ISO dates or check your date order. Check " + val[:32])


def text(v):
    if v is None:
        return ""
    if isinstance(v, datetime):
        v = v.date()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


class _SourceText(str):
    """Match keys on trimmed text but retain exact spelling for custom values."""
    def __new__(cls, raw):
        obj = super().__new__(cls, raw.strip())
        obj.raw = raw
        return obj


def original(value):
    return getattr(value, "raw", value)


def csv_lines(value, breaks=r"\r\n?|\n"):
    """Yield physical lines as opened with newline='', including embedded newlines."""
    start = 0
    for end in re.finditer(breaks, value):
        yield value[start:end.end()]
        start = end.end()
    if start < len(value):
        yield value[start:]


def csv_rows(name, data, strict, csv_checks):
    try:
        try:
            value = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            if csv_checks and data.startswith(BOM_UTF8):
                raise
            value = data.decode("cp1252")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Cannot read {name}. Export the CSV again as UTF-8.") from exc
    require("\0" not in value, "Unsupported CSV encoding.")
    try:
        if strict:
            from preservation.evidence import delimiter
            sep = delimiter(value, csv_checks=csv_checks)
        else:
            # Match the old splitlines() vote, without splitting the entire export.
            breaks = r"\r\n?|[\n\v\f\x1c-\x1e\x85\u2028\u2029]"
            lines = list(islice(csv_lines(value, breaks), 25))
            sep = max([",", ";", "\t"], key=lambda c: max((line.count(c) for line in lines), default=0))
        yield from csv.reader(csv_lines(value), delimiter=sep, strict=True)
    except csv.Error as exc:
        raise ValueError(f"Cannot read {name}. Check CSV quotes and field lengths.") from exc


def report_title(title, meta):
    """A folder or enclosing ZIP can contain reports of several different kinds."""
    from .reference_fields import version
    if version(meta) < 7:
        return title
    file, separator, sheet = title.partition(" / ")
    return PurePosixPath(file).name + separator + sheet


def tables(blobs, *, preserve_text=False, strict=False, csv_checks=False, meta=None, origin=None):
    from .reference_fields import version

    nested = version(meta) >= 7
    if nested:
        csv_checks = meta.get("csvChecks", csv_checks)
    from qbo_files.excel import REPORTS, recover
    from openpyxl import load_workbook
    from openpyxl.utils import coordinate_to_tuple
    from python_calamine import CalamineWorkbook

    remaining = MAX_EXPANDED
    cells = MAX_CELLS
    members = 0

    def checked(data):
        nonlocal remaining
        z = zipfile.ZipFile(io.BytesIO(data))
        require(
            len(z.infolist()) <= 1500 and len(z.namelist()) == len(set(z.namelist())),
            "Duplicate files or too many ZIP entries.",
        )
        for f in z.infolist():
            remaining -= f.file_size
            require(
                remaining >= 0
                and not f.flag_bits & 1
                and not f.filename.startswith("/")
                and ".." not in PurePosixPath(f.filename).parts
                and "\\" not in f.filename,
                "Oversized, encrypted or invalid ZIP.",
            )
        return z

    def rows(data):
        nonlocal cells
        result = []
        for r in data:
            cells -= max(1, len(r))  # Empty rows also consume memory and retain their position.
            require(
                cells >= 0 and len(r) <= 512,
                "Too much spreadsheet data. Split the export.",
            )
            result.append([
                v if preserve_text and isinstance(v, str) else
                _SourceText(v) if strict == 2 and isinstance(v, str) and v != v.strip() else text(v)
                for v in r
            ])
        return result

    def one(name, data, parents=()):
        nonlocal members
        members += 1
        require(members <= BATCH_FILES + 200, "Too many uploaded files.")
        ext = PurePosixPath(name).suffix.lower()
        if ext == ".zip" and (not parents or nested):
            # One expansion, member and cell budget across the entire upload.
            require(len(parents) < MAX_ZIP_DEPTH, "Too many nested ZIPs. Unpack the reports first.")
            with checked(data) as z:
                found = False
                for f in sorted(z.namelist()):
                    if not f.endswith("/") and not f.startswith("__MACOSX/"):
                        found = True
                        yield from one(f, z.read(f), parents + (name,))
                require(found or not nested, f"{name} is an empty ZIP. Choose an export with files.")
            return
        if origin is not None:
            origin.pop("archivePath", None)
        if len(parents) > 1:
            # Keep actual member boundaries for linked attachments. Display
            # paths alone cannot distinguish a directory from a ZIP member.
            chain = [*parents[1:], name]
            if origin is not None:
                origin["archivePath"] = chain
            name = "/".join(chain)
        if ext == ".csv":
            yield name, rows(csv_rows(name, data, strict, csv_checks))
        elif ext in (".xlsx", ".xls"):
            formulas = False
            if ext == ".xlsx":
                with checked(data) as z:
                    for path in z.namelist():
                        if re.fullmatch(r"xl/worksheets/[^/]+\.xml", path):
                            hi = wide = 0
                            with z.open(path) as stream:
                                for _, el in ElementTree.iterparse(stream):
                                    tag = el.tag.split("}")[-1]
                                    if tag == "c":
                                        r, c = coordinate_to_tuple(el.get("r", "A1"))
                                        hi, wide = max(hi, r), max(wide, c)
                                        require(
                                            hi * wide <= cells and wide <= 512,
                                            "Sheet too large.",
                                        )
                                        if el.find("{*}f") is not None:
                                            formulas = True
                                            require(
                                                el.findtext("{*}v"),
                                                "Formula has no saved value. Export values to CSV.",
                                            )
                                        require(
                                            el.get("t") != "e",
                                            "Spreadsheet contains a cell error.",
                                        )
                                        el.clear()
                                    elif tag == "row":
                                        el.clear()
                # OpenPyXL reads visibility and sheet names without loading full worksheets.
                wb = load_workbook(
                    io.BytesIO(data), read_only=True, keep_links=False, data_only=True
                )
                try:
                    require(
                        all(w.sheet_state == "visible" for w in wb.worksheets),
                        "Review hidden sheets before importing.",
                    )
                    sheets = [w.title for w in wb.worksheets]
                finally:
                    wb.close()
            with CalamineWorkbook.from_filelike(io.BytesIO(data)) as book:
                if ext == ".xlsx":
                    require(
                        sheets == book.sheet_names, "Workbook sheet names disagree."
                    )
                for title in book.sheet_names:
                    sheet = book.get_sheet_by_name(title)
                    require(
                        sheet.width * sheet.height <= cells and sheet.width <= 512,
                        "Sheet too large.",
                    )
                    if formulas and token(title) in REPORTS:
                        require(
                            sheet.end is not None
                            and (sheet.end[0] + 1) * (sheet.end[1] + 1) <= cells
                            and sheet.end[1] < 512,
                            "Sheet too large.",
                        )
                        report = rows(sheet.to_python(skip_empty_area=False))
                        source = load_workbook(io.BytesIO(data), read_only=True, keep_links=False)
                        try:
                            recover(source[title], report)
                        finally:
                            source.close()
                    else:
                        report = rows(sheet.to_python())
                    if strict and ext == ".xlsx" and report:
                        from preservation.evidence import padded_values
                        offset = (0, 0) if formulas and token(title) in REPORTS else sheet.start
                        padded_values(data, title, report, offset)
                    yield name + " / " + title, report
        else:
            yield name, []

    for name, data in blobs:
        try:
            yield from one(name, data)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(
                f"Cannot read {name}. Use an unencrypted export."
            ) from exc
