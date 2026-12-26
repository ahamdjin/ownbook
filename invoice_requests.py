"""Bridge a local Twenty request into one reviewable draft, never a posting."""

from datetime import date, timedelta
import logging
import crm
import delivery
import operations
import workspace


def prepare(path):
    requests = list(crm.deals())
    if not requests:
        return []
    with operations.transaction(path, False) as (conn, _):
        seen = {
            row[0]
            for row in conn.exec_driver_sql(
                "SELECT request FROM actions WHERE request LIKE 'deal-draft-%'"
            )
        }
    pending = [
        r
        for r in requests
        if "deal-draft-" + r["uid"] not in seen
        and r["amount"]
        and r["name"].strip()
        and (r["company"] or r["person"])
    ]
    if not pending:
        return []
    directory = crm.directory()
    made = []
    for deal in pending:
        try:
            draft = _prepare_one(path, directory, deal)
            if draft:
                made.append(draft)
        except ValueError:
            logging.warning("Check invoice details for opportunity %s", deal["uid"])
    return made


def _prepare_one(path, directory, deal):
    party = directory.get(
        "companies:" + deal["company"]
        if deal["company"]
        else "people:" + deal["person"]
    )
    if not party:
        return None
    with delivery.LOCK:
        state = operations.snapshot(path)
        uid = deal["uid"]
        if any(a.get("opportunityId") == uid for a in state["acts"]) or any(
            operations.deal_id(d["payload"]) == uid for d in state["drafts"]
        ):
            return None
        revenue = next(
            (a["id"] for a in state["accounts"] if a["role"] == "OPERATING_REVENUE"),
            None,
        )
        if not revenue:
            return None
        when = date.fromisoformat(state["today"])
        p = dict(
            op="draft",
            request="deal-draft-" + uid,
            kind="Invoice",
            version=state["company"]["version"],
            day=when.isoformat(),
            due=(when + timedelta(days=30)).isoformat(),
            opportunityId=uid,
            contact="crm:" + party["source"] + ":" + party["uid"],
            description=deal["name"][:500],
            items=[
                dict(
                    account=revenue,
                    description=deal["name"][:500],
                    amount=deal["amount"],
                )
            ],
        )
        return operations.mutate(path, p, party=party, deal=crm.deal_link(deal))


def worker(registry, stop):
    while not stop.wait(20):
        for path in registry.folder.glob("*.sqlite"):
            if stop.is_set():
                return
            try:
                business = registry.business(path.stem)
                token = workspace.active.set(business)
                try:
                    if workspace.target(crm.KEY)[1].is_file():
                        with registry.saving(path.stem):
                            prepare(path)
                finally:
                    workspace.active.reset(token)
            except (ConnectionError, ValueError) as exc:
                # Inactive workspaces can be paused. Retry when they reopen.
                if not isinstance(exc.__cause__, ConnectionError):
                    logging.warning("Invoice requests pending for %s", path.stem)
            except Exception:
                logging.exception("Invoice request processing failed for %s", path.stem)
