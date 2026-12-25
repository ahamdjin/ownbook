"""Migrate the original sidebar of the configured local OwnBook demo."""
from urllib.parse import parse_qs, urlparse

from dashboard import query
from launch import ORIGIN, sign_in_url

if __package__:
    from .app_menu import APP_SECTION
else:
    from app_menu import APP_SECTION


# Same workspace-specific layout as accounting-routes.js. Never change the
# target of an existing Twenty VIEW or remove its saved filters.
CHART_LAYOUT = "1ba8b949-aa56-4845-8906-c8683d60aa37"
COLORS = {
    "Sales & expenses": "blue",
    "Invoices": "green",
    "Bills": "orange",
    "Chart of accounts": "purple",
    "Bank transactions": "turquoise",
    "Reconcile": "pink",
    "Reports": "blue",
    "Import data": "orange",
}


def admin():
    login = parse_qs(urlparse(sign_in_url()).query)["loginToken"][0]
    auth = query(
        "metadata",
        """mutation($loginToken:String!,$origin:String!){
          getAuthTokensFromLoginToken(loginToken:$loginToken,origin:$origin){
            tokens{accessOrWorkspaceAgnosticToken{token}}}}""",
        loginToken=login,
        origin=ORIGIN,
    )
    tokens = auth["getAuthTokensFromLoginToken"]["tokens"]
    access = tokens["accessOrWorkspaceAgnosticToken"]["token"]
    return lambda q, endpoint="metadata", **args: query(endpoint, q, access, **args)


def apply():
    meta = admin()

    def items():
        result = meta("""{navigationMenuItems{
          id universalIdentifier type name parentId pageLayoutId color position isActive
        }}""")
        return result["navigationMenuItems"]

    nav = items()
    sections = {x["name"]: x for x in nav if x["type"] == "SECTION"}
    section, = [x for x in nav if x["universalIdentifier"] == APP_SECTION]
    workspace = sections["Workspace"]
    chart = meta(
        "query($id:String!){getPageLayout(id:$id){name}}", id=CHART_LAYOUT
    )["getPageLayout"]
    if chart["name"] == "Manage accounts":
        meta(
            '''mutation($id:String!){updatePageLayout(id:$id,
            input:{name:"Chart of accounts"}){name}}''',
            id=CHART_LAYOUT,
        )

    def is_chart(item):
        return item["pageLayoutId"] == CHART_LAYOUT and item["parentId"] == section["id"]

    if not any(map(is_chart, nav)):
        meta(
            """mutation($input:CreateNavigationMenuItemInput!){
              createNavigationMenuItem(input:$input){id name}}""",
            input=dict(
                type="PAGE_LAYOUT", name="Chart of accounts", pageLayoutId=CHART_LAYOUT,
                parentId=section["id"], position=5, icon="IconListTree", color="purple",
            ),
        )
        nav = items()
    if not any(is_chart(x) and x["isActive"] for x in nav):
        raise ValueError("The selected-book chart is inactive. Retaining the original view.")

    changes = []

    def change(item, **values):
        diff = {k: v for k, v in values.items() if item[k] != v}
        if diff:
            changes.append({"id": item["id"], "update": diff})

    if section["position"] >= workspace["position"]:
        change(section, position=workspace["position"] - 0.5)
    for item in nav:
        if item["parentId"] != section["id"]:
            continue
        if item["name"] == "Chart of accounts" and item["type"] == "VIEW":
            change(item, isActive=False)
        if item["type"] == "PAGE_LAYOUT" and item["name"] in COLORS:
            change(item, color=COLORS[item["name"]])
    if changes:
        meta(
            """mutation($inputs:[UpdateOneNavigationMenuItemInput!]!){
              updateManyNavigationMenuItems(inputs:$inputs){name color position}}""",
            inputs=changes,
        )
    print(f"Accounting navigation ready. Updated {len(changes)} sidebar items.")


if __name__ == "__main__":
    apply()
