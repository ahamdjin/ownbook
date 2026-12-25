"""QuickBooks Projects are a separate read-only GraphQL collection."""

import json
import re

import requests

from migration import require
from qbo_migration import filename

NAME = "Project"
LIST = "projectManagementProjects"
ONE = "projectManagementProject"
URL = {
    "sandbox": "https://qb-sandbox.api.intuit.com/graphql",
    "production": "https://qb.api.intuit.com/graphql",
}
ACCESS = "Check the company plan and reauthorize with the project-management.project scope. Saved project references are still available."

CORE = "id name status customer { id }"
DETAIL = (
    CORE
    + """
version description deleted completedDate completionRate dueDate startDate
estimatedCostToComplete level numOfChildren parentProjectId pinned priority
projectFullName projectNumber type projectSettings { projectCostMethod }
account { id } assignee { id } client { id } completedBy { id }
externalReferences { externalKey externalReferenceId externalBlob }
emailAddress { domain email name variation { purpose usage } verification { method status time type } }
addresses { city country postalCode state streetAddressLine1 streetAddressLine2 streetAddressLine3
 geoLocation { latitude longitude } variation { purpose usage } verification { method status time type } }
"""
)


def query(variables, basic):
    fields = CORE if basic else DETAIL
    if "id" in variables:
        return (
            "query OneProject($id:ID!){projectManagementProject(id:$id){"
            + fields
            + "}}"
        )
    return (
        "query Projects($first:PositiveInt!,$after:String){"
        "projectManagementProjects(first:$first,after:$after){"
        "edges{node{" + fields + "}} pageInfo{hasNextPage endCursor}}}"
    )


def reader(auth, environment):
    url = URL[environment]

    def read(variables, basic):
        return requests.post(
            url,
            auth=auth,
            json={"query": query(variables, basic), "variables": variables},
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            allow_redirects=False,
            timeout=60,
        )

    return read


def warn(info, reason):
    errors = info.setdefault("errors", [])
    if {"reason": reason} not in errors:
        errors.append({"reason": reason})


def uid(value):
    if isinstance(value, str):
        return value.strip()
    return str(value) if type(value) is int else ""


def rows(body, variables, path, seen, info):
    data = body.get("data") or {}
    expected = variables.get("id")
    if expected is not None:
        nodes = [data.get(ONE)]
    else:
        edges = (data.get(LIST) or {}).get("edges")
        require(isinstance(edges, list), "Missing project list")
        nodes = [edge.get("node") if isinstance(edge, dict) else None for edge in edges]
    for node in nodes:
        key = uid(node.get("id")) if isinstance(node, dict) else ""
        if not key or expected is not None and key != expected:
            warn(
                info,
                "A project had a missing or unexpected ID. Check the original response.",
            )
            continue
        if key in seen:
            warn(
                info,
                "A project ID appeared more than once. All versions remain in the original responses.",
            )
            continue
        seen.add(key)
        if not node.get("name"):
            warn(info, "QuickBooks did not return a name for every project.")
        row = dict(Id=key, Name=node.get("name"), data=node, response=path)
        if node.get("deleted") is True:
            row["Active"] = False
        if node.get("projectFullName"):
            row["FullyQualifiedName"] = node["projectFullName"]
        parent = uid(node.get("parentProjectId"))
        if parent:
            row["ParentRef"] = {"value": parent}
        customer = node.get("customer")
        if isinstance(customer, dict) and uid(customer.get("id")):
            row["CustomerRef"] = {"value": uid(customer["id"])}
        yield row


def decode(payload):
    body = json.loads(payload, parse_float=str)
    require(isinstance(body, dict), "Invalid Projects response")
    return body


def capture(cap, info):
    company = cap.meta["datasets"].get("CompanyInfo", {})
    if (
        company.get("state") != "saved"
        or company.get("count") != 1
        or cap.get.auth_failed
        or cap.get.throttled
    ):
        warn(
            info,
            "Could not confirm an active QuickBooks company connection for Projects.",
        )
        return
    basic = False
    seen = set()
    cursors = set()

    def read(variables):
        nonlocal basic
        while True:
            # Never serialize a transport exception or an OAuth refresh response.
            try:
                resp = cap.project_reader(variables, basic)
            except requests.RequestException:
                raise ValueError(
                    "Could not reach QuickBooks Projects. Retry the backup."
                ) from None
            params = dict(
                query=query(variables, basic),
                variables=variables,
                selection="basic" if basic else "details",
            )
            path = cap.preserve(NAME, params, resp, endpoint="graphql")
            if resp.status_code in (401, 403):
                raise ValueError(ACCESS)
            if resp.status_code not in (200, 400):
                raise ValueError(
                    f"QuickBooks Projects returned HTTP {resp.status_code}. Try a new backup."
                )
            body = decode(resp.content)
            errors = body.get("errors") or []
            denied = False
            if errors:
                messages = json.dumps(errors).lower()
                denied = re.search(
                    r"forbidden|unauthori|not authori|permission|access denied|scope|authentication",
                    messages,
                )
                if (
                    not (body.get("data") or {}).get(ONE if "id" in variables else LIST)
                    and not basic
                    and not denied
                    and re.search(
                        r"validation|unknown field|cannot query field|undefinedfield",
                        messages,
                    )
                ):
                    basic = True
                    warn(
                        info,
                        "QuickBooks rejected the detailed project fields. Only basic project details were requested on retry.",
                    )
                    continue
                warn(
                    info,
                    ACCESS
                    if denied
                    else "QuickBooks returned errors for Projects. Check the original responses for missing details.",
                )
            if resp.status_code != 200 or not body.get("data"):
                if (
                    "id" in variables
                    and errors
                    and not denied
                    and re.search(r"not found|not_found|notfound", messages)
                ):
                    # One missing project does not rule out the other IDs.
                    return {}
                if not errors:
                    warn(
                        info,
                        "QuickBooks returned no project data or list confirmation.",
                    )
                return None
            if not (body.get("data") or {}).get(ONE if "id" in variables else LIST):
                warn(info, "QuickBooks did not return the requested project data.")
                return None if errors and denied else {}
            yield from rows(body, variables, path, seen, info)
            return body["data"]

    cursor = None
    while True:
        before = len(seen)
        data = yield from read({"first": 50, "after": cursor})
        if not data:
            return
        page = data[LIST].get("pageInfo") or {}
        if cursor is not None and not data[LIST]["edges"]:
            warn(
                info,
                "The preceding page promised more projects but this page was empty.",
            )
        require(
            type(page.get("hasNextPage")) is bool,
            "Missing project pagination confirmation.",
        )
        if not page["hasNextPage"]:
            break
        cursor = page.get("endCursor")
        require(
            isinstance(cursor, str)
            and cursor
            and cursor not in cursors
            and len(seen) > before,
            "QuickBooks did not advance to another page of projects.",
        )
        cursors.add(cursor)
    # Some referenced projects may be absent from the company's current list.
    for key in sorted(cap.project_ids - seen):
        if (yield from read({"id": key})) is None:
            warn(info, "Some referenced project details could not be read.")
            break


def replay(info, read):
    seen = set()
    for item in info.get("responses", []):
        if item.get("endpoint") != "graphql" or item.get("status") != 200:
            continue
        payload = read(item["path"])
        try:
            body = decode(payload)
            if body.get("data"):
                yield from rows(
                    body, item["params"]["variables"], item["path"], seen, {}
                )
        except (ValueError, KeyError, TypeError, AttributeError):
            continue


def verify(files, meta, raw):
    entry = meta.get("datasets", {}).get(NAME)
    if entry is None and not raw:
        return
    require(entry is not None, "Missing project inventory")
    paths = [r["path"] for r in entry["responses"]]
    require(
        set(paths) == set(raw) and len(paths) == len(raw),
        "Missing QuickBooks Projects response",
    )
    records = [
        json.loads(line, parse_float=str) for line in files[filename(NAME)].splitlines()
    ]
    require(
        len(records) == entry["count"]
        and records == list(replay(entry, raw.__getitem__)),
        "Project records differ from the original QuickBooks responses",
    )


def interrupted(cap):
    info = cap.meta["datasets"].get(NAME)
    if not info or NAME in cap.meta["counts"]:
        return
    info["kind"] = "entity"
    count = 0
    with (cap.folder / filename(NAME)).open("x") as out:
        for row in replay(info, lambda path: (cap.folder / path).read_bytes()):
            out.write(json.dumps(row) + "\n")
            count += 1
    info["count"] = cap.meta["counts"][NAME] = count
