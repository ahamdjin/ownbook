"""Browser regression for the document tabs. Run after building web/."""
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import create_app
from tests.sample_book import initialize_sample
import operations

# Exercise the actual built UI and a fresh, private sample book. The listener
# owns an ephemeral port before the browser starts. No Twenty publishing.
FLOW = r"""async page => {
  page.setDefaultTimeout(5000);
  const button = name => page.getByRole("button", {name, exact:true});
  const filterStatus = async (kind,name) => {
    if(kind==="bill") return page.getByRole("tab",{name,exact:true}).click();
    await page.getByLabel("Document status",{exact:true}).click();
    await page.getByRole("option",{name,exact:true}).click();
  };
  const dialog = page.getByRole("dialog");
  const submit = async name => {
    await button(name).click();
    await dialog.waitFor({state:"hidden"}).catch(async () => {throw Error(await dialog.innerText())});
  };
  const origin = new URL(page.url()).origin;
  for (const [kind, action] of [["invoice","Receive payment"],["bill","Pay bill"]]) {
    await page.goto(origin + "/twenty/" + kind + "s");
    const ref = "TEST-" + kind;
    // Lists show direction. The print preview below shows the unsigned amount due.
    const sign = kind === "invoice" ? "+" : "−";
    const row = page.getByRole("row").filter({hasText:ref});
    await button("New " + kind).click();
    await dialog.getByRole("combobox").first().click();
    await page.getByRole("option").filter({hasText:/Elm House|West End Offices|Juniper Studio|Cedar & Finch|Fieldwork Supply/}).first().click();
    await page.getByLabel(kind==="invoice"?"Invoice no.":"Reference",{exact:true}).fill(ref);
    await page.getByLabel(kind==="invoice"?"Rate 1":"Amount 1").fill("100.50");
    await submit("Save draft");
    await page.getByRole("button").filter({hasText:ref}).click();
    await submit("Save and close");
    await row.getByText("Open",{exact:true}).waitFor();
    await button("Balance due").click();
    await page.locator('th[aria-sort="ascending"]').getByText("Balance due").waitFor();
    await button(ref).click();
    await button("Edit " + kind).click();
    await page.getByLabel(kind==="invoice"?"Rate 1":"Amount 1").fill("125.50");
    await submit("Save changes");
    await row.getByText(sign + "$125.50",{exact:true}).first().waitFor();
    await row.getByRole("button",{name:action,exact:true}).click();
    await page.getByLabel("Payment amount").fill("50");
    await submit("Save draft");
    await page.getByRole("button").filter({hasText:kind === "bill" ? "Pay bills" : action}).first().click();
    await submit("Record payment");
    await page.reload();
    await filterStatus(kind,"Unpaid");
    await row.getByText("Partial",{exact:true}).waitFor();
    await row.getByText(sign + "$75.50",{exact:true}).waitFor();
    await button(ref).click();
    if (await button("Edit " + kind).count()) throw Error("Paid entry editable");
    const popup = page.context().waitForEvent("page");
    await button("Print preview").click();
    const preview = await popup;
    await preview.getByText("$75.50",{exact:true}).waitFor();
    await preview.close();
    await button("Close").click();
    await row.getByRole("button",{name:action,exact:true}).click();
    if (await page.getByLabel("Payment amount").inputValue() !== "75.50") throw Error("Wrong remaining balance");
    await submit("Record payment");
    await page.reload();
    await filterStatus(kind,"Paid");
    await page.getByRole("searchbox").or(page.getByLabel("Search",{exact:true})).first().fill(ref);
    await row.getByText("Paid",{exact:true}).waitFor();
    await row.getByRole("button",{name:"View details"}).click();
    if (await dialog.getByText(/Applied ·/).count() !== 2) throw Error("Incorrect payment history");
    await button("Close").click();
  }
  return "documents-complete";
}"""


def run(folder):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        initialize_sample(folder / "books", "Sample")
        app = create_app(folder / "books", port, [])
        path, = (folder / "books").glob("*.sqlite")
        before = operations.snapshot(path)
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets":[sock]}, daemon=True)
        thread.start()

        def browser(*args):
            result = subprocess.run(
                ["npx", "--offline", "--yes", "--package", "@playwright/cli",
                 "playwright-cli", f"-s=docs-{port}", *args],
                cwd=folder, capture_output=True, text=True, timeout=90,
            )
            if result.returncode or "### Error" in result.stdout:
                raise RuntimeError((result.stdout + result.stderr)[:900])
            return result.stdout

        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            if not server.started:
                raise RuntimeError("Test server did not start")
            browser("open", f"http://127.0.0.1:{port}/twenty/invoices")
            try:
                result = browser("run-code", FLOW)
                assert "documents-complete" in result.split("### Ran")[0], result[:400]
            finally:
                browser("close")
            after = operations.snapshot(path)
            assert len(after["acts"]) == len(before["acts"]) + 10
            assert not after["drafts"]
            for ref in ("TEST-invoice","TEST-bill"):
                active, = [a for a in after["acts"] if (a["detail"].get("invoice",{}).get("number") or a["ref"]) == ref and not a.get("correction")]
                assert active["total"] == 12550 and active["balance"] == 0
                assert sorted(l["amount"] for l in active["links"]) == [5000, 7550]
            assert before["reports"]["cash"]["closing"] == after["reports"]["cash"]["closing"]
            operations.check(path)
            print("PASS: drafted, posted, edited, previewed and settled an invoice and a bill")
        finally:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="docs-check-", dir=ROOT / "data") as tmp:
        run(Path(tmp))
