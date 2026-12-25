"""Install native Twenty workflows and activate only the unmodified accounting templates."""

if __package__:
    from .records import OBJECTS
else:
    from records import OBJECTS

from uuid import uuid4


def publisher_permissions(query):
    objects = {
        e["node"]["nameSingular"]: e["node"]["id"]
        for e in query("{objects(paging:{first:250}){edges{node{id nameSingular}}}}")[
            "objects"
        ]["edges"]
    }
    (role,) = [
        r["id"]
        for r in query("{getRoles{id label}}")["getRoles"]
        if r["label"] == "Ledger publisher"
    ]
    perms = [
        dict(
            objectMetadataId=objects[k],
            canReadObjectRecords=True,
            canUpdateObjectRecords=k.startswith("ledger") or k == "transaction",
            canSoftDeleteObjectRecords=False,
            canDestroyObjectRecords=False,
        )
        for k in ["company", "person", "opportunity", "transaction", "ledgerAccount"] + OBJECTS
    ]
    query(
        "mutation ($i:UpsertObjectPermissionsInput!) { upsertObjectPermissions(upsertObjectPermissionsInput:$i) {objectMetadataId} }",
        i=dict(roleId=role, objectPermissions=perms),
    )


def templates(query):
    def run(q, **v):
        return query(q, "graphql", **v)

    fields = {
        (n["nameSingular"], f["name"]): f
        for e in query(
            "{objects(paging:{first:250}){edges{node{nameSingular fieldsList{id name type}}}}}"
        )["objects"]["edges"]
        for n in [e["node"]]
        for f in n["fieldsList"]
    }
    existing = {
        e["node"]["name"]: e["node"]["id"]
        for e in run("{coreWorkflows(first:100){edges{node{id name}}}}")[
            "coreWorkflows"
        ]["edges"]
    }
    for title, entity, field, value, event, step, inputs in rules():
        # A similarly named workflow belongs to the user, even if still empty.
        if title in existing:
            continue
        wid = run(
            "mutation($n:String!){createCoreWorkflow(input:{name:$n}){id}}", n=title
        )["createCoreWorkflow"]["id"]
        ver = run(
            "query($id:UUID!){coreWorkflowsWithCurrentVersions(input:{coreWorkflowIds:[$id]}){currentVersion{id status trigger steps}}}",
            id=wid,
        )["coreWorkflowsWithCurrentVersions"][0]["currentVersion"]
        if ver["status"] != "DRAFT" or ver["steps"]:
            continue
        gid = str(uuid4())
        meta = fields[entity, field]
        filters = dict(
            stepFilterGroups=[dict(id=gid, logicalOperator="AND")],
            stepFilters=[
                dict(
                    id=str(uuid4()),
                    type=meta["type"],
                    operand="IS",
                    stepOutputKey="{{trigger.properties.after." + field + "}}",
                    value=value,
                    positionInStepFilterGroup=0,
                    stepFilterGroupId=gid,
                    fieldMetadataId=meta["id"],
                )
            ],
        )
        settings = dict(eventName=entity + "." + event, outputSchema={}, filter=filters)
        if event == "upserted":
            settings["fields"] = [field]
        trigger = dict(
            name="Record is created or updated"
            if event == "upserted"
            else "Record is created",
            type="DATABASE_EVENT",
            settings=settings,
            nextStepIds=[],
        )
        run(
            "mutation($i:UpdateCoreWorkflowVersionTriggerInput!){updateCoreWorkflowVersionTrigger(input:$i){trigger}}",
            i=dict(coreWorkflowVersionId=ver["id"], trigger=trigger),
        )
        action = dict(
            input=inputs,
            outputSchema={},
            errorHandlingOptions=dict(
                retryOnFailure=dict(value=0), continueOnFailure=dict(value=False)
            ),
        )
        run(
            "mutation($i:CreateCoreWorkflowVersionStepInput!){createCoreWorkflowVersionStep(input:$i){stepsDiff}}",
            i=dict(
                coreWorkflowVersionId=ver["id"],
                stepType=step,
                parentStepId="trigger",
                defaultSettings=action,
            ),
        )

        current = run(
            "query($id:UUID!){coreWorkflowsWithCurrentVersions(input:{coreWorkflowIds:[$id]}){currentVersion{steps}}}",
            id=wid,
        )["coreWorkflowsWithCurrentVersions"][0]["currentVersion"]
        (item,) = current["steps"]
        result = run(
            "mutation($i:UpdateCoreWorkflowVersionStepInput!){updateCoreWorkflowVersionStep(input:$i){id valid}}",
            i=dict(
                coreWorkflowVersionId=ver["id"],
                step=dict(
                    valid=True,
                    id=item["id"],
                    type=step,
                    name="Request invoice draft"
                    if entity == "opportunity"
                    else f"Create {value.lower()} review task",
                    settings=action,
                    nextStepIds=[],
                ),
            ),
        )
        if not result["updateCoreWorkflowVersionStep"]["valid"]:
            raise ValueError("Invalid accounting workflow step")


def rules():
    return [
        (
            "Prepare invoice when a deal is won",
            "opportunity",
            "stage",
            '["CUSTOMER"]',
            "upserted",
            "UPDATE_RECORD",
            dict(
                objectName="opportunity",
                objectRecordId="{{trigger.properties.after.id}}",
                objectRecord={"requestInvoiceDraft": True},
                fieldsToUpdate=["requestInvoiceDraft"],
            ),
        ),
        (
            "Create a review task for a new invoice",
            "transaction",
            "entryKind",
            "Invoice",
            "created",
            "CREATE_RECORD",
            dict(
                objectName="task",
                objectRecord={
                    "title": "Review invoice {{trigger.properties.after.name}}",
                    "status": "TODO",
                },
            ),
        ),
        (
            "Create a review task for a new bill",
            "transaction",
            "entryKind",
            "Bill",
            "created",
            "CREATE_RECORD",
            dict(
                objectName="task",
                objectRecord={
                    "title": "Review bill {{trigger.properties.after.name}}",
                    "status": "TODO",
                },
            ),
        ),
    ]


def activate(query):
    """Called once after initial publication, never on every sync or login."""
    return _activate_templates(query, migrate=False)


def migrate_transactions(query):
    """Copy only unchanged, active OwnBook templates using the former object name."""
    return _activate_templates(query, migrate=True)


def _activate_templates(query, migrate):
    status = "ACTIVE" if migrate else "DRAFT"

    def run(q, **v):
        return query(q, "graphql", **v)

    rows = run("{coreWorkflows(first:100){edges{node{id name statuses}}}}")[
        "coreWorkflows"
    ]["edges"]
    enabled = []
    for title, entity, field, value, event, step, inputs in rules():
        if migrate and entity != "transaction":
            continue
        hits = [r["node"] for r in rows if r["node"]["name"] == title]
        if len(hits) != 1 or hits[0]["statuses"] != [status]:
            continue
        ver = run(
            "query($id:UUID!){coreWorkflowsWithCurrentVersions(input:{coreWorkflowIds:[$id]}){currentVersion{id status trigger steps}}}",
            id=hits[0]["id"],
        )["coreWorkflowsWithCurrentVersions"][0]["currentVersion"]
        trigger = ver.get("trigger") or {}
        settings = trigger.get("settings", {})
        filters = settings.get("filter", {}).get("stepFilters", [])
        steps = ver.get("steps") or []
        if len(filters) != 1 or len(steps) != 1:
            continue
        test, action = filters[0], steps[0]
        if not (
            ver["status"] == status
            and trigger.get("type") == "DATABASE_EVENT"
            and settings.get("eventName") == ("ledgerEntry" if migrate else entity) + "." + event
            and settings.get("fields", []) == ([field] if event == "upserted" else [])
            and test.get("stepOutputKey")
            == "{{trigger.properties.after." + field + "}}"
            and test.get("operand") == "IS"
            and test.get("value") == value
            and action.get("valid")
            and action.get("type") == step
            and action.get("settings", {}).get("input") == inputs
            and trigger.get("nextStepIds") == [action["id"]]
            and not action.get("nextStepIds")
        ):
            continue
        if migrate:
            draft = run(
                "mutation($i:CreateDraftFromCoreWorkflowVersionInput!){createDraftFromCoreWorkflowVersion(input:$i){id status trigger}}",
                i=dict(coreWorkflowId=hits[0]["id"], coreWorkflowVersionIdToCopy=ver["id"]),
            )["createDraftFromCoreWorkflowVersion"]
            if draft["status"] != "DRAFT":
                raise ValueError("Expected a draft workflow")
            trigger = draft["trigger"]
            trigger["settings"]["eventName"] = entity + "." + event
            run(
                "mutation($i:UpdateCoreWorkflowVersionTriggerInput!){updateCoreWorkflowVersionTrigger(input:$i){trigger}}",
                i=dict(coreWorkflowVersionId=draft["id"], trigger=trigger),
            )
            ver = draft
        run(
            "mutation($id:UUID!){activateCoreWorkflowVersion(coreWorkflowVersionId:$id)}",
            id=ver["id"],
        )
        enabled.append(title)
    return enabled
