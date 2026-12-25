"""Book-specific native Twenty views for everyday sales and purchasing tasks."""

from uuid import uuid5, UUID

if __package__:
    from .app_menu import APP_SECTION
    from .workspace_config import CONFIG
else:
    from app_menu import APP_SECTION
    from workspace_config import CONFIG


# Use the ID of the existing view as a workspace-specific namespace. Never
# claim a user-created view by its name or overwrite its filters on reinstall.
GROUPS = tuple(
    (item["name"], item["icon"], item["color"], tuple(item["slugs"]))
    for item in CONFIG["folders"].values() if item.get("workflows")
)
FILTERED = {item["slug"]: (item["title"], item["icon"], item["kind"]) for item in CONFIG["workflows"]}
WORKSHEETS = {slug: (item["title"], item["icon"]) for slug, item in CONFIG["worksheets"].items()}


def pin_import(meta, view_id):
    """Move the installed import view only. Preserve personal pins and saved filters."""
    items = [
        i for i in meta("""{navigationMenuItems{
            id universalIdentifier type parentId name viewId position userWorkspaceId isActive
        }}""")["navigationMenuItems"]
        if i["isActive"] and not i["userWorkspaceId"]
    ]
    section, = (i["id"] for i in items if i["type"] == "SECTION" and i["universalIdentifier"] == APP_SECTION)
    parents = {section} | {
        i["id"] for i in items if i["type"] == "FOLDER" and i["parentId"] == section
    }
    pin, = (i for i in items if i["type"] == "VIEW" and i["viewId"] == view_id
            and i["parentId"] in parents)
    if pin["parentId"] == section:
        return False
    meta(
        """mutation($inputs:[UpdateOneNavigationMenuItemInput!]!){
          updateManyNavigationMenuItems(inputs:$inputs){id}}""",
        inputs=[dict(id=pin["id"], update=dict(parentId=section, position=0.15))],
    )
    return True


def install_workflows(meta, routes, pages, ensure_page):
    views = {
        v["id"]: v
        for v in meta("""{getViews{id objectMetadataId
        viewFields{fieldMetadataId} viewFilters{fieldMetadataId operand value}}}""")[
            "getViews"
        ]
    }
    objects = {
        o["node"]["id"]: {f["name"]: f["id"] for f in o["node"]["fieldsList"]}
        for o in meta(
            "{objects(paging:{first:250}){edges{node{id fieldsList{id name}}}}}"
        )["objects"]["edges"]
    }
    pinned = {
        item["viewId"]
        for item in meta("{navigationMenuItems{viewId}}")["navigationMenuItems"]
    }
    for pos, workflow in enumerate(CONFIG["workflows"], 10):
        slug = workflow["slug"]
        title, icon, kind = FILTERED[slug]
        source = workflow["source"]
        path, base = routes["estimates-and-orders" if source else "sales-and-expenses"]
        uid = str(uuid5(UUID(base), "ledgerarchive/view/" + slug))
        obj = views[base]["objectMetadataId"]
        fields = objects[obj]
        view = views.get(uid)
        if not view:
            view = meta(
                """mutation($input:CreateViewInput!){createView(input:$input){
               id objectMetadataId viewFields{fieldMetadataId} viewFilters{fieldMetadataId operand value}}}""",
                input=dict(
                    id=uid,
                    name=title,
                    icon=icon,
                    objectMetadataId=obj,
                    type="TABLE",
                    position=pos,
                    openRecordIn="SIDE_PANEL",
                    isPrivate=False,
                ),
            )["createView"]
        if view["id"] != uid or view["objectMetadataId"] != obj:
            raise ValueError("Unexpected view identity for " + slug)
        # Install the required type filter last. Until then the unpinned view
        # can be resumed after any interrupted field creation.
        if not view["viewFilters"] and uid not in pinned:
            columns = (
                [
                    ("name", 190),
                    ("partyName", 180),
                    ("entryDay", 125),
                    ("amount", 130),
                    ("recordState", 140),
                ]
                if source
                else [
                    ("transactionTitle", 190),
                    ("entryDay", 125),
                    ("amount", 130),
                    ("company", 160),
                    ("person", 145),
                    ("memo", 190),
                    ("name", 135),
                ]
            )
            known = {f["fieldMetadataId"] for f in view["viewFields"]}
            for i, (name, width) in enumerate(columns):
                if fields[name] not in known:
                    meta(
                        """mutation($input:CreateViewFieldInput!){
                        createViewField(input:$input){id}}""",
                        input=dict(
                            fieldMetadataId=fields[name],
                            viewId=uid,
                            size=width,
                            position=i,
                            isVisible=source or name != "name",
                        ),
                    )
            meta(
                """mutation($input:CreateViewFilterInput!){
                createViewFilter(input:$input){id}}""",
                input=dict(
                    viewId=uid,
                    fieldMetadataId=fields["entryKind"],
                    operand="IS",
                    value=kind,
                ),
            )
        routes[slug] = [path, uid]

    layouts = {
        x["name"]: x["id"]
        for x in meta("{getPageLayouts{id type name}}")["getPageLayouts"]
        if x["type"] == "STANDALONE_PAGE"
    }
    for slug, (title, _) in WORKSHEETS.items():
        pages[slug] = "/page/" + ensure_page(meta, layouts, title, slug)
    items = [
        i
        for i in meta("""{navigationMenuItems{id universalIdentifier name type parentId position isActive
        viewId pageLayoutId userWorkspaceId}}""")["navigationMenuItems"]
        if i["isActive"] and not i["userWorkspaceId"]
    ]
    (section,) = [
        i["id"] for i in items if i["type"] == "SECTION" and i["universalIdentifier"] == APP_SECTION
    ]
    parents = {section} | {
        i["id"] for i in items if i["parentId"] == section and i["type"] == "FOLDER"
    }

    def create(**data):
        return meta(
            """mutation($input:CreateNavigationMenuItemInput!){
            createNavigationMenuItem(input:$input){id}}""",
            input=data,
        )["createNavigationMenuItem"]["id"]

    pin_import(meta, routes["import-data"][1])
    changes = []
    for name, icon, color, slugs in GROUPS:
        folder = next(
            (
                i["id"]
                for i in items
                if i["parentId"] == section
                and i["type"] == "FOLDER"
                and i["name"] == name
            ),
            None,
        )
        position = next(f["position"] for f in CONFIG["folders"].values() if f["name"] == name)
        if not folder and name == "Alpha mode":
            # Reuse only the old app folder containing our own stock worksheet.
            counts = pages["inventory-counts"].split("/")[-1]
            folder = next(
                (
                    i["id"]
                    for i in items
                    if i["parentId"] == section
                    and i["type"] == "FOLDER"
                    and i["name"] == "Inventory"
                    and any(
                        c["parentId"] == i["id"] and c["pageLayoutId"] == counts
                        for c in items
                    )
                ),
                None,
            )
            if folder:
                changes.append(
                    dict(
                        id=folder,
                        update=dict(
                            name=name, icon=icon, color=color, position=position
                        ),
                    )
                )
        if not folder:
            folder = create(
                name=name,
                parentId=section,
                type="FOLDER",
                position=position,
                icon=icon,
                color=color,
            )
        for order, slug in enumerate(slugs):
            field, uid = (
                ("viewId", routes[slug][1])
                if slug in routes
                else ("pageLayoutId", pages[slug].split("/")[-1])
            )
            child = next(
                (i for i in items if i[field] == uid and i["parentId"] in parents), None
            )
            if child:
                if child["parentId"] != folder or child["position"] != order:
                    changes.append(
                        dict(
                            id=child["id"], update=dict(parentId=folder, position=order)
                        )
                    )
            else:
                if slug not in FILTERED and slug not in WORKSHEETS:
                    raise ValueError("Missing native accounting shortcut for " + slug)
                title, glyph, *_ = FILTERED.get(slug) or WORKSHEETS[slug]
                create(
                    name=title,
                    icon=glyph,
                    color=color,
                    parentId=folder,
                    position=order,
                    type="VIEW" if field == "viewId" else "PAGE_LAYOUT",
                    **{field: uid},
                )
    if changes:
        meta(
            """mutation($inputs:[UpdateOneNavigationMenuItemInput!]!){
            updateManyNavigationMenuItems(inputs:$inputs){id}}""",
            inputs=changes,
        )
