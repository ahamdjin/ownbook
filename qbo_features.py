"""Read company feature metadata separately from user preferences and ledger activity."""

import json
from xml.etree import ElementTree

from migration import require


def _name(node):
    return node.tag.rsplit("}", 1)[-1]


def _fields(node, depth=0):
    require(depth < 32, "Unexpected company feature nesting")
    fields = {"@" + key: value for key, value in node.attrib.items()}
    for child in node:
        key = _name(child)
        value = _fields(child, depth + 1)
        if key in ("Entitlement", "threshold") or key in fields:
            if key in fields and not isinstance(fields[key], list):
                fields[key] = [fields[key]]
            fields.setdefault(key, []).append(value)
        else:
            fields[key] = value
    text = (node.text or "").strip()
    if not fields:
        return text
    if text:
        fields["#text"] = text
    return fields


def parse_features(body, is_json):
    require(len(body) <= 4 * 1024 * 1024, "Company feature response too large")
    if is_json:
        obj = json.loads(body)
        result = obj.get("EntitlementsResponse") or obj.get("Entitlements")
    else:
        # Parse only UTF-8 without DTDs or entities. Keep the original bytes separately.
        text = body.decode("utf-8-sig")
        require(
            "<!DOCTYPE" not in text and "\0" not in text,
            "Unexpected XML in company features",
        )
        try:
            root = ElementTree.fromstring(text)
        except ElementTree.ParseError:
            raise ValueError("Malformed company features response") from None
        require(
            _name(root) == "EntitlementsResponse",
            "Unexpected company features response",
        )
        result = _fields(root)
    require(
        isinstance(result, dict)
        and {"PlanName", "Entitlement", "QboCompany", "Thresholds"}.intersection(
            result
        ),
        "No company features returned",
    )
    require(
        str(result.get("QboCompany", "true")).lower() != "false",
        "Company features unavailable to this user",
    )
    return result
