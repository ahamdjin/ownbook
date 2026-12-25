"""Discover custom fields without requiring a working book or a known schema."""

import json
import re
from collections import Counter

SALES = {"SalesReceipt", "Invoice", "Estimate", "CreditMemo", "RefundReceipt"}
PURCHASES = {"PurchaseOrder", "Purchase", "Bill", "CreditCardPayment", "VendorCredit"}
ENHANCED = SALES | PURCHASES | {"Customer", "Vendor"}
INCLUDE = "enhancedAllCustomFields"
PREFERENCE = re.compile(
    r"(SalesFormsPrefs\.Sales|PurchasePrefs\.Purchase)CustomName(\d+)"
)


def namespace(kind):
    return "sales" if kind in SALES else "purchases" if kind in PURCHASES else kind


def nodes(value, path=""):
    """Return paths as JSON pointers so repeated line values stay distinguishable."""
    if isinstance(value, list):
        for i, child in enumerate(value):
            yield from nodes(child, path + "/" + str(i))
    elif isinstance(value, dict):
        for key, child in value.items():
            pointer = path + "/" + key.replace("~", "~0").replace("/", "~1")
            if key in {"CustomField", "CustomFields", "POCustomField"}:
                for i, item in enumerate(child if isinstance(child, list) else [child]):
                    location = pointer + (
                        "/" + str(i) if isinstance(child, list) else ""
                    )
                    if isinstance(item, dict) and "CustomField" in item:
                        yield from nodes(item, location)
                    else:
                        yield location, item
            elif isinstance(child, (dict, list)):
                yield from nodes(child, pointer)


def preference_labels(records):
    """Use a saved form label only when the definition has one unambiguous name."""
    labels = {}
    for record in records:
        for _, field in nodes(record):
            if not isinstance(field, dict):
                continue
            match = PREFERENCE.fullmatch(str(field.get("Name") or "").strip())
            value = field.get("StringValue")
            if match and isinstance(value, str) and value.strip():
                scope = "sales" if match[1].startswith("Sales") else "purchases"
                labels.setdefault((scope, match[2]), set()).add(value.strip())
    return {key: next(iter(names)) for key, names in labels.items() if len(names) == 1}


def index(files, coverage, datasets):
    groups = {}
    fields = []
    requests = Counter()
    fallback = []
    unknown = 0
    # Main files come first. Only add a field from the change feed if the
    # same record, location and source payload were not already indexed.
    originals = set()
    for dataset in sorted(coverage, key=lambda d: d["kind"] == "changes"):
        kind = dataset["name"]
        if "sourceName" in dataset:
            # A collection called "Invoice" in an unrelated query must not
            # change the meaning of invoice fields, even with identical IDs.
            kind = "Additional · " + dataset["sourceName"]
        recent = dataset["kind"] == "changes"
        recovered = dataset["kind"] == "linked"
        variant = dataset["kind"] == "variant"
        if dataset["kind"] != "entity" and not recent and not recovered and not variant:
            continue
        if kind in ENHANCED:
            mode = datasets.get(kind, {}).get("fieldRead", "unknown")
            requests[mode] += 1
            if mode == "standard":
                fallback.append(dataset["label"])
        for path in dataset["files"]:
            for pos, line in enumerate(files[path].splitlines(), 1):
                obj = json.loads(line, parse_float=str)
                if not isinstance(obj, dict):
                    continue
                if recent or recovered or variant:
                    kind = obj["Type"]
                    obj = obj["data"]
                for pointer, item in nodes(obj):
                    if isinstance(obj.get("Id"), str):
                        marker = (
                            kind,
                            obj["Id"],
                            pointer,
                            json.dumps(item, sort_keys=True),
                        )
                        if recent and marker in originals:
                            continue
                        if not recent and not variant:
                            originals.add(marker)
                    row = item if isinstance(item, dict) else {}
                    name = str(row.get("Name") or "").strip()
                    definition = (
                        str(row["DefinitionId"]).strip()
                        if row.get("DefinitionId") is not None
                        else ""
                    )
                    scope = namespace(kind)
                    if kind == "Preferences":
                        match = PREFERENCE.fullmatch(name)
                        if not match:
                            # Boolean activation flags are not transaction values.
                            continue
                        scope = "sales" if match[1].startswith("Sales") else "purchases"
                        name = str(row.get("StringValue") or "").strip()
                        definition = match[2]
                    elif not pointer.startswith(
                        ("/CustomField/", "/CustomFields/")
                    ) and pointer not in ("/CustomField", "/CustomFields"):
                        scope = (
                            kind
                            + " · "
                            + re.sub(r"/\d+(?=/|$)", "", pointer)
                            .rsplit("/", 1)[0]
                            .strip("/")
                        )
                    if definition:
                        key = (scope, "id", definition)
                    elif name:
                        key = (scope, "name", name)
                    else:
                        unknown += 1
                        key = (scope, "unidentified", unknown)
                    group = groups.setdefault(
                        key,
                        dict(
                            scope=scope,
                            definitionId=definition,
                            names=[],
                            types=[],
                            values=0,
                            empty=0,
                            settings=[],
                            occurrences=0,
                        ),
                    )
                    if name and name not in group["names"]:
                        group["names"].append(name)
                    if kind == "Preferences":
                        group["settings"].append(
                            dict(file=path, record=pos, pointer=pointer)
                        )
                        continue
                    values = {k: v for k, v in row.items() if k.endswith("Value")}
                    typ = str(row.get("Type") or next(iter(values), "Unknown"))
                    if typ not in group["types"]:
                        group["types"].append(typ)
                    filled = any(v is not None and v != "" for v in values.values())
                    group["values" if filled else "empty"] += 1
                    group["occurrences"] += 1
                    fields.append(
                        (
                            group,
                            dict(
                                file=path,
                                record=pos,
                                entity=kind,
                                category=f"Recent change · {kind}"
                                if recent
                                else f"Recovered · {kind}"
                                if recovered
                                else f"Conflicting version · {kind}"
                                if variant
                                else dataset["label"],
                                sourceId=obj.get("Id"),
                                reference=str(
                                    obj.get("DocNumber")
                                    or obj.get("DisplayName")
                                    or obj.get("Name")
                                    or obj.get("Id")
                                    or pos
                                ),
                                pointer="/data" + pointer
                                if recent or recovered or variant
                                else pointer,
                                raw=item,
                                values=values,
                            ),
                        )
                    )
    for g in groups.values():
        g["label"] = next(
            iter(g["names"]),
            "Field " + g["definitionId"] if g["definitionId"] else "Unidentified field",
        )
    ordered = sorted(
        groups.values(),
        key=lambda g: (g["label"].casefold(), g["scope"], g["definitionId"]),
    )
    for i, g in enumerate(ordered, 1):
        g["index"] = i
    entries = [dict(field=g["index"], **item) for g, item in fields]
    return dict(
        definitions=ordered,
        occurrences=len(entries),
        values=sum(g["values"] for g in ordered),
        unidentified=unknown,
        requests=dict(requests),
        fallback=fallback,
        notice="Only fields returned with these records or named in saved preferences are listed. QuickBooks may withhold definitions, choices or values. Compare important fields with the original company.",
    ), entries


def line_values(lines):
    """Read-only values by original source position, including nested group lines."""
    result = []
    if not isinstance(lines, list):
        return result
    for position, line in enumerate(lines, 1):
        for pointer, raw in nodes(line, f"/Line/{position - 1}"):
            field = raw if isinstance(raw, dict) else {}
            definition = field.get("DefinitionId")
            label = str(field.get("Name") or "").strip()
            if not label:
                label = (
                    f"Field {definition}" if definition is not None else "Unnamed field"
                )
            values = {k: v for k, v in field.items() if k.endswith("Value")}
            if len(values) == 1:
                value = next(iter(values.values()))
            elif not values and not isinstance(raw, dict):
                value = raw
            elif not values:
                value = "See original in backup"
            else:
                value = values
            if value is None:
                value = "Null"
            elif value == "":
                value = "Empty text"
            elif not isinstance(value, str):
                value = json.dumps(value, ensure_ascii=False, allow_nan=False)
            source = ".".join(
                str(int(n) + 1) for n in re.findall(r"/Line/(\d+)(?=/)", pointer)
            )
            result.append(
                dict(
                    label=f"Line {source} · {label}",
                    value=value,
                    pointer=pointer,
                    definitionId=definition,
                    print=False,
                )
            )
    return result
