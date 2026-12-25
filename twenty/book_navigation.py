"""Install native Twenty sidebar folders and imported-record destinations."""
from uuid import UUID

if __package__:
    from .workspace_config import BOOK_ORIGIN, CONFIG
    from .app_menu import APP_SECTION, FOLDERS
else:
    from workspace_config import BOOK_ORIGIN, CONFIG
    from app_menu import APP_SECTION, FOLDERS


GROUPS = (
    ("Transactions", "IconArrowsExchange", "blue",
     ("Sales & expenses", "Invoices", "Bills", "Recurring")),
    ("Banking", "IconBuildingBank", "turquoise",
     ("Bank transactions", "Reconcile", "Chart of accounts")),
    ("Reports & planning", "IconReportAnalytics", "purple",
     ("Reports", "Planning", "Portfolio")),
    ("Imported records", "IconArchive", "orange",
     ("Estimates & orders", "Employees & time", "Opening inventory")),
)
EXTRA = {
    item["title"]: (slug, item["icon"], item["color"])
    for slug, item in CONFIG["importedViews"].items()
}


def ensure_page(meta, layouts, name, slug):
    url = BOOK_ORIGIN + "/twenty/transactions?view=" + slug
    layout = layouts.get(name)
    if not layout:
        layout = meta("""mutation($input:CreatePageLayoutInput!){
            createPageLayout(input:$input){id}}""",
            input=dict(name=name, type="STANDALONE_PAGE"))["createPageLayout"]["id"]
    tabs = meta("""query($id:String!){getPageLayout(id:$id){tabs{id widgets{
        configuration{... on IframeConfiguration{url}}}}}}""", id=layout)["getPageLayout"]["tabs"]
    if not tabs:
        tab = meta("""mutation($input:CreatePageLayoutTabInput!){
            createPageLayoutTab(input:$input){id}}""",
            input=dict(title=name, position=0, pageLayoutId=layout,
                       layoutMode="VERTICAL_LIST"))["createPageLayoutTab"]
    else:
        tab, = tabs
    if tab.get("widgets"):
        widget, = tab["widgets"]
        if widget["configuration"].get("url") != url:
            raise ValueError("Existing layout has different content: " + name)
    else:
        meta("""mutation($input:CreatePageLayoutWidgetInput!){
            createPageLayoutWidget(input:$input){id}}""",
            input=dict(pageLayoutTabId=tab["id"], title=" ", type="IFRAME",
                       position=dict(layoutMode="VERTICAL_LIST", index=0,
                                     heightBehavior="TAB_VIEWPORT"),
                       configuration=dict(configurationType="IFRAME", url=url)))
    return str(UUID(layout))


def install(meta):
    nav = [x for x in meta("""{navigationMenuItems{
        id universalIdentifier type name parentId pageLayoutId isActive userWorkspaceId
    }}""")["navigationMenuItems"] if x["isActive"] and not x["userWorkspaceId"]]
    section, = [x["id"] for x in nav if x["type"] == "SECTION" and x["universalIdentifier"] == APP_SECTION]
    layouts = {x["name"]: x["id"] for x in meta("{getPageLayouts{id type name}}")["getPageLayouts"]
               if x["type"] == "STANDALONE_PAGE"}
    pages = {slug: "/page/" + ensure_page(meta, layouts, name, slug)
             for name, (slug, _, _) in EXTRA.items()}

    def create(**fields):
        return meta("""mutation($input:CreateNavigationMenuItemInput!){
          createNavigationMenuItem(input:$input){id}}""", input=fields)["createNavigationMenuItem"]["id"]

    folders = {f["id"] for f in nav if f["parentId"] == section and f["type"] == "FOLDER"}
    changes = []
    for order, (group, icon, color, names) in enumerate(GROUPS, 1):
        folder = next((x["id"] for x in nav if x["type"] == "FOLDER" and
                       x["parentId"] == section and x["name"] in (group, FOLDERS[group][0])), None)
        if not folder:
            folder = create(type="FOLDER", name=group, icon=icon, color=color,
                            parentId=section, position=order)
        for index, name in enumerate(names):
            if name in EXTRA:
                slug, glyph, shade = EXTRA[name]
                page_id = pages[slug].split("/")[-1]
                if not any(x["pageLayoutId"] == page_id or (x["type"] == "VIEW" and x["name"] == name and x["parentId"] in folders) for x in nav):
                    create(type="PAGE_LAYOUT", pageLayoutId=page_id, name=name,
                           parentId=folder, icon=glyph, color=shade, position=index)
            else:
                for item in nav:
                    if (item["type"] == "PAGE_LAYOUT" and item["parentId"] == section
                            and item["name"] == name):
                        changes.append(dict(id=item["id"], update=dict(parentId=folder, position=index)))
    if changes:
        meta("""mutation($inputs:[UpdateOneNavigationMenuItemInput!]!){
            updateManyNavigationMenuItems(inputs:$inputs){id}}""", inputs=changes)
    return pages


def upgrade():
    """Upgrade one existing local workspace without changing its SDK route map."""
    from argparse import ArgumentParser
    from pathlib import Path
    import json

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("workspace", help="primary or a local business ID")
    key = parser.parse_args().workspace
    root = Path(__file__).resolve().parents[1] / "data"
    if key == "primary":
        from accounting_navigation import admin
        query = admin()
    else:
        from business import Business
        root = root / "businesses" / UUID(key).hex
        business = Business(root)
        business.session()
        query = business.query

    from accounting_workflows import migrate_transactions, publisher_permissions
    from list_navigation import install_views
    publisher_permissions(query)
    migrate_transactions(query)
    pages = install(query)
    (root / "record-lists.json").write_text(json.dumps(install_views(query, pages)))
    (root / "extra-pages.json").write_text(json.dumps(pages))
    print("Folders ready. Reload the local OwnBook server to activate the page URLs.")


if __name__ == "__main__":
    upgrade()
