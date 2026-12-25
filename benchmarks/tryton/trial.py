"""Replay the fixed OwnBook synthetic example through unmodified Tryton modules."""

import hashlib
import json
import os
import sys
import zipfile
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from proteus import Model, config

HERE = Path(__file__).resolve().parent
WORK = HERE.parent / "work/tryton"
SOURCE = HERE.parents[1] / "output/playwright/project-workflow"
if not __debug__:
    raise RuntimeError("These tests require Python assertions")
DB = sys.argv[1]
assert DB in ("sqlite", "postgres")
CONF = WORK / ("sqlite.conf" if DB == "sqlite" else "tryton.conf")
assert (WORK / ("sqlite-ready" if DB == "sqlite" else "initialized")).exists()
for name in list(os.environ):
    if name.startswith("TRYTOND_"):
        del os.environ[name]
os.environ["DB_NAME"] = "trial"
os.environ["TRYTOND_CONFIG"] = str(CONF)
cfg = config.set_trytond(config_file=str(CONF))
from trytond import backend
from trytond.modules.account.tests.tools import (
    create_chart,
    create_fiscalyear,
    get_accounts,
)
from trytond.modules.account_invoice.tests.tools import (
    create_payment_term,
    set_fiscalyear_invoice_sequences,
)
from trytond.modules.company.tests.tools import create_company, get_company

assert backend.name == {"postgres": "postgresql", "sqlite": "sqlite"}[DB]
get = Model.get
Company = get("company.company")
Party = get("party.party")
Account = get("account.account")
Invoice = get("account.invoice")
Statement = get("account.statement")
Journal = get("account.statement.journal")
Term = get("account.invoice.payment_term")
Move = get("account.move")


def fixture():
    # Never replay a different archive if a browser trial refreshes the output.
    expected = "d4ab450199da6e513df2b8738de8bb89e32ab5be6af88911a2ec76a3415a4174"
    assert (
        hashlib.sha256((SOURCE / "verified.zip").read_bytes()).hexdigest() == expected
    ), "Expected the fixed synthetic archive"
    with zipfile.ZipFile(SOURCE / "verified.zip") as z:
        manifest = json.loads(z.read("manifest.json"))
        assert manifest["capture"] == (SOURCE / "backup.id.txt").read_text().strip()
        for name, sha, _ in manifest["inventory"]:
            assert hashlib.sha256(z.read("capture/" + name)).hexdigest() == sha

        def rows(k):
            return [
                json.loads(s, parse_float=str)
                for s in z.read("capture/" + k + ".jsonl").splitlines()
            ]

        docs = rows("invoice") + rows("bill")
        pays = rows("payment") + rows("bill_payment")
        assert [x["Id"] for x in docs + pays] == ["10", "11", "13", "12", "14"]
        assert [str(x["TotalAmt"]) for x in docs + pays] == [
            "4500",
            "2350",
            "950",
            "3500.01",
            "800",
        ]
        contacts = {
            x["Id"]: x["DisplayName"] for x in rows("customer") + rows("vendor")
        }
        splits = {}
        for report in rows("journal_report"):
            for row in report["Rows"]["Row"]:
                _, txn, _, _, account, debit, credit, *_ = row["ColData"]
                if account["id"] in ("3", "5", "6"):
                    splits.setdefault(txn["id"], []).append(
                        (account["id"], abs(D(debit["value"]) - D(credit["value"])))
                    )
        proof = json.loads(z.read("receipt.json"))["workspaceVerification"][
            "balanceProof"
        ]
        return docs, pays, contacts, splits, proof


def setup():
    if not Company.find([]):
        company_party = Party(name="OwnBook trial")
        company_party.save()
        create_company(party=company_party, currency="USD")
    company = get_company()
    assert (
        company.party.name == "OwnBook trial" and company.currency.code == "USD"
    )
    if not Account.find([], limit=1):
        create_chart()
    accounts = get_accounts()
    if not get("account.fiscalyear").find([]):
        year = set_fiscalyear_invoice_sequences(
            create_fiscalyear(today=date(2026, 7, 1))
        )
        year.click("create_period")
    if not Term.find([("name", "=", "Direct")]):
        create_payment_term().save()
    if not Journal.find([]):
        (journal,) = get("account.journal").find([("code", "=", "STA")], limit=1)
        Journal(
            name="Test bank",
            journal=journal,
            account=accounts["cash"],
            validation="balance",
        ).save()
    return accounts


def one_party(name):
    found = Party.find([("name", "=", name)])
    if not found:
        party = Party(name=name)
        party.save()
        return party
    (party,) = found
    return party


def invoice(doc, party, lines, accounts):
    ref = doc["DocNumber"]
    existing = Invoice.find([("reference", "=", ref), ("party", "=", party.id)])
    if existing:
        (inv,) = existing
    else:
        inv = Invoice(type="out" if "CustomerRef" in doc else "in")
        inv.party = party
        inv.invoice_date = date.fromisoformat(doc["TxnDate"])
        inv.reference = ref
        if doc.get("DueDate"):
            days = (date.fromisoformat(doc["DueDate"]) - inv.invoice_date).days
            name = f"Net {days}"
            terms = Term.find([("name", "=", name)])
            if not terms:
                term = Term(name=name)
                term.lines.new(type="remainder").relativedeltas.new(days=days)
                term.save()
            else:
                (term,) = terms
        else:
            (term,) = Term.find([("name", "=", "Direct")])
        inv.payment_term = term
        for code, amount in lines:
            row = inv.lines.new()
            row.account = accounts[code]
            row.description = accounts[code].name
            row.quantity = 1
            row.unit_price = amount
            if doc.get("Line"):
                (original,) = doc["Line"]
                row.description = original["Description"]
                row.quantity = original["SalesItemLineDetail"]["Qty"]
                row.unit_price = D(original["SalesItemLineDetail"]["UnitPrice"])
        inv.save()
    assert (
        inv.total_amount == D(doc["TotalAmt"])
        and inv.invoice_date.isoformat() == doc["TxnDate"]
    )
    if inv.state == "draft":
        from trytond.modules.account_invoice.exceptions import (
            InvoicePaymentTermDateWarning,
        )

        try:
            inv.click("post")
        except InvoicePaymentTermDateWarning as warning:
            assert ref in ("I1", "I2") and inv.invoice_date.year == 2026
            get("res.user.warning")(
                user=cfg.user, name=warning.name, always=False
            ).save()
            inv.click("post")
        inv.reload()
    assert inv.state in ("posted", "paid")
    if doc.get("DueDate"):
        assert any(
            l.maturity_date.isoformat() == doc["DueDate"] for l in inv.lines_to_pay
        )
    print("Posted or located", ref, inv.number, inv.total_amount, flush=True)
    return inv


def bank(name, events, opening, closing):
    (journal,) = Journal.find([])
    found = Statement.find([("name", "=", name)])
    assert sum((e[2] for e in events), D(0)) == closing - opening
    if found:
        (stmt,) = found
    else:
        stmt = Statement(name=name, date=events[-1][0])
        stmt.journal = journal
        stmt.start_balance = opening
        stmt.end_balance = closing
        for day, number, amount, inv in events:
            line = stmt.lines.new()
            line.number = number
            line.date = day
            line.description = number
            line.amount = amount
            line.party = inv.party
            line.related_to = inv
            assert line.amount == amount
        stmt.save()
    if stmt.state == "draft":
        stmt.click("validate_statement")
    if stmt.state == "validated":
        stmt.click("post")
    stmt.reload()
    assert stmt.state == "posted" and len(stmt.lines) == len(events)
    assert len({l.move.id for l in stmt.lines}) == len({e[1] for e in events})
    assert sorted(
        (x.date, x.number, x.amount, x.related_to.id) for x in stmt.lines
    ) == sorted((d, n, a, i.id) for d, n, a, i in events)
    return stmt


def run():
    docs, pays, contacts, splits, proof = fixture()
    base = setup()
    accounts = {"1": base["cash"], "2": base["receivable"], "4": base["payable"]}
    for key, code in [("3", "4.1.2"), ("5", "5.1.1"), ("6", "5.1.3")]:
        (accounts[key],) = Account.find([("code", "=", code)])
    invoices = {}
    for doc in sorted(docs, key=lambda d: d["TxnDate"]):
        ref = doc.get("CustomerRef") or doc["VendorRef"]
        party = one_party(contacts[ref["value"]])
        invoices[doc["Id"]] = invoice(doc, party, splits[doc["Id"]], accounts)
    events = []
    for p in pays:
        sign = 1 if "CustomerRef" in p else -1
        assert sum(D(l["Amount"]) for l in p["Line"]) == D(p["TotalAmt"])
        for line in p["Line"]:
            (link,) = line["LinkedTxn"]
            events.append(
                (
                    date.fromisoformat(p["TxnDate"]),
                    p.get("PaymentRefNum") or p["DocNumber"],
                    sign * D(line["Amount"]),
                    invoices[link["TxnId"]],
                )
            )
    statement = bank("QBO trial", events, D("0"), D("2700.01"))
    from verify import check, probe_unbalanced, reports
    from importlib.metadata import version

    settled = bool(Statement.find([("name", "=", "Follow up")]))
    summary = {
        "backend": DB,
        "trytond": version("trytond"),
        "fixture": (SOURCE / "backup.id.txt").read_text().strip(),
    }

    def verify_documents():
        state = {}
        assert len(Invoice.find([])) == 3
        for doc in docs:
            key = doc["Id"]
            inv = invoices[key]
            inv.reload()
            paid = settled and key in ("10", "13")
            assert inv.state == ("paid" if paid else "posted"), (key, inv.state)
            assert inv.amount_to_pay == (0 if paid else D(doc["Balance"])), (
                key,
                inv.amount_to_pay,
            )
            state[inv.reference] = dict(
                status=inv.state, remaining=format(inv.amount_to_pay, ".2f")
            )
        (line,) = invoices["10"].lines
        assert (line.description, line.quantity, line.unit_price) == (
            "Site survey",
            3,
            D("1500"),
        )
        return state

    summary["documents"] = verify_documents()
    if "--settle" in sys.argv and not settled:
        bank(
            "Follow up",
            [
                (date(2026, 4, 1), "P2", D("1500"), invoices["10"]),
                (date(2026, 4, 1), "BP2", D("-150"), invoices["13"]),
            ],
            D("2700.01"),
            D("4050.01"),
        )
        settled = True
        summary["documents"] = verify_documents()
    summary["one_cent_imbalance"] = probe_unbalanced(
        cfg, invoices["10"].move, accounts["1"], accounts["3"]
    )
    summary["imbalance_probe_rolled_back"] = True
    check(cfg, accounts, proof, settled, summary)
    phase = "settled" if settled else "imported"
    summary["reports"] = reports(cfg, WORK / f"{DB}-{phase}", invoices["10"])
    from attachments import preserve

    files = preserve(SOURCE / "verified.zip", get_company(), invoices, statement)
    (HERE / f"files-{DB}.json").write_text(
        json.dumps(files, indent=2, sort_keys=True) + "\n"
    )
    result = HERE / f"results-{DB}-{phase}.json"
    result.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print("Imbalance probe:", summary["one_cent_imbalance"])
    if DB == "postgres":
        assert summary["one_cent_imbalance"] == "rejected"
    print(
        "Verified",
        phase,
        DB,
        summary["posted_moves"],
        "balanced moves",
        summary["documents"],
    )


if __name__ == "__main__":
    run()
