"""Independent controls for the fixed Tryton sample. No SQL writes."""

from collections import defaultdict
from datetime import date
from decimal import Decimal as D
from zipfile import ZipFile
from proteus import Model, Report


class RollbackProbe(Exception):
    """Abort the transaction even when the server accepts the entry."""


def probe_unbalanced(cfg, template, cash, income):
    from trytond.modules.account.exceptions import PostError
    from trytond.transaction import Transaction

    move = cfg.pool.get("account.move")
    journal = template.journal.id
    period = template.period.id
    day = template.date
    company = template.company.id
    from trytond.transaction import TransactionError

    extras = {}
    for _ in range(10):
        try:
            with Transaction().start("trial", cfg.user, context=cfg.context, **extras):
                (bad,) = move.create(
                    [
                        dict(
                            company=company,
                            journal=journal,
                            period=period,
                            date=day,
                            description="Deliberately unbalanced",
                            lines=[
                                (
                                    "create",
                                    [
                                        dict(
                                            account=cash.id,
                                            debit=D("1.00"),
                                            credit=D(0),
                                        ),
                                        dict(
                                            account=income.id,
                                            debit=D(0),
                                            credit=D("0.99"),
                                        ),
                                    ],
                                )
                            ],
                        )
                    ]
                )
                assert len(bad.lines) == 2
                move.post([bad])
                cursor = Transaction().connection.cursor()
                cursor.execute(
                    f"SELECT m.state,l.debit,l.credit FROM account_move m JOIN account_move_line l ON l.move=m.id WHERE m.id={int(bad.id)}"
                )
                rows = cursor.fetchall()
                assert len(rows) == 2 and all(row[0] == "posted" for row in rows)
                assert sum(
                    D(str(debit)) - D(str(credit)) for _, debit, credit in rows
                ) == D("0.01")
                raise RollbackProbe
        except PostError:
            outcome = "rejected"
            break
        except RollbackProbe:
            outcome = "accepted within transaction"
            break
        except TransactionError as error:
            error.fix(extras)
    else:
        raise AssertionError("Could not acquire sequence lock")
    assert not Model.get("account.move").find(
        [("description", "=", "Deliberately unbalanced")]
    )

    return outcome


def check(cfg, accounts, proof, settled, summary):
    from trytond.transaction import Transaction

    with Transaction().start("trial", cfg.user, readonly=True) as tx:
        cursor = tx.connection.cursor()
        cursor.execute(
            "SELECT m.date,l.account,l.debit,l.credit,m.id FROM account_move_line l JOIN account_move m ON l.move=m.id WHERE m.state='posted'"
        )
        rows = cursor.fetchall()
        cursor.execute(
            "SELECT name FROM ir_module WHERE state='activated' ORDER BY name"
        )
        summary["modules"] = [
            x[0] for x in cursor.fetchall() if x[0] not in ("ir", "res")
        ]
    moves = defaultdict(D)
    for day, account, debit, credit, mid in rows:
        moves[mid] += D(str(debit)) - D(str(credit))
    assert not any(moves.values()) and len(moves) == (7 if settled else 5)
    assert len(Model.get("account.move").find([])) == len(moves)
    assert all(r[1] in {a.id for a in accounts.values()} for r in rows)
    summary["posted_moves"] = len(moves)
    summary["journal_lines"] = len(rows)
    (fiscalyear,) = Model.get("account.fiscalyear").find([])
    ledger = Model.get("account.general_ledger.account")
    context = dict(
        company=cfg.context["company"], fiscalyear=fiscalyear.id, posted=True
    )
    for stage in ("opening", "closing"):
        cutoff = date.fromisoformat(proof[stage + "Date"])
        balances = defaultdict(D)
        for day, account, debit, credit, _ in rows:
            if day <= cutoff:
                balances[account] += D(str(debit)) - D(str(credit))
        with cfg.set_context(**context, to_date=cutoff):
            native = {
                r.account.id: r.end_balance
                for r in ledger.find(
                    [("account", "in", [a.id for a in accounts.values()])]
                )
            }
        for item in proof["accounts"]:
            if item["id"] not in accounts:
                assert item[stage]["source"] is None
                continue
            aid = accounts[item["id"]].id
            expected = D(item[stage]["source"] or "0")
            assert native[aid] == balances[aid] == expected, (
                item["name"],
                cutoff,
                native[aid],
                balances[aid],
                expected,
            )
            summary.setdefault("verified_balances", {}).setdefault(str(cutoff), {})[
                item["name"]
            ] = format(expected, ".2f")
    if settled:
        assert sum(
            (
                D(str(dr)) - D(str(cr))
                for _, a, dr, cr, _ in rows
                if a == accounts["1"].id
            ),
            D(0),
        ) == D("4050.01")


def reports(cfg, folder, inv):
    folder.mkdir(exist_ok=True)
    (fiscalyear,) = Model.get("account.fiscalyear").find([])
    context = dict(
        company=cfg.context["company"], fiscalyear=fiscalyear.id, posted=True
    )
    with cfg.set_context(**context):
        ledger = Model.get("account.general_ledger.account").find([])
        moves = Model.get("account.move").find([])
    outputs = {}
    for key, data in [
        ("account.invoice", [inv]),
        ("account.trial_balance", ledger),
        ("account.general_ledger", ledger),
        ("account.move.general_journal", moves),
    ]:
        ext, body, *_ = Report(key, context=context).execute(data)
        assert ext in ("odt", "ods") and body.startswith(b"PK")
        path = folder / (key + "." + ext)
        path.write_bytes(body)
        with ZipFile(path) as z:
            content = z.read("content.xml")
            assert len(content) > 100
            if key == "account.invoice":
                assert b"Site survey" in content
        outputs[key] = ext
    return outputs
