"""One private loopback Twenty project per additional OwnBook workspace."""

import json
import os
import secrets
import subprocess
import re
import socket
import time
import http.client
from pathlib import Path
from datetime import datetime, timezone, timedelta
if __package__:
    from .records import OBJECTS
else:
    from records import OBJECTS

from uuid import UUID

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
EMAIL = "owner@ownbook.test"
LEGACY_EMAIL = "owner@ledgerarchive.test"


def private(path, value):
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
    ) as f:
        f.write(value)


class Business:
    def __init__(self, root):
        self.root = Path(root).resolve()
        if not re.fullmatch("[a-f0-9]{32}", self.root.name):
            raise ValueError("Invalid workspace")
        # Existing compose projects own their database volumes and login.
        brand = "ownbook" if (self.root / "ownbook").exists() else "ledgerarchive"
        self.project = brand + "-" + self.root.name
        self.port = int((self.root / "port").read_text())
        if not 18325 <= self.port < 19325:
            raise ValueError("Invalid workspace port")
        self.origin = f"http://127.0.0.1:{self.port}"
        self.access = None

    @classmethod
    def new(cls, root):
        root.mkdir(mode=0o700, parents=True)
        used = {int(p.read_text()) for p in root.parent.glob("*/port")}
        for port in range(18325, 19325):
            if port in used:
                continue
            with socket.socket() as s:
                try:
                    s.bind(("127.0.0.1", port))
                except OSError:
                    continue
            break
        else:
            raise ValueError("No available workspace ports")
        private(root / "port", str(port))
        private(root / "ownbook", "1")
        b = cls(root)
        private(
            root / "twenty.env",
            f"PG_PASSWORD={secrets.token_hex(24)}\nAPP_SECRET={secrets.token_hex(48)}\nENCRYPTION_KEY={secrets.token_hex(16)}\nLEDGER_PORT={port}\nLEDGER_RESTART=no\n",
        )
        private(root / "password", secrets.token_urlsafe(32) + "!Aa3")
        return b

    def compose(self, *args, stdin=None):
        return subprocess.run(
            [HERE / "compose", "-p", self.project, *args],
            env=dict(os.environ, LEDGER_CONFIG=str(self.root)),
            input=stdin,
            timeout=300,
            capture_output=True,
            check=True,
            text=True,
        ).stdout

    def start(self):
        self.compose("up", "-d", "--wait", "--wait-timeout", "220", "--pull", "never")

    def refresh_new_routes(self, *, publish):
        """Publish this new project's public adapter without restarting its server."""
        routes = subprocess.run(
            [HERE / "compose", "--print-routes"],
            env=dict(os.environ, LEDGER_CONFIG=str(self.root)),
            check=True, capture_output=True, text=True, timeout=15,
        ).stdout
        if not routes or not all(key in routes for key in ("window.ledgerRoutes=", "window.ledgerLists=")):
            raise ValueError("Incomplete workspace routes")
        # Same destination as compose.yaml. Keep generated content out of the
        # command line and replace the file only after a complete write.
        if publish:
            self.compose("exec", "-T", "server", "node", "-e", """
            const fs = require('node:fs');
            const dest = 'dist/front/assets/ledger-accounting-routes.js';
            const next = dest + '.next';
            fs.writeFileSync(next, fs.readFileSync(0));
            fs.renameSync(next, dest);
            """, stdin=routes)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", "/assets/ledger-accounting-routes.js")
            response = conn.getresponse()
            if response.status != 200 or response.read() != routes.encode():
                raise ValueError("Workspace routes did not refresh")
        finally:
            conn.close()

    def finish_setup(self, *, publish):
        # A normal 'up' would recreate the healthy server just because its
        # route map now contains the newly assigned view and dashboard IDs.
        self.compose("up", "-d", "--no-recreate", "--wait",
                     "--wait-timeout", "220", "--pull", "never")
        self.verify()
        try:
            self.refresh_new_routes(publish=publish)
        except (OSError, subprocess.SubprocessError, http.client.HTTPException, ValueError):
            if not publish:
                # Only initial setup owns the server exclusively. A stale
                # adapter on a running server must not interrupt other tabs.
                raise ValueError(
                    "Workspace routes need a refresh. Save your work and restart OwnBook."
                )
            self.start()
            self.verify()

    def query(self, query, endpoint="metadata", **variables):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=100)
        h = {"Content-Type": "application/json", "Origin": self.origin}
        if self.access:
            h["Authorization"] = "Bearer " + self.access
        try:
            c.request(
                "POST",
                "/" + endpoint,
                json.dumps(dict(query=query, variables=variables)),
                h,
            )
            result = json.load(c.getresponse())
            if result.get("errors"):
                raise ValueError(result["errors"][0]["message"][:200])
            return result["data"]
        finally:
            c.close()

    def login(self):
        self.access = None
        return self.query(
            """mutation($email:String!, $password:String!, $origin:String!){
            getLoginTokenFromCredentials(email:$email,password:$password,origin:$origin){
            loginToken {token}}}""",
            email=LEGACY_EMAIL if self.project.startswith("ledgerarchive-") else EMAIL,
            password=(self.root / "password").read_text(),
            origin=self.origin,
        )["getLoginTokenFromCredentials"]["loginToken"]["token"]

    def session(self, token=None):
        self.access = self.query(
            """mutation($t:String!, $o:String!){getAuthTokensFromLoginToken(loginToken:$t, origin:$o){
        tokens{accessOrWorkspaceAgnosticToken{token}}}}""",
            t=token or self.login(),
            o=self.origin,
        )["getAuthTokensFromLoginToken"]["tokens"]["accessOrWorkspaceAgnosticToken"][
            "token"
        ]

    def onboard(self, name):
        self.access = self.query(
            """mutation($e:String!,$p:String!){signUp(email:$e,password:$p,locale:"en"){
          tokens{accessOrWorkspaceAgnosticToken{token}}}}""",
            e=LEGACY_EMAIL if self.project.startswith("ledgerarchive-") else EMAIL,
            p=(self.root / "password").read_text(),
        )["signUp"]["tokens"]["accessOrWorkspaceAgnosticToken"]["token"]
        result = self.query(
            """mutation($n:String!){signUpInNewWorkspace(input:{displayName:$n}){
          loginToken{token} workspace{id}}}""",
            n=name,
        )["signUpInNewWorkspace"]
        private(self.root / "workspace", str(UUID(result["workspace"]["id"])))
        self.access = None
        self.session(result["loginToken"]["token"])
        self.query("mutation{activateWorkspace(data:{}){id}}")

    def wait_for_schema(self):
        # Applying another metadata change before deferred operations finish
        # makes Twenty reject the extension. Check only this new project's DB.
        until = time.monotonic() + 100
        while time.monotonic() < until:
            count = self.compose(
                "exec",
                "-T",
                "db",
                "psql",
                "-U",
                "postgres",
                "-d",
                "default",
                "-Atc",
                'SELECT count(*) FROM core."deferredWorkspaceMigrationAction"',
            ).strip()
            if count == "0":
                return
            time.sleep(2)
        raise ValueError("OwnBook is still initializing the workspace schema")

    def install(self):
        self.compose(
            "exec",
            "-T",
            "server",
            "node",
            "dist/command/command",
            "feature-flag:update",
            "-w",
            str(UUID((self.root / "workspace").read_text())),
            "-f",
            "IS_CUSTOMIZABLE_SIDEBAR_ENABLED",
            "--value",
            "true",
        )
        self.compose("start", "worker")
        self.wait_for_schema()
        self.apply_extension()

    def apply_extension(self):
        self.session()

        def cli(*args, token=None):
            return subprocess.run(
                [HERE / "cli", *args],
                env=dict(os.environ, LEDGER_CLI_HOME=str(self.root / "cli")),
                input=token,
                capture_output=True,
                check=True,
                text=True,
                timeout=180,
            )

        cli(
            "auth",
            "login",
            "--url",
            self.origin,
            "--name",
            "business",
            "--use",
            "--with-token",
            token=self.access,
        )
        try:
            for attempt in range(8):
                try:
                    cli(
                        "app", "apply", "--remote", "business", "--create", "--no-prune"
                    )
                    break
                except subprocess.CalledProcessError as e:
                    if attempt == 7 or not any(
                        msg in (e.stdout + e.stderr).lower()
                        for msg in (
                            "conflict",
                            "data model change",
                            "in the background",
                            "migration",
                            "try again",
                        )
                    ):
                        raise
                    time.sleep(5)
        finally:
            cli("auth", "logout", "--remote", "business")

    def profile(self):
        user = self.query("{currentUser{onboardingStatus workspaceMember{id}}}")[
            "currentUser"
        ]
        if user["onboardingStatus"] == "SYNC_EMAIL":
            self.query(
                "mutation{skipSyncEmailOnboardingStep(isAutoSkipped:true){success}}"
            )
        if (
            self.query("{currentUser{onboardingStatus}}")["currentUser"][
                "onboardingStatus"
            ]
            == "PROFILE_CREATION"
        ):
            self.query(
                "mutation($i:UpdateWorkspaceMemberSettingsInput!){updateWorkspaceMemberSettings(input:$i)}",
                i={
                    "workspaceMemberId": user["workspaceMember"]["id"],
                    "update": {
                        "name": {"firstName": "Local", "lastName": "Owner"},
                        "colorScheme": "System",
                    },
                },
            )
        if (
            self.query("{currentUser{onboardingStatus}}")["currentUser"][
                "onboardingStatus"
            ]
            == "INVITE_TEAM"
        ):
            # The same Skip action as Twenty. An empty recipient list sends nothing.
            self.query("mutation{sendInvitations(emails:[]){success}}")
        if (
            self.query("{currentUser{onboardingStatus}}")["currentUser"][
                "onboardingStatus"
            ]
            != "COMPLETED"
        ):
            raise ValueError("Local workspace setup incomplete")

    def routes(self):
        from .dashboard import install_layout
        from .book_navigation import install

        install_layout(
            self.query,
            lambda q, **v: self.query(q, "graphql", **v),
            self.root / "accounting-home.json",
        )
        layouts = {
            x["universalIdentifier"]: str(UUID(x["id"]))
            for x in self.query("{getPageLayouts{id universalIdentifier}}")[
                "getPageLayouts"
            ]
        }
        views = {
            x["universalIdentifier"]: str(UUID(x["id"]))
            for x in self.query("{getViews{id universalIdentifier}}")["getViews"]
        }
        pages = {
            "legacy-overview": "/page/"
            + layouts["00dde811-6065-4231-8eb4-18223ca0b60a"]
        }
        for num, slug in enumerate(
            [
                "invoices",
                "bills",
                "sales-and-expenses",
                None,
                "chart-of-accounts",
                "bank-transactions",
                "reconcile",
                "recurring",
                "reports",
                "planning",
                "portfolio",
                "import-data",
            ],
            1,
        ):
            if slug:
                pages[slug] = (
                    "/page/"
                    + layouts["bc18dbf3-a61a-4697-a303-" + str(100000000000 + num)]
                )
        from .list_navigation import install_views
        pages.update(install(self.query))
        private(self.root / 'record-lists.json', json.dumps(install_views(self.query, pages)))
        view_ids = {
            "invoices/saved-view": views["f73d99c3-f6ed-5460-89ee-3a1080299040"],
            "bills/saved-view": views["b9861cb3-102b-5c94-85f9-729f2906f2e3"],
            "chart-of-accounts/saved-view": views[
                "7ffdad4d-21c3-52b7-bc26-411d7bbe1595"
            ],
            "transactions": views["33848915-d5bd-5426-a806-f6d6eaf25066"],
        }
        private(
            self.root / "routes.json", json.dumps(dict(pages=pages, views=view_ids))
        )

    def roles(self):
        objects = {
            e["node"]["nameSingular"]: e["node"]["id"]
            for e in self.query(
                "{objects(paging:{first:250}){edges{node{id nameSingular}}}}"
            )["objects"]["edges"]
        }
        for filename, label, kinds in [
            ("twenty.key", "Accounting lookup", ["company", "person", "opportunity"]),
            (
                "twenty-ledger.key",
                "Ledger publisher",
                ["company", "person", "opportunity", "transaction", "ledgerAccount"] + OBJECTS,
            ),
        ]:
            if (self.root / filename).exists():
                continue
            permissions = [
                dict(
                    objectMetadataId=objects[k],
                    canReadObjectRecords=True,
                    canUpdateObjectRecords=k.startswith("ledger") or k == "transaction",
                    canSoftDeleteObjectRecords=False,
                    canDestroyObjectRecords=False,
                )
                for k in kinds
            ]
            role = self.query(
                "mutation ($i:CreateRoleInput!) { createOneRole(createRoleInput:$i) { id } }",
                i=dict(
                    label=label,
                    icon="IconBooks",
                    canBeAssignedToApiKeys=True,
                    canBeAssignedToUsers=False,
                    canBeAssignedToAgents=False,
                    canReadAllObjectRecords=False,
                    canUpdateAllObjectRecords=False,
                    canSoftDeleteAllObjectRecords=False,
                    canDestroyAllObjectRecords=False,
                    canUpdateAllSettings=False,
                    canAccessAllTools=False,
                ),
            )["createOneRole"]["id"]
            self.query(
                "mutation ($i:UpsertObjectPermissionsInput!) { upsertObjectPermissions(upsertObjectPermissionsInput:$i) {objectMetadataId} }",
                i=dict(roleId=role, objectPermissions=permissions),
            )
            expiry = (
                (datetime.now(timezone.utc) + timedelta(days=365))
                .isoformat(timespec="milliseconds")
                .replace("+00:00", "Z")
            )
            key = self.query(
                "mutation($i:CreateApiKeyInput!) {createApiKey(input:$i){ id expiresAt }}",
                i=dict(name=label, expiresAt=expiry, roleId=role),
            )["createApiKey"]
            secret = self.query(
                "mutation($apiKeyId:UUID!, $expiresAt:String!){generateApiKeyToken(apiKeyId:$apiKeyId,expiresAt:$expiresAt){token}}",
                apiKeyId=key["id"],
                expiresAt=key["expiresAt"],
            )
            private(self.root / filename, secret["generateApiKeyToken"]["token"])

    def verify(self):
        self.session()
        if (
            self.query("{currentWorkspace{id}}")["currentWorkspace"]["id"]
            != (self.root / "workspace").read_text()
        ):
            raise ValueError("Workspace identity mismatch")

    def _read_examples(self, kind):
        # An empty migration queue can precede the record API becoming usable.
        # Only retry this read. Never replay a mutation or bypass identity checks.
        query = "{" + kind + "{edges{node{id createdBy{source}}}}}"
        # The first read can fail three times even with zero queued migrations.
        # Allow one bounded warm-up window. A healthy API never sleeps.
        delays = (1, 1, 2, 4, 8) if kind == "opportunities" else (1, 1)
        for delay in delays:
            try:
                return self.query(query, "graphql")[kind]["edges"]
            except ValueError:
                time.sleep(delay)
                self.verify()
                self.wait_for_schema()
        return self.query(query, "graphql")[kind]["edges"]

    def archive_examples(self):
        # Pinned v2.70 standard-objects-prefill-data. Only the fresh, unpublished
        # workspace is eligible. Twenty's delete mutation is a reversible soft delete.
        if (self.root / "ready").exists():
            raise ValueError("Already initialized")
        self.verify()
        # Profile setup can still be changing the data model when metadata
        # queries succeed. Wait before the first record query as well as
        # before extension installation. Never retry a failed delete blindly.
        self.wait_for_schema()
        seed = {
            "opportunities": [
                "822639e5-9bf7-40f1-8882-a11140362339",
                "fc747edc-cb00-4078-8d6b-1fab2611dae4",
                "75de302f-1044-4957-8da4-1f67ebefd52b",
                "2beb07b0-340c-41d7-be33-5aa91757f329",
                "9543adcf-ec03-44e2-9233-3c2d3ebae98a",
                "9457f8e9-16ae-43b9-92ee-cbd21f3dded5",
            ],
            "people": [
                "a2e78a5e-338b-46df-8811-fa08c7d19d35",
                "93c72d2e-e65c-44c4-99ad-f87f50349dcf",
                "edf6d445-13a7-4373-9a47-8f89e8c0a877",
                "b1e26fa6-c757-4c88-abfa-4b11f5cf3acf",
                "7a93d1e5-3f74-4945-8a65-d7f996083f72",
            ],
            "companies": [
                "c776ee49-f608-4a77-8cc8-6fe96ae1e43f",
                "f45ee421-8a3e-4aa5-a1cf-7207cc6754e1",
                "1f70157c-4ea5-4d81-bc49-e1401abfbb94",
                "9d5bcf43-7d38-4e88-82cb-d6d4ce638bf0",
                "06290608-8bf0-4806-99ae-a715a6a93fad",
            ],
        }
        for kind, ids in seed.items():
            rows = self._read_examples(kind)
            selected = [
                r["node"]["id"]
                for r in rows
                if r["node"]["id"] in ids
                and r["node"]["createdBy"]["source"] == "SYSTEM"
            ]
            if selected:
                self.query(
                    "mutation($ids:[UUID!]!){delete"
                    + kind.capitalize()
                    + "(filter:{id:{in:$ids}}){id}}",
                    "graphql",
                    ids=selected,
                )
