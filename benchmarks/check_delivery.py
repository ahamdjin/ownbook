"""Exercise Gmail, Stripe and reminders through the real app using provider doubles."""

import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import delivery
from tests.sample_book import initialize_sample
import operations
from app import create_app

FLOW = r"""
import {chromium} from "playwright-core";
const browser=await chromium.launch({channel:"chrome",headless:true});
const page=await browser.newPage();
page.setDefaultTimeout(10000);
const btn=name=>page.getByRole("button",{name,exact:true});
const field=name=>page.getByLabel(name,{exact:true});
try {
 await page.goto(process.argv[2]);
 await btn("Invoice settings").click();
 await btn("Email, payments & reminders").click();
 await field("Gmail address").fill("example@example.test");
 await field("Google app password").fill("abcd efgh ijkl mnop");
 await btn("Connect Gmail").click();
 await btn("Disconnect Gmail").waitFor();
 await field("Restricted API key").fill("rk_live_abcdefghijklmn");
 await btn("Connect Stripe").click();
 await btn("Disconnect Stripe").waitFor();
 await page.getByRole("switch",{name:"Enable reminders"}).click();
 await page.getByRole("checkbox",{name:"3 days before",exact:true}).check();
 await btn("Save reminders").click();
 await page.getByText("Reminder settings saved.").waitFor();
 await page.reload();
 await btn("DEL-123").click();
 await btn("Create payment link · $123.45").click();
 await btn("Deactivate link").waitFor();
 await btn("Review & send").click();
 await page.getByText(/From example@example.test/).waitFor();
 await page.getByRole("checkbox",{name:/Send reminders/}).check();
 await btn("Send email").click();
 await btn("Sent today").waitFor({timeout:30000});
 await btn("Stop reminders").click();
 await btn("Stop reminders").waitFor({state:"hidden"});
 await btn("Deactivate link").click();
 await btn("Create payment link · $123.45").waitFor();
} catch(e) {
 console.error(await page.getByRole("dialog").innerText().catch(()=>""));
 throw e;
} finally {await browser.close()}
"""


def run(folder):
    def stripe(key, suffix="", fields=None, token=None):
        if fields == {"active": "false"}:
            return {"active": False}
        return {
            "id": "plink_mock",
            "active": True,
            "livemode": True,
            "url": "https://buy.stripe.com/mock",
        }

    with (
        socket.socket() as sock,
        patch.object(delivery, "stripe", side_effect=stripe),
        patch.object(delivery, "secret", return_value="mock"),
        patch.object(delivery, "gmail") as gmail,
    ):
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        initialize_sample(folder, "Sample")
        app = create_app(folder, port, [])
        (path,) = folder.glob("*.sqlite")
        book = operations.snapshot(path)
        contact = next(c["id"] for c in book["contacts"] if c["name"] == "Elm House")
        account = next(
            a["id"] for a in book["accounts"] if a["name"] == "Service revenue"
        )
        ident = operations.mutate(
            path,
            {
                "op": "post",
                "kind": "Invoice",
                "request": uuid.uuid4().hex,
                "version": book["company"]["version"],
                "day": str(date.today()),
                "due": str(date.today() + timedelta(days=7)),
                "description": "Private memo",
                "contact": contact,
                "items": [{"qty": "1", "rate": "123.45", "account": account}],
                "invoice": {
                    "number": "DEL-123",
                    "terms": "7",
                    "email": "customer@example.test",
                },
            },
        )
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        process = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        process.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            subprocess.run(
                [
                    "node",
                    "--input-type=module",
                    "-",
                    f"http://127.0.0.1:{port}/twenty/invoices",
                ],
                cwd=ROOT / "web",
                input=FLOW,
                text=True,
                timeout=90,
                check=True,
            )
            assert gmail.call_count == 2
            mail = gmail.call_args.args[-1]
            assert (
                mail["To"] == "customer@example.test"
                and "https://buy.stripe.com/mock" in mail.get_body().get_content()
            )
            assert (
                next(mail.iter_attachments())
                .get_payload(decode=True)
                .startswith(b"%PDF")
            )
            rec = delivery.state(path)["records"][str(ident)]
            assert rec["sent"] and not rec["enrolled"] and not rec.get("link")
            assert operations.snapshot(path)["acts"][0]["balance"] == 12345
            print(
                "PASS: settings, single-use link, confirmed Gmail send with PDF, stop reminders and deactivate link"
            )
        finally:
            server.should_exit = True
            process.join(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(
        prefix="delivery-check-", dir=ROOT / "data"
    ) as tmp:
        run(Path(tmp))
