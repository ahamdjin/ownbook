"""Organize OwnBook's installed Twenty navigation without rebuilding saved views."""

if __package__:
    from .workspace_config import CONFIG
else:
    from workspace_config import CONFIG

APP_SECTION = CONFIG["sectionId"]
# Keys are previous names so upgrades reuse the original folders.
FOLDERS = {
    old: (item["name"], item["icon"], item["color"], item["position"])
    for old, item in CONFIG["folders"].items()
}
# Standard Twenty object pins. Leave personal pins and custom folders untouched.
CONTACTS = (
    "20202020-b001-4b01-8b01-c0aba11c0001",
    "20202020-b005-4b05-8b05-c0aba11c0005",
    "20202020-b004-4b04-8b04-c0aba11c0004",
)


def organize(meta, routes, preview=False):
    rows = [x for x in meta("""{navigationMenuItems{
      id universalIdentifier type parentId name position viewId icon color isActive userWorkspaceId
    }}""")["navigationMenuItems"] if x["isActive"] and not x["userWorkspaceId"]]
    section, = [x for x in rows if x["universalIdentifier"] == APP_SECTION]
    root = section["id"]
    changes = []

    def update(row, **props):
        delta = {k: v for k, v in props.items() if row[k] != v}
        if delta:
            changes.append(dict(id=row["id"], update=delta))

    update(section, name="All apps")
    folders = {}
    for old, (name, icon, color, pos) in FOLDERS.items():
        folder, = [x for x in rows if x["parentId"] == root and x["type"] == "FOLDER"
                   and x["name"] in (old, name)]
        update(folder, name=name, position=pos, icon=icon, color=color)
        folders[name] = folder["id"]
    parents = {root, *folders.values()}
    # Workflow folders also own worksheets. Their installer positions both types.
    groups = {None: CONFIG["rootSlugs"]}
    groups.update({item["name"]: item["slugs"] for item in CONFIG["folders"].values()
                   if "slugs" in item and not item.get("workflows")})
    for group, slugs in groups.items():
        for order, slug in enumerate(slugs):
            item, = [x for x in rows if x["parentId"] in parents
                     and x["type"] == "VIEW" and x["viewId"] == routes[slug][1]]
            update(item, parentId=folders[group] if group else root, position=order)
    workspace = {x["id"] for x in rows if x["type"] == "SECTION" and x["name"] == "Workspace"}
    for item in rows:
        uid = item["universalIdentifier"]
        if item["type"] == "OBJECT" and uid in CONTACTS and item["parentId"] in workspace:
            update(item, parentId=folders["Customer Hub"], position=CONTACTS.index(uid))
    if changes and not preview:
        meta("""mutation($inputs:[UpdateOneNavigationMenuItemInput!]!){
            updateManyNavigationMenuItems(inputs:$inputs){id}}""", inputs=changes)
    return changes
