"""Local bank statement preview and explicit, atomic import. No bank connections."""

import csv
import hashlib
import io
import re
from collections import Counter
from datetime import date, datetime

import operations as o
import workflows as w
from relationships import local_id
from migration import require


def parsedate(value, fmt):
    raw = value.strip().replace("'", "/").replace(" ", "0")
    if re.fullmatch(r"\d{4}-\d\d-\d\d|\d{8}", raw):
        return o.day(raw)
    if fmt == "ISO":
        raise ValueError("Choose the date order for dates using slashes")
    order = "%m/%d/" if fmt == "MDY" else "%d/%m/"
    return (
        datetime.strptime(raw, order + ("%y" if len(raw.split("/")[-1]) == 2 else "%Y"))
        .date()
        .isoformat()
    )


def number(raw):
    v = raw.strip()
    require(
        re.fullmatch(
            r"(?:[-+]?\$?|\$-?|\(\$?)(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?\)?",
            v,
        )
        and v.startswith("(") == v.endswith(")"),
        "Invalid amount or thousands separator",
    )
    v = v.replace(",", "").replace("$", "").removeprefix("+")
    if v.startswith("(") and v.endswith(")"):
        v = "-" + v[1:-1]
    if "." in v:
        a, b = v.split(".", 1)
        if len(b) > 2 and not b[2:].strip("0"):
            v = a + "." + b[:2]
    return o.money(v, False)


def rows(body, fmt):
    body = body.lstrip("\ufeff \r\n\t")
    if re.search(r"<(?:OFX|STMTTRN)>", body, re.IGNORECASE):
        require(
            len(re.findall(r"<BANKTRANLIST>", body, re.IGNORECASE)) <= 1,
            "Import a single bank account at a time",
        )
        require(
            all(
                ccy.upper() == "USD"
                for ccy in re.findall(r"<CURDEF>\s*([A-Za-z]+)", body, re.IGNORECASE)
            ),
            "Only USD bank statements are supported",
        )
        for chunk in re.split("<STMTTRN>", body, flags=re.IGNORECASE)[1:]:
            record = re.split("</STMTTRN>", chunk, maxsplit=1, flags=re.IGNORECASE)[0]
            fields = {}
            for key, value in re.findall(r"<(\w+)>\s*([^<\r\n]+)", record):
                key = key.upper()
                if key in ("DTPOSTED", "TRNAMT", "FITID"):
                    require(key not in fields, "Repeated OFX field " + key)
                fields[key] = value.strip()
            yield (
                parsedate(fields["DTPOSTED"][:8], fmt),
                fields.get("NAME") or fields.get("MEMO") or fields.get("TRNTYPE"),
                number(fields["TRNAMT"]),
                fields.get("FITID", ""),
            )
    elif body.startswith("!"):
        require(
            len(re.findall(r"^!Type:", body, re.MULTILINE)) == 1
            and re.match("!Type:(Bank|Cash|CCard)\\s", body, re.IGNORECASE),
            "Use a single bank, cash or card QIF",
        )
        require(body.rstrip().endswith("^"), "Incomplete QIF record")
        for record in body.split("^"):
            if not record.strip():
                continue
            lines = record.strip().splitlines()
            require(
                not any(l.startswith("S") for l in lines),
                "Split QIF records need manual review",
            )
            r = {}
            for line in filter(None, lines):
                if line[0] in ("D", "T", "U"):
                    require(line[0] not in r, "Repeated QIF date or amount. Check record separators.")
                r[line[0]] = line[1:].strip()
            if "U" in r:
                require(number(r["T"]) == number(r["U"]), "Conflicting QIF amounts")
            yield (
                parsedate(r["D"], fmt),
                r.get("P") or r.get("M") or "Bank entry",
                number(r["T"]),
                "",
            )
    else:
        from preservation.evidence import currency_evidence
        from preservation.financial_columns import bank_amount
        from qbo_reports import token

        reader = csv.DictReader(io.StringIO(body, newline=""), strict=True)
        labels = [token(k) for k in (reader.fieldnames or []) if k.strip()]
        require(len(labels) == len(set(labels)), "Repeated bank CSV column. Use a single heading for each field.")
        for row in reader:
            require(
                None not in row and None not in row.values(), "Invalid column count"
            )
            v = {k.strip().lower(): x.strip() for k, x in row.items()}
            d = v.get("date") or v.get("posting date") or v.get("transaction date")
            desc = (
                v.get("description") or v.get("payee") or v.get("memo") or v.get("name")
            )
            require(
                d and desc,
                "Include Date, Description and signed Amount, or Debit and Credit columns",
            )
            currency_evidence({token(k): value for k, value in v.items() if value}, "Bank statement")
            n = number(v["amount"]) if v.get("amount") else None
            if v.get("debit") or v.get("credit"):
                n = bank_amount(number(v.get("credit") or "0"), number(v.get("debit") or "0"),
                                n, "Bank statement")
            require(n, "Provide a non-zero amount or one unsigned debit or credit per line")
            yield (
                parsedate(d, fmt),
                desc,
                n,
                v.get("fitid") or v.get("transaction id") or "",
            )


def review(c, p):
    require(p.get("format") in ("ISO", "MDY", "DMY"), "Choose a date format")
    bank = local_id(p["bank"])
    require(o.chart(c)[bank]["role"] == "BANK", "Choose a bank account")
    body = o.text(p["body"], 2_000_000)
    existing = (
        {
            r["fingerprint"]: r["activity"]
            for r in o.data(c, "SELECT * FROM bank_imports WHERE bank=?", bank)
        }
        if w.enabled(c)
        else {}
    )
    candidates = {}
    linked = set(existing.values())
    by_id = {}
    for a in o.register(c):
        by_id[a["id"]] = a
        if a.get("correction") or a.get("original"):
            continue
        v = w.bank_value(a, bank)
        if v:
            candidates.setdefault((a["day"], v), []).append(a["id"])
    res = []
    seen = Counter()
    try:
        for d, desc, n, key in rows(body, p["format"]):
            require(
                n and d <= date.today().isoformat(),
                "Use non-zero posted amounts through today",
            )
            require(len(res) < 2000, "Use no more than 2,000 entries per file")
            desc = o.text(desc, 450)
            identity = "id:" + key if key else f"{d}|{n}|{desc.casefold()}"
            seen[identity] += 1
            require(
                not key or seen[identity] == 1,
                "The file contains duplicate bank identifiers",
            )
            fp = hashlib.sha256(f"{identity}|{seen[identity]}".encode()).hexdigest()
            if fp in existing:
                saved = by_id[existing[fp]]
                require(
                    saved["day"] == d and w.bank_value(saved, bank) == n,
                    "A previous bank ID now has a different date or amount",
                )
            res.append(
                {
                    "day": d,
                    "description": desc,
                    "amount": n,
                    "fingerprint": fp,
                    "existing": existing.get(fp),
                    "matches": [
                        i for i in candidates.get((d, n), []) if i not in linked
                    ],
                    "linked": [i for i in candidates.get((d, n), []) if i in linked],
                }
            )
    except (KeyError, csv.Error, ValueError) as e:
        raise ValueError(f"Bank record {len(res) + 1}: {e}") from e
    require(res, "No bank entries found")
    return res


def preview(path, p):
    with o.transaction(path, False) as (c, _):
        return review(c, p)


def commit(c, s, p):
    bank = local_id(p["bank"])
    available = {r["fingerprint"]: r for r in review(c, p)}
    used = set()
    ids = set()
    require(p["choices"], "Choose at least one transaction")
    # A match must keep the bank's narrative separately from the book memo.
    c.exec_driver_sql("""CREATE TABLE IF NOT EXISTS bank_descriptions(
        bank INTEGER, fingerprint TEXT, description TEXT NOT NULL,
        PRIMARY KEY(bank,fingerprint),
        FOREIGN KEY(bank,fingerprint) REFERENCES bank_imports(bank,fingerprint) ON DELETE CASCADE)""")
    for choice in p["choices"]:
        r = available[choice["fingerprint"]]
        require(
            not r["existing"] and r["fingerprint"] not in ids,
            "This row was imported previously",
        )
        ids.add(r["fingerprint"])
        if choice.get("match"):
            i = local_id(choice["match"])
            require(
                i in r["matches"] and i not in used, "Invalid or repeated bank match"
            )
        else:
            account = local_id(choice["account"])
            require(
                not (r["matches"] or r["linked"]) or choice.get("distinct") is True,
                "Review the possible duplicate first",
            )
            require(
                account != bank
                and o.chart(c)[account]["role"] not in ("PAYABLE", "RECEIVABLE"),
                "Use a different, non-control account",
            )
            i = w.journal(
                c,
                s,
                r["day"],
                r["description"],
                {bank: r["amount"], account: -r["amount"]},
                {"bankFile": True},
            )
        used.add(i)
        c.exec_driver_sql(
            "INSERT INTO bank_imports VALUES(?,?,?)", (bank, r["fingerprint"], i)
        )
        c.exec_driver_sql(
            "INSERT OR REPLACE INTO bank_descriptions VALUES(?,?,?)",
            (bank, r["fingerprint"], r["description"]),
        )
    return len(used)
