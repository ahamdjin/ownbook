"""Shared manual import controls. Archive mode never parses or posts an upload."""
import base64
import json
import re
from hashlib import sha256
from pathlib import PurePosixPath

from migration import require
from preservation.limits import BATCH_BYTES, BATCH_FILES, LIMIT_MESSAGE
from preservation.supplements import EXTENSIONS


def encode(rows):
    return "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows).encode()


def decode(files):
    require(
        isinstance(files, list) and 0 < len(files) <= BATCH_FILES,
        LIMIT_MESSAGE,
    )
    total = 0
    for f in files:
        require(
            isinstance(f, dict) and isinstance(f.get("data"), str), "Invalid upload."
        )
        try:
            data = base64.b64decode(f["data"], validate=True)
        except ValueError:
            raise ValueError("Invalid upload encoding.") from None
        total += len(data)
        name = f.get("name")
        require(
            isinstance(name, str)
            and name
            and "/" not in name
            and "\\" not in name
            and len(name) <= 255
            and not re.search(r"[\x00-\x1f]", name),
            "Invalid file name.",
        )
        require(
            data and total <= BATCH_BYTES, "Choose nonempty files. " + LIMIT_MESSAGE
        )
        require(name not in (".", "..") and not re.search(r'[\/\x7f:"<>|?*\u202a-\u202e\u2066-\u2069]', name),
                "Use a simple file name without folders or special characters.")
        yield name, data


def new_originals(payload, inventory):
    """Stream only new bytes. Inventory maps retained hashes to (name, size)."""
    replaced = payload.get("replaceOriginal")
    names = {key: name for key, (name, _) in inventory.items()}
    size = sum(n for _, n in inventory.values())
    for name, data in decode(payload.get("files")):
        digest = sha256(data).hexdigest()
        require(digest != replaced, "Choose a corrected file. This is the original version.")
        if digest in names:
            require(names[digest] == name,
                    "Two uploads have identical content but different names. Check the reports and select one copy.")
            continue
        names[digest] = name
        size += len(data)
        require(len(names) <= BATCH_FILES and size <= BATCH_BYTES, LIMIT_MESSAGE)
        yield digest, name, data
    if replaced is not None:
        require(len(names) > len(inventory), "Choose a new replacement file.")


def storage_review(payload, originals):
    require(not payload.get("capture") and not payload.get("savedUpload"),
            "Start a separate backup to store originals only.")
    currency = str(payload.get("currency", "")).strip().upper()
    require(not currency or re.fullmatch("[A-Z]{3}", currency),
            "Use a three-letter currency code or leave it blank.")
    return dict(manual=True, storageOnly=True, currency=currency,
                originals=originals, checks=[],
                reports=[dict(file=f["name"], kind="Archive only", rows=0)
                         for f in originals],
                blocked="Originals saved without reading the reports. Start a new import with USD accrual exports to create a working book.")


def download_headers(name):
    from source_documents import headers_for
    # Keep unrecognized content inert even after a browser download.
    suffix = PurePosixPath(name).suffix.lower().lstrip(".")
    return headers_for(name if suffix in (*EXTENSIONS, "zip") else name[:172] + ".bin")


def custom_columns(headers, *, discover=False, known=()):
    """Version 1 only accepted explicit labels. Never infer types from cell contents."""
    from qbo_reports import token
    fields = {}
    seen = set()
    for index, heading in enumerate(headers):
        match = re.fullmatch(r"custom\s*field\s*[:\-]\s*(.+)", heading.strip(), re.I)
        if match or (discover and heading.strip() and token(heading) not in known):
            label = match[1].strip() if match else heading.strip()
            require(0 < len(label) <= 80 and label.casefold() not in seen,
                    "Give each custom field a unique name of up to 80 characters.")
            fields[index] = label
            seen.add(label.casefold())
    return fields


def collect(fields, values):
    from preservation.reader import original
    return {name: original(values[i]) for i, name in fields.items()
            if i < len(values) and original(values[i])}


def tracking_columns(headers, *, with_ids=False):
    """Xero CSV slots are positions. The category in each row names the field."""
    from qbo_reports import token
    pairs = {}
    pattern = r"tracking(name|option|categoryid|optionid)([0-9]*)" if with_ids else r"tracking(name|option)([0-9]*)"
    for i, header in enumerate(headers):
        match = re.fullmatch(pattern, token(header))
        if match:
            part, slot = match.groups()
            pair = pairs.setdefault(slot, {})
            require(part not in pair, "Repeated Xero tracking column " + header)
            pair[part] = i
    return pairs.values()


def tracking_values(pairs, values, extras, at):
    from preservation.reader import original
    def cell(index):
        return values[index] if index is not None and index < len(values) else ""
    tracking = []
    seen = {name.casefold() for name in extras}
    for pair in pairs:
        name = cell(pair.get("name")).strip()
        value = original(cell(pair.get("option")))
        category = cell(pair.get("categoryid"))
        option = cell(pair.get("optionid"))
        name = name or category
        value = value or option
        if not value:
            continue
        require(name and len(name) <= 80 and name.casefold() not in seen,
                at + " needs a unique tracking category for each option.")
        seen.add(name.casefold())
        extras[name] = value
        entry = dict(Name=name, Option=value)
        if category:
            entry["TrackingCategoryID"] = category
        if option:
            entry["TrackingOptionID"] = option
        tracking.append(entry)
    return tracking


def mapped(values, source=None):
    result = []
    for name, value in sorted(values.items()):
        row = dict(Name=name, Type="StringType", StringValue=value)
        if source and source.get("manualFields") in (2, 3, 4):
            provider, company = (("Xero", source["tenantId"]) if "tenantId" in source
                                 else ("QuickBooks", source["realm"]))
            row["OwnBookOrigin"] = dict(provider=provider, company=company)
        result.append(row)
    return result


def field_summary(groups):
    counts = {}
    for kind, rows in groups.items():
        if kind.startswith("_"):
            continue
        for row in rows:
            for name in row.get("_custom", {}):
                counts[kind, name] = counts.get((kind, name), 0) + 1
    return [dict(report=kind, name=name, values=count)
            for (kind, name), count in sorted(counts.items())]


def normalize_dates(rows, order, title):
    """Interpret localized text only under an explicit file-level convention."""
    from datetime import datetime
    require(order in ("MDY", "DMY"), "Select a date order for these reports.")
    if order == "MDY":
        return
    for row in rows:
        for key in ("date", "due", "fullypaidondate"):
            text = row.get(key, "")
            if not re.fullmatch(r"\d{1,2}([/.-])\d{1,2}\1\d{2}(?:\d{2})?", text):
                continue
            value = text.replace(".", "/").replace("-", "/")
            try:
                fmt = "%d/%m/%Y" if len(value.split("/")[-1]) == 4 else "%d/%m/%y"
                row[key] = datetime.strptime(value, fmt).date().isoformat()
            except ValueError:
                raise ValueError(f"{title} contains an invalid day-first date ({text}). Check the date order.") from None
