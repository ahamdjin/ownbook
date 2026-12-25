"""Use the isolated, disposable QA Twenty stack. No UI, no real providers."""

import base64
import hashlib
import time
from unittest.mock import patch
from uuid import uuid4

from api_suite import ROOT, api, app, crm, http, serve

from twenty.business import Business


def wait_for(fn):
    for _ in range(65):
        value = fn()
        if value:
            return value
        time.sleep(1)
    raise AssertionError("Timed out waiting for connected records")


def run():
    root = ROOT / "data/qa-business/data"
    folder = root / "workspaces"
    key = "59b3a11021c1409d884e3165d58d2513"
    b = Business(root / "businesses" / key)
    assert b.root.parent.parent == root and b.port == 18326
    b.verify()
    query = lambda q, **v: b.query(q, "graphql", **v)
    tag = uuid4().hex[:9]
    target = "/books/" + key
    token = api.issue(folder, key, "write", days=1)
    grant = folder / ".api-keys" / hashlib.sha256(token.encode()).hexdigest()
    try:
        with (
            patch.object(app.delivery, "worker", lambda *args: None),
            patch.object(crm, "KEY", root / "offline" / "twenty.key"),
            serve(folder, integrated=True) as port,
        ):

            def call(suffix="", p=None, status=None):
                return http(port, token, target + suffix, p, status)

            def write(op, **values):
                return call(
                    "/actions",
                    dict(
                        values,
                        op=op,
                        request=uuid4().hex,
                        version=call()["company"]["version"],
                    ),
                )["id"]

            assert call()["company"]["name"] == "New studio QA"
            company = query(
                "mutation($name:String!){createCompany(data:{name:$name}){id}}",
                name="QA Studio " + tag,
            )["createCompany"]["id"]
            person = query(
                'mutation($id:UUID!,$name:String!){createPerson(data:{name:{firstName:"Alex",lastName:$name},companyId:$id}){id}}',
                id=company,
                name=tag,
            )["createPerson"]["id"]
            opp = query(
                'mutation($c:UUID!,$p:UUID!,$n:String!){createOpportunity(data:{name:$n,stage:PROPOSAL,amount:{amountMicros:144500000,currencyCode:"USD"},companyId:$c,pointOfContactId:$p}){id}}',
                c=company,
                p=person,
                n="QA " + tag,
            )["createOpportunity"]["id"]
            for source, ident in (
                ("people", person),
                ("companies", company),
                ("opportunities", opp),
            ):
                assert any(r["uid"] == ident for r in call("/crm/" + source)["rows"])
                if source != "opportunities":
                    assert any(
                        r["uid"] == opp
                        for r in call("/crm/" + source + "/" + ident + "/opportunities")
                    )
            local = write("invoiceCustomer", name="QA contact " + tag)
            assert write("linkParty", id=local, contact="crm:people:" + person) == local
            assert call("/crm/opportunities/" + opp)["amount"] == "144.50"
            print(
                "PASS native GraphQL creation, directory lookup, contact linking and customer-specific opportunities",
                flush=True,
            )
            field = next(
                f
                for f in call("/crm/fields")
                if f["object"] == "opportunities" and f["name"] == "name"
            )
            spec = next(
                (
                    f
                    for f in call("/custom-fields")["data"]
                    if f.get("sourceId") == field["id"]
                ),
                None,
            )
            if not spec:
                write(
                    "customField",
                    field={
                        "label": "QA deal",
                        "type": "Text",
                        "sourceId": field["id"],
                        "sourceObject": "opportunities",
                        "kinds": ["Invoice"],
                        "print": True,
                    },
                )
            fields = call("/fields/opportunities/" + opp)
            assert "QA " + tag in fields.values()
            assert not any(
                d["payload"].get("opportunityId") == opp
                for d in call("/drafts")["data"]
            )
            query(
                "mutation($id:UUID!){updateOpportunity(id:$id,data:{stage:CUSTOMER}){stage}}",
                id=opp,
            )
            drafts = wait_for(
                lambda: [
                    d
                    for d in call("/drafts")["data"]
                    if d["payload"].get("opportunityId") == opp
                ]
            )
            (draft,) = drafts
            assert draft["payload"]["items"][0]["amount"] == "144.50"
            print(
                "PASS mapped fields and background automation from won opportunity to one draft",
                flush=True,
            )
            state = call()
            item = draft["payload"]["items"][0]
            attachment = b"%PDF-1.4\n%%EOF"
            num = "API-" + tag
            invoice = dict(
                draft["payload"],
                draft=draft["id"],
                items=[dict(item, qty="1", rate="144.50")],
                custom=fields,
                invoice={
                    "number": num,
                    "terms": "30",
                    "files": [
                        {
                            "name": "qa.pdf",
                            "mime": "application/pdf",
                            "data": base64.b64encode(attachment).decode(),
                        }
                    ],
                },
                request=uuid4().hex,
                version=state["company"]["version"],
            )
            result = call("/invoices", invoice)
            assert not result.get("warning"), result
            ident = result["id"]
            assert call("/invoices", invoice)["id"] == ident
            document = call("/invoices/" + str(ident))["data"]
            assert document["balance"] == 14450
            assert (
                call("/files/" + document["detail"]["invoice"]["files"][0]["id"])
                == attachment
            )
            pdf = call("/invoices/" + str(ident) + "/pdf")
            assert pdf.startswith(b"%PDF") and len(pdf) > 5000
            print(
                "PASS invoice post, idempotent retry, attachment and PDF download",
                len(pdf),
                "bytes",
                flush=True,
            )
            bank = next(a["id"] for a in state["accounts"] if a["role"] == "BANK")
            for amount, remaining in [("40.00", 10450), ("104.50", 0)]:
                res = call(
                    "/receipts",
                    {
                        "request": uuid4().hex,
                        "version": call()["company"]["version"],
                        "day": state["today"],
                        "contact": document["contact"],
                        "bank": bank,
                        "amount": amount,
                        "allocations": [{"id": ident, "amount": amount}],
                    },
                )
                assert not res.get("warning"), res
                assert call("/invoices/" + str(ident))["data"]["balance"] == remaining
            assert call("/actions", {"op": "syncViews"})["changed"] == 0

            def tasks():
                return [
                    e
                    for e in query("{tasks(first:100){edges{node{title}}}}")["tasks"][
                        "edges"
                    ]
                    if e["node"]["title"] == "Review invoice " + num
                ]

            assert len(wait_for(tasks)) == 1
            rows = query(
                "query($id:UUID!){transactions(filter:{opportunityId:{eq:$id}}){edges{node{id paymentState companyId personId entryKind}}}}",
                id=opp,
            )["transactions"]["edges"]
            assert len(rows) == 3 and all(
                e["node"]["personId"] == person and e["node"]["companyId"] == company
                for e in rows
            )
            assert any(
                e["node"]["entryKind"] == "Invoice"
                and e["node"]["paymentState"] == "Paid"
                for e in rows
            )
            vendor = "crm:companies:" + company
            expense = next(a["id"] for a in state["accounts"] if a["role"] == "OPERATING_EXPENSE")
            bill = write("post", kind="Bill", contact=vendor, day=state["today"], due=state["today"],
                         items=[dict(account=expense, amount="19.82")])
            number = call("/bills/" + str(bill))["data"]["num"]
            assert call("/actions", {"op": "syncViews"})["changed"] == 0
            def bill_tasks():
                return [e for e in query("{tasks(first:100){edges{node{title}}}}")["tasks"]["edges"]
                        if e["node"]["title"] == "Review bill " + number]
            assert len(wait_for(bill_tasks)) == 1
            print("PASS bill review task and duplicate-free resync")
            binding = app.workspace.active.set(b)
            try:
                for name, uid in [
                    ("companies", company),
                    ("people", person),
                    ("opportunities", opp),
                ]:
                    assert any(
                        r["id"] == uid for r in crm.read_local("/rest/" + name)[name]
                    )
                for name in ["transactions", "ledgerAccounts"]:
                    records = app.ledger_views.request("GET", "rest/" + name)[name]
                    assert records
                    if name == "transactions":
                        assert (
                            len([r for r in records if r.get("opportunityId") == opp])
                            == 3
                        )
            finally:
                app.workspace.active.reset(binding)
            print(
                "PASS 2 receipts, Paid in Twenty, 1 review task, REST/GraphQL relationships, no pending projections",
                call("/check"),
            )
    finally:
        grant.write_text("{}")


if __name__ == "__main__":
    run()
