"""Install the editable Accounting dashboard once in the local demo workspace.

Uses a one-time owner session. Never replace a customized dashboard on relaunch.
"""

import http.client
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import uuid5, NAMESPACE_URL

if __package__:
    from .workspace_config import BOOK_ORIGIN, TWENTY_PORT
    from .app_menu import APP_SECTION
else:
    from workspace_config import BOOK_ORIGIN, TWENTY_PORT
    from app_menu import APP_SECTION


if __package__:
    from .launch import sign_in_url, ORIGIN
else:
    from launch import sign_in_url, ORIGIN


def query(endpoint, document, token=None, **variables):
    client = http.client.HTTPConnection("127.0.0.1", TWENTY_PORT, timeout=18)
    headers = {"Content-Type": "application/json", "Origin": ORIGIN}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        client.request(
            "POST",
            "/" + endpoint,
            json.dumps({"query": document, "variables": variables}),
            headers,
        )
        response = json.load(client.getresponse())
        if response.get("errors"):
            raise ValueError(response["errors"][0]["message"][:280])
        return response["data"]
    finally:
        client.close()


def install():
    login = parse_qs(urlparse(sign_in_url()).query)["loginToken"][0]
    auth = query(
        "metadata",
        """mutation($loginToken:String!,$origin:String!){
      getAuthTokensFromLoginToken(loginToken:$loginToken,origin:$origin){
        tokens{accessOrWorkspaceAgnosticToken{token}}}}""",
        loginToken=login,
        origin=ORIGIN,
    )
    access = auth["getAuthTokensFromLoginToken"]["tokens"][
        "accessOrWorkspaceAgnosticToken"
    ]["token"]

    def meta(q, **v):
        return query("metadata", q, access, **v)

    def core(q, **v):
        return query("graphql", q, access, **v)

    config = Path(__file__).resolve().parents[1] / "data/accounting-home.json"
    return install_layout(meta, core, config)


def install_layout(meta, core, config):
    uid = str(uuid5(NAMESPACE_URL, "https://ledgerarchive.test/accounting/dashboard"))
    nav = meta(
        "{navigationMenuItems{id universalIdentifier type name parentId pageLayoutId targetRecordId}}"
    )["navigationMenuItems"]
    (section,) = [
        e["id"] for e in nav if e["universalIdentifier"] == APP_SECTION and e["type"] == "SECTION"
    ]
    objects = meta("{objects(paging:{first:200}){edges{node{id nameSingular}}}}")[
        "objects"
    ]["edges"]
    (dashboard,) = [
        n["node"]["id"] for n in objects if n["node"]["nameSingular"] == "dashboard"
    ]
    result = core(
        "query($id:UUID!){dashboards(filter:{id:{eq:$id}}){edges{node{id title pageLayoutId}}}}",
        id=uid,
    )
    rows = result["dashboards"]["edges"]
    if not rows:
        home = core(
            "mutation($data:DashboardCreateInput!){createDashboard(data:$data){id title pageLayoutId}}",
            data={"id": uid, "title": "Business overview"},
        )["createDashboard"]
    else:
        home = rows[0]["node"]
    print(home)
    if not config.exists():
        layout = meta(
            "query($id:String!){getPageLayout(id:$id){tabs{id title widgets{title type}}}}",
            id=home["pageLayoutId"],
        )["getPageLayout"]
        (tab,) = layout["tabs"]
        if tab["title"] != "Overview":
            meta(
                'mutation($id:String!){updatePageLayoutTab(id:$id,input:{title:"Overview",layoutMode:GRID}){id}}',
                id=tab["id"],
            )
        for slug, name, row, col, width, height in [
            ("summary", "Business summary", 0, 0, 12, 3),
            ("cash", "Cash flow", 3, 0, 7, 5),
            ("due", "Upcoming payments", 3, 7, 5, 5),
            ("recent", "Recent transactions", 8, 0, 12, 5),
        ]:
            if any(w["title"] == name for w in tab["widgets"]):
                continue
            widget = dict(
                pageLayoutTabId=tab["id"],
                title=name,
                type="IFRAME",
                position=dict(
                    layoutMode="GRID",
                    row=row,
                    column=col,
                    rowSpan=height,
                    columnSpan=width,
                ),
                configuration=dict(
                    configurationType="IFRAME",
                    url=BOOK_ORIGIN + "/twenty/overview?widget=" + slug,
                ),
            )
            print(
                meta(
                    "mutation($input:CreatePageLayoutWidgetInput!){createPageLayoutWidget(input:$input){id title}}",
                    input=widget,
                )
            )
    if not any(x["targetRecordId"] == uid and x["parentId"] == section for x in nav):
        print(
            meta(
                "mutation($input:CreateNavigationMenuItemInput!){createNavigationMenuItem(input:$input){id name}}",
                input=dict(
                    type="RECORD",
                    targetObjectMetadataId=dashboard,
                    targetRecordId=uid,
                    parentId=section,
                    icon="IconLayoutDashboard",
                    name="Business overview",
                    position=0.1,
                    color="gray",
                ),
            )
        )
    config.write_text(json.dumps(home))


if __name__ == "__main__":
    install()
