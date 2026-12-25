"""Generate an offline, script-free guide. Only capture/ is used for restore."""

import json
import re
from collections import defaultdict
from html import escape
from pathlib import Path

SIZE = 200
INDEX = "Start here.html"
STYLE = Path(__file__).with_name("offline.css").read_text()
GROUPS = ("Contacts", "Sales", "Purchases", "Accounting", "Reports", "Other")
SECTIONS = {
    "Contacts": {"Customer", "Vendor", "Employee", "CustomerType"},
    "Sales": {
        "Invoice",
        "Estimate",
        "SalesReceipt",
        "CreditMemo",
        "RefundReceipt",
        "Payment",
        "ReimburseCharge",
    },
    "Purchases": {
        "Purchase",
        "PurchaseOrder",
        "Bill",
        "BillPayment",
        "CreditCardPayment",
        "VendorCredit",
    },
    "Accounting": {
        "Account",
        "Item",
        "JournalEntry",
        "Deposit",
        "Transfer",
        "Class",
        "Department",
        "InventoryAdjustment",
        "Budget",
        "RecurringTransaction",
    },
}


def generated(name):
    # No archive member outside the authenticated capture is ever extracted
    # or parsed on restore. Accept only paths our static reader can generate.
    return name in (
        INDEX,
        "Browse/Custom fields/index.html",
        "Browse/Custom fields/values.jsonl",
        "Browse/Custom fields/definitions.json",
        "Browse/Documents/index.html",
        "Browse/Balances/index.html",
        "Browse/Reports/index.html",
        "Browse/Links/index.html",
        "Browse/Links/records.jsonl",
    ) or bool(
        re.fullmatch(
            r"Browse/(?:" + "|".join(GROUPS) + r")/[A-Za-z0-9_-]+-[1-9][0-9]*\.html",
            name,
        )
    )


def h(text):
    return escape(str(text), quote=True)


def link(url, text):
    return f'<a href="{h(url)}">{h(text)}</a>'


def html(title, body, root=False):
    home = "" if root else link("../../" + INDEX, "← All records")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{h(title)} · OwnBook</title><style>{STYLE}</style></head>
<body><main><header>OwnBook <span>Offline copy</span>{home}</header>
<h1>{h(title)}</h1>{body}</main></body></html>"""


def group(row):
    if row["kind"] == "report":
        return "Reports"
    return next((g for g, names in SECTIONS.items() if row["name"] in names), "Other")


def page(section, path, number):
    return f"Browse/{section}/{path.removesuffix('.jsonl')}-{number}.html"


def target(sections, entry):
    pos = entry.get("record")
    path = entry.get("file")
    if path in sections and pos:
        return (
            "../../"
            + page(sections[path], path, 1 + (pos - 1) // SIZE)
            + "#row-"
            + str(pos)
        )
    return ""


def references(bundle, entries, sections, docs):
    """Bidirectional navigation plus one machine-readable row per source link."""
    adjacent = defaultdict(dict)
    gaps = []

    def describe(obj):
        return " · ".join(
            v
            for v in (
                obj["type"] or "Unknown type",
                obj.get("title"),
                obj["id"] or "No ID",
            )
            if v
        )

    with bundle.open("Browse/Links/records.jsonl", "w", force_zip64=True) as out:
        for entry in entries:
            out.write((json.dumps(entry) + "\n").encode())
            source, dest = entry["source"], entry["target"]
            a = target(sections, source)
            b = target(sections, dest)
            source_label = describe(source)
            label = describe(dest)
            if b:
                if entry["state"] == "recovered":
                    label += " (recovered)"
                adjacent[source["file"], source["record"]][b] = link(b, label)
                adjacent[dest["file"], dest["record"]][a] = link(a, source_label)
            elif entry["state"] == "builtin":
                adjacent[source["file"], source["record"]][label] = h(label + " (US line tax code)")
            else:
                note = h(label + " (" + entry["state"] + ")")
                adjacent[source["file"], source["record"]][note] = note
                gaps.append(
                    "<li>"
                    + link(a, source_label)
                    + " → "
                    + note
                    + " · "
                    + h(entry["pointer"])
                    + "</li>"
                )
    for row in docs:
        for ref in row["links"]:
            if target(sections, ref):
                url = "../../Browse/Documents/index.html#file-" + str(row["index"])
                adjacent[ref["file"], ref["record"]][url] = link(url, row["name"])
    body = "<p>Open a record to follow its links in either direction. Each line in the index points to the original field.</p>"
    body += link("records.jsonl", "All record links (JSONL)")
    if gaps:
        body += "<h2>Unresolved references</h2><ul>" + "".join(gaps) + "</ul>"
    bundle.writestr("Browse/Links/index.html", html("Record links", body))
    return adjacent


def records(bundle, section, path, title, data, adjacent):
    lines = data.splitlines()
    pages = (len(lines) + SIZE - 1) // SIZE
    for i in range(pages):
        nav = [
            link("../../capture/" + path, "Original data"),
            f"Page {i + 1} of {pages}",
        ]
        if i:
            nav.append(link("../../" + page(section, path, i), "Previous"))
        if i + 1 < pages:
            nav.append(link("../../" + page(section, path, i + 2), "Next"))
        output = ["<nav>" + " · ".join(nav) + "</nav>"]
        for pos, line in enumerate(lines[i * SIZE : (i + 1) * SIZE], i * SIZE + 1):
            item = json.loads(line, parse_float=str)
            values = [
                item.get(k)
                for k in (
                    "DocNumber",
                    "PaymentRefNum",
                    "DisplayName",
                    "FullyQualifiedName",
                    "Name",
                    "FileName",
                    "TxnDate",
                    "Id",
                )
            ]
            if path == "linked_records.jsonl":
                values = [item.get("Type"), item.get("Id"), "Recovered by ID"]
            if path == "page_variants.jsonl":
                values = [item.get("Type"), item.get("Id"), "Conflicting version"]
            if path == "recent_changes.jsonl":
                values = [item.get("Type"), item.get("Id"), item.get("Status")]
            if isinstance(item.get("Header"), dict):
                values.extend(
                    item["Header"].get(k) for k in ("StartPeriod", "EndPeriod")
                )
            label = " · ".join(
                dict.fromkeys(str(v) for v in values if v is not None and v != "")
            )
            related = list(adjacent.get((path, pos), {}).values())
            if path == "page_variants.jsonl":
                for key, caption in (("first", "First response"), ("repeat", "Conflicting response")):
                    origin = item.get(key, {})
                    if not isinstance(origin, dict):
                        continue
                    raw = origin.get("path")
                    index = origin.get("row")
                    if (isinstance(raw, str) and re.fullmatch(r"raw/[0-9]{6,}-[A-Za-z]+\.json",raw)
                        and type(index) is int and index > 0):
                        related.append(link("../../capture/"+raw, f"{caption} · row {index}"))
            nav_links = (
                ("<nav>Related records · " + " · ".join(related) + "</nav>")
                if related
                else ""
            )
            # A fragment inside the disclosure makes the browser open the
            # requested record automatically, without running any scripts.
            # Keep all source text escaped, including arbitrary extension data.
            output.append(
                f'<details><summary>{pos}. {h(label or title)}</summary><div id="row-{pos}">{nav_links}<pre>{h(json.dumps(item, ensure_ascii=False, indent=2))}</pre></div></details>'
            )
        bundle.writestr(page(section, path, i + 1), html(title, "".join(output)))


def documents(bundle, rows, sections):
    lines = [
        "<p>Check the source before opening an attachment. Missing files are listed with the reason.</p>"
    ]
    for row in rows:
        name = row["name"]
        status = row["reason"] or row["state"]
        text = h(name)
        if row["state"] == "saved":
            ext = "bin" if row["entity"] == "Attachable" else "pdf"
            safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", str(name))
            text = f'<a download="{h(safe)}" href="../../capture/files/{h(row["sha256"])}.{ext}">{text}</a>'
        refs = []
        for ref in row["links"]:
            dest = target(sections, ref)
            title = ref["group"] + " · " + str(ref.get("title") or ref["id"])
            refs.append(link(dest, title) if dest else h(title))
        lines.append(
            f"""<article id="file-{row["index"]}">{text} · {h(status)}<br>{" · ".join(refs)}</article>"""
        )
    bundle.writestr(
        "Browse/Documents/index.html",
        html("Attachments and PDFs", "".join(lines)),
    )


def fields(bundle, summary, values, sections):
    root = "Browse/Custom fields/"
    bundle.writestr(root + "definitions.json", json.dumps(summary, indent=2))
    # The definition index is local to this backup. Keep source IDs too.
    groups = defaultdict(list)
    with bundle.open(root + "values.jsonl", "w", force_zip64=True) as output:
        for item in values:
            groups[item["field"]].append(item)
            output.write((json.dumps(item) + "\n").encode())
    lines = [
        "<p>"
        + h(summary["notice"])
        + "</p><nav>"
        + link("definitions.json", "Field directory")
        + " · "
        + link("values.jsonl", "All values")
        + "</nav>"
    ]
    for g in summary["definitions"]:
        label = " · ".join(
            [
                g["label"],
                g["scope"],
                "ID " + g["definitionId"] if g["definitionId"] else "No field ID",
            ]
        )
        lines.append(f"<h2>{h(label)}</h2>")
        for setting in g["settings"]:
            lines.append(link(target(sections, setting), "Saved settings"))
        for item in groups[g["index"]]:
            dest = target(sections, item)
            title = item["category"] + " · " + item["reference"]
            values = json.dumps(item["values"] or item["raw"], ensure_ascii=False)
            lines.append(
                f"<article>{link(dest, title)}<pre>{h(values)}</pre><small>{h(item['pointer'])}</small></article>"
            )
    bundle.writestr(root + "index.html", html("Custom fields", "".join(lines)))


def balance_page(proof):
    body = [
        f"<p>The reopened book matched both QuickBooks trial balances at import. "
        f"Checked {proof['transactions']} transactions in {h(proof['currency'])}. "
        "Credits are negative. A dash means the source report omitted this account. "
        "Year-end amounts show how QuickBooks presents retained earnings. "
        "No additional entries were posted.</p>"
    ]
    for account in proof["accounts"]:
        label = h(account["name"]) + " · ID " + h(account["id"])
        if not account["inBook"]:
            label += " · Archive only"
        body.append(f"<h2>{label}</h2>")
        for key in ("opening", "closing"):
            point = account[key]
            source = h(point["source"]) if point["source"] is not None else "—"
            posted = h(point["posted"]) if account["inBook"] else "—"
            body.append(
                f"<article><strong>{key.title()} · {h(proof[key + 'Date'])}</strong>"
                f"<br>QuickBooks {source} · Posted {posted}"
            )
            if point["presentation"] != "0.00":
                body.append(f" · Year-end {h(point['presentation'])} · Comparable {h(point['comparable'])}")
            body.append("</article>")
    return html("Opening and closing balances", "".join(body))


def report_index(bundle, coverage, sections):
    from preservation.reports import raw_kind

    body = [
        "<p>Each saved period links to its reading copy and the original QuickBooks response. "
        "Retries and incomplete responses are kept separately. A matching copy only confirms the data returned by QuickBooks.</p>"
    ]
    total = 0
    for row in coverage:
        if "reportEvidence" not in row:
            continue
        audit = row["reportEvidence"]
        body.append(f"<h2>{h(row['label'])} · {h(row['state'])}</h2>")
        if not audit["consistent"]:
            body.append('<p class="attention">Some periods do not match the original responses.</p>')
        for error in row["errors"]:
            period = " – ".join(str(error[k]) for k in ("start","end") if k in error)
            body.append(f'<p class="attention">{h(period)} {h(error.get("reason",""))}</p>')
        for item in audit["attempts"]:
            path=item["path"]
            if raw_kind(path)!=row["name"]:
                continue
            total+=1
            first,last=item["start"],item["end"]
            dates=h(first or "Date unavailable")
            if last and last!=first:
                dates+=" – "+h(last)
            status=" · HTTP "+h(item["status"]) if item["status"] else ""
            body.append(f"<article><strong>{dates}</strong> · {h(item['outcome'])}{status}<br>")
            if item["record"]:
                url=target(sections,dict(file=row["file"],record=item["record"]))
                if url:
                    body.append(link(url,"Open saved period "+str(item["record"]))+" · ")
            body.append(link("../../capture/"+path,"Original response "+path[4:].split("-")[0])+"</article>")
    if total:
        bundle.writestr("Browse/Reports/index.html",html("Original report responses","".join(body)))
    return total


def write(bundle, receipt, values, files, entries=()):
    groups = defaultdict(list)
    sections = {}
    pending = []
    for row in receipt["coverage"]:
        section = group(row)
        if row["state"] != "saved" or row["warnings"]:
            reasons = " ".join(
                str(e.get("reason", "")) for e in row["errors"] + row["warnings"]
            )
            pending.append(
                f"<li>{h(row['label'])} · {h(row['state'])} {h(reasons)}</li>"
            )
        if row["count"]:
            for path in row["files"]:
                if path.endswith(".jsonl") and re.fullmatch(
                    r"[A-Za-z0-9_-]+\.jsonl", path
                ):
                    sections[path] = section
                    groups[section].append((path, row))
    adjacent = references(bundle, entries, sections, receipt["documentIndex"])
    counts = {}
    for path, data in files:
        if path in sections:
            counts[path] = len(data.splitlines())
            if counts[path]:
                row = next(r for f, r in groups[sections[path]] if f == path)
                records(bundle, sections[path], path, row["label"], data, adjacent)
    summary = receipt.get("customFields")
    docs = receipt["documentIndex"]
    if docs:
        documents(bundle, docs, sections)
    if summary:
        fields(bundle, summary, values, sections)
    body = [
        "<p>Keep the original ZIP and save its capture ID separately. This copy is private and unencrypted.</p>",
        "<code>" + h(receipt["capture"]) + "</code>",
        "<nav>"
        + link("receipt.json", "Backup receipt")
        + " · "
        + link("manifest.json", "File inventory")
        + "</nav>",
    ]
    workforce = receipt.get("workforce")
    if workforce:
        body.append("<h2>Employees and time</h2><p>"
                    f"{workforce['employees']} employee records · {workforce['entries']} time entries · "
                    f"{workforce['review']} to review · {workforce['missingLinks']} missing time links. "
                    "No payroll or invoices created.</p>")
        if workforce["incomplete"]:
            body.append('<p class="attention">Incomplete lists · ' + h(", ".join(workforce["incomplete"])) + '</p>')
    stock = receipt.get("stockAtClose")
    if stock:
        if stock.get("reason"):
            body.append('<p class="attention">Opening inventory needs review. ' + h(stock["reason"]) + '</p>')
        else:
            body.append("<details><summary>Opening inventory · " + h(stock["day"]) + " · $"
                        + h(stock["value"]) + "</summary><p>Quantities at import. No extra journal entry.</p>")
            for item in stock["rows"]:
                body.append("<article>" + h(item["name"]) + " · Quantity " + h(item["quantity"])
                            + " · $" + h(item["value"]) + "</article>")
            body.append("</details>")
    manual = receipt.get("supplements")
    if manual:
        body.append("<h2>Additional exports</h2><p>Added manually for reference. "
                    "These files have no effect on ledger balances or QuickBooks coverage.</p>")
        for item in manual["files"]:
            body.append("<article>" + h(item["category"]) + " · "
                        + link("capture/" + item["path"], item["name"])
                        + " · " + h(item["bytes"]) + " bytes</article>")
    if pending or receipt["documentErrors"]:
        body.append(
            f'<details class="attention"><summary>Review {len(pending)} categories and {len(receipt["documentErrors"])} missing files</summary><ul>{"".join(pending)}</ul></details>'
        )
    response_count=report_index(bundle,receipt["coverage"],sections)
    if response_count:
        body.append("<article>"+link("Browse/Reports/index.html","Original report responses")
                    + f" · {response_count} saved, including retries</article>")
    summary_links = receipt.get("recordLinks")
    if summary_links and summary_links["total"]:
        body.append(
            "<article>"
            + link("Browse/Links/index.html", "Record links")
            + f" · {summary_links['total']} references · {summary_links['recovered']} records recovered by ID · {summary_links['unresolved']} unresolved references</article>"
        )
        if summary_links["blocksImport"]:
            body.append(
                '<p class="attention">Import paused. A financial record was missing from the main lists. Keep this copy and run a new backup.</p>'
            )
    changes = receipt.get("recentChanges")
    if changes:
        path = "recent_changes.jsonl"
        title = "Recent changes and deletions"
        if counts.get(path):
            title = link(page(sections[path], path, 1), title)
        body.append(f"<h2>{title}</h2>")
        body.append(
            f"<p>{changes['count']} saved · {changes['deleted']} deletion notices · "
            f"{changes['checked']} of {changes['requested']} categories checked.</p>"
            "<p>These records are stored separately. Deletion notices may contain only an ID and date.</p>"
        )
        if changes["conflicts"]:
            message = "Import paused. " if changes["blocksImport"] else ""
            body.append(
                f'<p class="attention">{message}The lists disagree. Keep this copy and back up again.</p>'
            )
            for item in changes["conflicts"]:
                location = target(
                    sections, dict(file=path, record=item["record"])
                ).removeprefix("../../")
                text = (
                    link(location, item["kind"] + " · " + item["id"])
                    + " · "
                    + h(item["reason"])
                )
                if item["original"]:
                    main = target(
                        sections, dict(file=item["file"], record=item["original"])
                    ).removeprefix("../../")
                    text += " · " + link(main, "View original")
                body.append("<article>" + text + "</article>")
    for category in receipt["coverage"]:
        if category.get("discoverySummary"):
            body.append(
                "<article><strong>" + h(category["label"]) + "</strong> · "
                + h(category["discoverySummary"])
                + (" The full list is unverified." if category["state"] != "saved" else "")
                + "</article>"
            )
    body.append("<h2>Find your data</h2>")
    proof = receipt.get("workspaceVerification", {}).get("balanceProof")
    if proof:
        destination = "Browse/Balances/index.html"
        bundle.writestr(destination, balance_page(proof))
        body.append("<article>" + link(destination, "Opening and closing balances")
                    + f" · {proof['transactions']} transactions checked at import</article>")
    if summary:
        body.append(
            "<article>"
            + link("Browse/Custom fields/index.html", "Custom fields")
            + f" · {len(summary['definitions'])} fields · {summary['values']} populated entries</article>"
        )
    if docs:
        body.append(
            "<article>"
            + link("Browse/Documents/index.html", "Attachments and PDFs")
            + f" · {len(docs)} references</article>"
        )
    for section in GROUPS:
        links = []
        for path, row in sorted(groups[section], key=lambda x: x[1]["label"]):
            if counts.get(path) and row["kind"] != "changes":
                links.append(
                    "<li>"
                    + link(page(section, path, 1), row["label"])
                    + f" · {counts[path]:,} · {h(row['state'])}</li>"
                )
        if links:
            body.append("<h2>" + section + "</h2><ul>" + "".join(links) + "</ul>")
    body.append(
        "<h2>What to check</h2>"
        + "".join("<p>" + h(line) + "</p>" for line in receipt["limitations"])
    )
    body.append(
        "<p>The capture folder holds the originals. Browse contains reading copies. An empty list does not guarantee that the source shared every record.</p>"
    )
    bundle.writestr(
        INDEX, html(receipt.get("company") or "QuickBooks backup", "".join(body), True)
    )
