"""Local macOS credentials for an explicitly linked Intuit sandbox."""

import base64
import json
import subprocess
import sys

from migration import require

SERVICE = "ai.ledgerarchive.qbo.sandbox"
SECURITY = "/usr/bin/security"


class SandboxKeychain:
    def __init__(self, account):
        self.account = account

    def credentials(self):
        result = subprocess.run(
            [
                SECURITY,
                "find-generic-password",
                "-s",
                SERVICE,
                "-a",
                self.account,
                "-w",
            ],
            capture_output=True,
            timeout=30,
        )
        require(
            result.returncode == 0, "Unlock the QuickBooks sandbox item in Keychain."
        )
        values = json.loads(base64.b64decode(result.stdout.strip(), validate=True))
        require(
            all(
                isinstance(values.get(k), str) and values[k]
                for k in (
                    "QBO_REALM_ID",
                    "QBO_CLIENT_ID",
                    "QBO_CLIENT_SECRET",
                    "QBO_REFRESH_TOKEN",
                )
            )
            and values["QBO_REALM_ID"].isascii()
            and values["QBO_REALM_ID"].isdigit(),
            "Incomplete QuickBooks sandbox credentials.",
        )
        return values

    def load(self):
        return self.credentials()["QBO_REFRESH_TOKEN"]

    def save(self, token):
        # Use stdin so that rotated credentials never appear in process arguments.
        values = self.credentials()
        values["QBO_REFRESH_TOKEN"] = token
        payload = base64.b64encode(json.dumps(values).encode()).decode()
        command = (
            f'add-generic-password -U -s {SERVICE} -a "{self.account}" -w {payload}\n'
        )
        result = subprocess.run(
            [SECURITY, "-i"], input=command, text=True, capture_output=True, timeout=30
        )
        require(
            result.returncode == 0 and self.load() == token,
            "Could not update the sandbox refresh token in Keychain.",
        )


def local_store(config):
    if sys.platform != "darwin" or not config.is_file():
        return None
    import re

    account = config.read_text().strip()
    require(
        re.fullmatch(r"[A-Za-z0-9 _.-]{1,100}", account),
        "Invalid sandbox account name.",
    )
    return SandboxKeychain(account)
