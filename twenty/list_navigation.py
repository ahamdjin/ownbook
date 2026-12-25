"""Resolve the installed native views per workspace, preserving the workflow pages."""

if __package__:
    from .app_menu import APP_SECTION, organize
else:
    from app_menu import APP_SECTION, organize

if __package__:
    from .records import LISTS
    from .column_defaults import apply_columns
else:
    from records import LISTS
    from column_defaults import apply_columns

VIEWS = {
    "sales-and-expenses": ("Sales & expenses", "transactions", "33848915-d5bd-5426-a806-f6d6eaf25066"),
    "invoices": ("Invoices", "transactions", "f73d99c3-f6ed-5460-89ee-3a1080299040"),
    "bills": ("Bills", "transactions", "b9861cb3-102b-5c94-85f9-729f2906f2e3"),
    "chart-of-accounts": ("Chart of accounts", "ledgerAccounts", "7ffdad4d-21c3-52b7-bc26-411d7bbe1595"),
}


def register_defaults(meta, names, views):
    """Accept only factory layouts or interrupted migrations, never custom views."""
    specs = {
        VIEWS["chart-of-accounts"][2]: (
            ["name", "accountGroup", "accountType", "balance", "bookName"],
            [225,145,210,145,180], [0,1,2,3,4], [272,194,236,180,180], "bookName",
        ),
        VIEWS["sales-and-expenses"][2]: (
            ["transactionTitle","moneyIn","moneyOut","entryDay","entryKind","balance","paymentState"],
            [202,126,126,122,105,136,108], [2,3,4,0,1,5,6], [206,123,123,120,110,134,114], None,
        ),
    }
    for view in views:
        spec = specs.get(view["universalIdentifier"])
        if not spec:
            continue
        order, old_sizes, positions, sizes, hidden = spec
        fields = {names.get(f["fieldMetadataId"]): f for f in view["viewFields"]}
        if any(f["isVisible"] and k not in order for k, f in fields.items()):
            continue
        pending = []
        for i, key in enumerate(order):
            if key not in fields:
                break
            f = fields[key]
            target = (positions[i], sizes[i], key != hidden)
            current = (f["position"], f["size"], f["isVisible"])
            if current == target:
                continue
            if current != (-1 if key == "transactionTitle" else i, old_sizes[i], True) and not (key == "transactionTitle" and current == (-1,206,True)):
                break
            pending.append(dict(id=f["id"], update=dict(zip(("position","size","isVisible"),target))))
        else:
            for change in pending:
                meta("mutation($input:UpdateViewFieldInput!){updateViewField(input:$input){id}}", input=change)


def document_defaults(meta):
    """Configure only unset precision and the original, untouched SDK column layout."""
    objects = meta("{objects(paging:{first:250}){edges{node{nameSingular fieldsList{id name settings}}}}}")["objects"]["edges"]
    names = {}
    for obj in objects:
        if obj["node"]["nameSingular"] not in ("transaction","ledgerAccount","ledgerBankLine","ledgerReconciliationLine"):
            continue
        for field in obj["node"]["fieldsList"]:
            names[field["id"]] = field["name"]
            if field["name"] in ("amount", "balance") and not field["settings"]:
                meta("""mutation($id:UUID!, $p:UpdateFieldInput!){
                  updateOneField(input:{id:$id,update:$p}){id}}""",
                  id=field["id"], p={"settings": {"format": "full", "decimals": 2}})
    views = meta("{getViews{universalIdentifier viewFields{id fieldMetadataId position size isVisible}}}")["getViews"]
    register_defaults(meta, names, views)
    for view in views:
        transactions = view["universalIdentifier"] == VIEWS["sales-and-expenses"][2]
        if not transactions and view["universalIdentifier"] not in {VIEWS[k][2] for k in ("invoices", "bills")}:
            continue
        # Match by identity so an interrupted upgrade can safely resume.
        fields = {names.get(f["fieldMetadataId"]): f for f in view["viewFields"]}
        order = ["name", "company", "person", "paymentState", "entryDay", "dueDay",
                 "amount", "balance", "memo", "bookName"]
        if transactions:
            order = ["name", "entryKind", "entryDay", "company", "person", "amount",
                     "paymentState", "memo", "bookName", "reference"]
            widths = [145,115,125,180,155,126,116,200,155,150]
            positions = [0,1,2,4,5,3,6,7,8,9]
            sizes = [145,115,125,180,155,194,116,200,155,150]
        else:
            widths = [145,180,160,115,128,128,130,130,200,165]
            positions = [0,1,7,2,3,4,5,6,8,9]
            sizes = [134,166,160,108,113,113,117,122,200,165]
        if not transactions and "transactionTitle" in fields:
            # Only upgrade the exact shipped layout. Never reset a customized view.
            layout = dict(zip(order, zip(positions, sizes)))
            layout.update(name=(1, 134), transactionTitle=(-1, 184), company=(10, 166))
            if set(fields) != set(layout) or any(
                (f["position"], f["size"]) != layout[key] or f["isVisible"] != (key != "company")
                for key, f in fields.items()
            ):
                continue
            for key in ("name", "person", "memo", "bookName"):
                meta("""mutation($input:UpdateViewFieldInput!){
                  updateViewField(input:$input){id}}""",
                  input={"id": fields[key]["id"], "update": {"isVisible": False}})
            continue
        if set(fields) != set(order):
            continue
        targets = []
        for i, name in enumerate(order):
            field = fields[name]
            current = (field["position"], field["size"])
            default = (i, widths[i])
            desired = (positions[i], sizes[i])
            if not field["isVisible"] or current not in (default, desired):
                break
            if current != desired:
                targets.append((field, *desired))
        else:
            for field, pos, size in targets:
                meta("""mutation($input:UpdateViewFieldInput!){
                  updateViewField(input:$input){id}}""",
                  input={"id": field["id"], "update":{"position":pos, "size":size}})


def install_views(meta, pages):
    document_defaults(meta)
    views = meta("{getViews{id name universalIdentifier}}")["getViews"]
    by_id = {v["universalIdentifier"]: v["id"] for v in views}
    extra = {v["name"]: v["universalIdentifier"] for v in views
             if (v["universalIdentifier"] or "").startswith("e71916fc-742d-4a36-bd73-3")}
    specs = {**VIEWS, **{slug: (title, "ledger" + key + "s", extra[title])
                        for slug, (key, title, *_) in LISTS.items()}}
    items = [i for i in meta("""{navigationMenuItems{
        id universalIdentifier type pageLayoutId name parentId position icon color viewId isActive userWorkspaceId
    }}""")["navigationMenuItems"] if not i["userWorkspaceId"]]
    section, = [i["id"] for i in items if i["type"] == "SECTION" and i["universalIdentifier"] == APP_SECTION and i["isActive"]]
    parents = {section} | {i["id"] for i in items if i["type"] == "FOLDER" and i["parentId"] == section}
    items = [i for i in items if i["parentId"] in parents]
    routes = {}
    updates = []
    replaced = []
    for slug, (name, kind, uid) in specs.items():
        view = by_id[uid]
        routes[slug] = ["/objects/" + kind, view]
        current = next((i for i in items if i["type"] == "VIEW" and i["viewId"] == view), None)
        candidates = [i for i in items if i["type"] == "PAGE_LAYOUT"
                      and i["name"] == name and i["isActive"]
                      and (i["universalIdentifier"].startswith("20c4b8a9-72ce-4a47-b02a-")
                           or pages.get(slug) == "/page/" + i["pageLayoutId"])]
        if not candidates:
            if not current or not current["isActive"]:
                raise ValueError("Missing accounting navigation for " + name)
            continue
        page, = candidates
        props = {k: page[k] for k in ("name", "icon", "color", "parentId", "position")}
        if current:
            updates.append(dict(id=current["id"], update=dict(**props, **({} if current["isActive"] else {"isActive":True}))))
        else:
            meta("""mutation($input:CreateNavigationMenuItemInput!){
                createNavigationMenuItem(input:$input){id}}""",
                input=dict(type="VIEW", viewId=view, **props))
        if page["universalIdentifier"].startswith("20c4b8a9-72ce-4a47-b02a-"):
            updates.append(dict(id=page["id"], update=dict(isActive=False)))
        elif slug in ("estimates-and-orders", "employees-and-time", "opening-inventory", "chart-of-accounts"):
            # Locally generated shortcuts cannot be disabled. Only replace the pin,
            # keeping its old page ID as an alias for the same native list.
            replaced.append(page["id"])
    if updates:
        meta("""mutation($inputs:[UpdateOneNavigationMenuItemInput!]!){
            updateManyNavigationMenuItems(inputs:$inputs){id}}""", inputs=updates)
    for pin in replaced:
        meta("mutation($id:UUID!){deleteNavigationMenuItem(id:$id){id}}", id=pin)
    if __package__:
        from .workflow_navigation import install_workflows
        from .book_navigation import ensure_page
    else:
        from workflow_navigation import install_workflows
        from book_navigation import ensure_page
    install_workflows(meta, routes, pages, ensure_page)
    apply_columns(meta, routes)
    organize(meta, routes)
    return routes
