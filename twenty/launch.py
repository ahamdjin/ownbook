"""Single-use local handoff from the owner's Mac launcher to Twenty."""

import http.client
import json
import os
import secrets
import stat
import subprocess
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlencode

if __package__:
    from .workspace_config import CONFIG, TWENTY_ORIGIN as ORIGIN, TWENTY_PORT
else:
    from workspace_config import CONFIG, TWENTY_ORIGIN as ORIGIN, TWENTY_PORT

DATA = Path(__file__).resolve().parents[1] / "data"
ACCOUNTING = ORIGIN + CONFIG["legacyOverview"]
home = DATA / "accounting-home.json"
if home.exists():
    import uuid
    ACCOUNTING = ORIGIN + "/object/dashboard/" + str(uuid.UUID(json.loads(home.read_text())["id"]))
SIGN_IN = """mutation Login($email:String!, $password:String!, $origin:String!) {
  getLoginTokenFromCredentials(email:$email,password:$password,origin:$origin) {
    loginToken { token }
  }
}"""


def mutation(query, **variables):
    conn = http.client.HTTPConnection("127.0.0.1", TWENTY_PORT, timeout=8)
    try:
        body = json.dumps({"query": query, "variables": dict(variables, origin=ORIGIN)})
        conn.request(
            "POST",
            "/metadata",
            body,
            {
                "Content-Type": "application/json",
                "Origin": ORIGIN,
                "x-twenty-session-cookie": "1",
            },
        )
        response = conn.getresponse()
        result = json.load(response)
        if response.status != 200 or result.get("errors"):
            raise ValueError("Local sign-in unavailable")
        return result["data"]
    finally:
        conn.close()


def sign_in_url():
    with (DATA / "twenty-login.txt").open() as f:
        st = os.fstat(f.fileno())
        if (
            st.st_uid != os.getuid()
            or st.st_mode & 0o077
            or not stat.S_ISREG(st.st_mode)
        ):
            raise ValueError("Private credentials required")
        origin, email, password = f.read().splitlines()
    if origin != ORIGIN or email not in {"owner@ownbook.test", "owner@ledgerarchive.test"}:
        raise ValueError("Only the local demo workspace is configured")
    data = mutation(SIGN_IN, email=email, password=password)
    token = data["getLoginTokenFromCredentials"]["loginToken"]["token"]
    if not token:
        raise ValueError("No sign-in token")
    return (
        ORIGIN
        + "/verify?"
        + urlencode(
            {"loginToken": token, "returnToPath": ACCOUNTING.removeprefix(ORIGIN)}
        )
    )


class Handoff(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if (
            self.headers.get("Host") != self.server.authority
            or self.headers.get("Sec-Fetch-Site", "none") != "none"
            or self.headers.get("Sec-Fetch-Dest", "document") != "document"
            or self.headers.get("Referer")
            or not secrets.compare_digest(
                self.path.encode(), self.server.route.encode()
            )
            or time.monotonic() >= self.server.deadline
        ):
            self.send_error(404)
            return
        self.server.used = True
        try:
            destination = sign_in_url()
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            print("Automatic sign-in unavailable. Opening OwnBook normally.", flush=True)
            destination = ACCOUNTING
        self.send_response(303)
        self.send_header("Location", destination)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", "0")
        self.end_headers()


def launch(open_url):
    if not (DATA / "twenty-auto-open").is_file():
        open_url(ACCOUNTING)
        return
    with HTTPServer(("127.0.0.1", 0), Handoff) as server:
        server.route = "/open/" + secrets.token_urlsafe(32)
        server.authority = "127.0.0.1:" + str(server.server_port)
        server.used = False
        server.timeout = 1
        server.deadline = time.monotonic() + 45
        open_url("http://" + server.authority + server.route)
        while not server.used and time.monotonic() < server.deadline:
            server.handle_request()


if __name__ == "__main__":
    launch(lambda url: subprocess.run(["/usr/bin/open", url], check=True))
