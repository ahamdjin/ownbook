"""Exercise the built accounting client in an isolated book. Never publish or send."""

import os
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
import delivery
from tests.sample_book import initialize_sample
import operations
from app import create_app

FLOW = r"""async page => {
  page.setDefaultTimeout(4500);
  await page.setViewportSize({width:1100,height:820});
  const origin = new URL(page.url()).origin;
  const button = name => page.getByRole("button",{name,exact:true});
  const input = name => page.getByLabel(name,{exact:true});
  const opt = name => page.getByRole("option",{name,exact:true}).click();
  const manager=page.getByRole("dialog",{name:"Custom fields"});
  const editor=page.getByRole("dialog",{name:"New invoice"});
  const shot=async name=>page.screenshot({path:OUTPUT+"/"+name+".png"});
  try {
    await button("Custom fields").click();
    await button("New field").click();
    await input("Field name").fill("Project ID");
    await manager.getByRole("checkbox",{name:"Bills",exact:true}).check();
    await manager.getByRole("checkbox",{name:"Show as a column in transaction lists",exact:true}).check();
    await manager.getByRole("checkbox",{name:"Show on printed transactions and PDFs",exact:true}).check();
    await shot("create-field");
    await button("Save field").click();
    await button("Edit Project ID").waitFor();
    await button("New field").click();
    await input("Field name").fill("Private code");
    await input("Field type").click(); await opt("Dropdown");
    await manager.locator("textarea").fill("PRIVATE789\nOffice");
    await button("Save field").click();
    await button("Edit Private code").waitFor();
    await button("Done").click();
    await button("New invoice").click();
    await editor.getByRole("combobox").first().click();
    await page.getByRole("option").filter({hasText:/Elm House|Orbit Architects/}).first().click();
    await input("Invoice no.").fill("CF-001");
    await input("Project ID").fill("PUBLIC456");
    await input("Private code").click(); await opt("PRIVATE789");
    await input("Rate 1").fill("129.99");
    await editor.locator(".invoice-paper").getByText("$129.99",{exact:true}).first().waitFor();
    await editor.locator(".cf-inputs").scrollIntoViewIfNeeded();
    await shot("field-preview");
    await button("Save draft").click();
    await page.getByRole("button").filter({hasText:"CF-001"}).first().click();
    if(await input("Project ID").inputValue()!=="PUBLIC456") throw Error("Lost draft value");
    await button("Save and close").click();
    await page.getByRole("dialog").waitFor({state:"hidden"});
    await page.reload();
    await page.getByRole("searchbox").or(input("Search")).first().fill("PUBLIC456");
    const row=page.getByRole("row").filter({hasText:"CF-001"});
    await row.waitFor();
    await row.getByText("PUBLIC456",{exact:true}).waitFor();
    await row.getByRole("checkbox").check();
    const download=page.waitForEvent("download");
    await button("Export selected to CSV").click();
    await (await download).saveAs(OUTPUT+"/selected.csv");
    await button("CF-001").click();
    await page.getByText("PRIVATE789",{exact:true}).waitFor();
    await button("Close").click();
    await button("Custom fields").click();
    await button("Edit Project ID").click();
    await manager.getByRole("checkbox",{name:"Show on printed transactions and PDFs",exact:true}).uncheck();
    await button("Save field").click();
    await button("Done").click();
    await button("Custom fields").click();
    await button("New field").click();
    await input("Field source").waitFor();
    if(await input("Field source").count()){
      await input("Field source").click();await opt("Companies · Name");
      await input("Field name").fill("Customer business");
      await button("Save field").click();
      await button("Done").click();
      await button("New invoice").click();
      await editor.getByRole("combobox").first().click();
      await page.getByRole("option").filter({hasText:"Elm House · Company"}).first().click();
      await button("Fill from CRM").click();
      await editor.getByText(/Filled 1 empty field/).waitFor();
      if(await input("Customer business").inputValue()!=="Elm House")throw Error("Missing CRM value");
      await editor.getByRole("combobox").first().click();
      await page.getByRole("option").filter({hasText:"Orbit Architects · Company"}).first().click();
      if(await input("Customer business").inputValue())throw Error("Stale customer value");
      await button("Close").click();
    }
    await page.goto(origin+"/twenty/bills");
    await button("New bill").click();
    await input("Project ID").waitFor();
    if(await input("Private code").count()) throw Error("Wrong bill field scope");
    await page.getByRole("dialog").getByRole("combobox").first().click();
    await page.getByRole("option").filter({hasText:/Fieldwork Supply|West End Offices/}).first().click();
    await input("Reference").fill("FIELD-BILL-1");
    await input("Amount 1").fill("11.00");
    await input("Project ID").fill("BILL998");
    await button("Save and close").click();
    const bill=page.getByRole("row").filter({hasText:"FIELD-BILL-1"});
    await bill.getByText("BILL998").waitFor();
    await button("FIELD-BILL-1").click();
    const newPage=page.context().waitForEvent("page");
    await button("Print preview").click();
    const billPaper=await newPage;
    await billPaper.locator(".print-document").waitFor();
    if(await billPaper.getByText("BILL998").count())throw Error("Internal bill value printed");
    await billPaper.close();
    await page.goto(origin+"/twenty/reports");
    await page.getByRole("combobox").first().click(); await opt("Custom detail");
    await input("Group by").click(); await opt("Project ID");
    await input("Filter by custom field").click(); await opt("Project ID");
    await input("Value contains").fill("PUBLIC");
    await page.locator("summary").filter({hasText:"PUBLIC456"}).waitFor();
    await shot("field-report");
    return "fields-complete";
  } catch(e) {await shot("failure"); throw e}
}"""


def run(folder):
    out = Path(os.getenv("FIELD_ARTIFACTS", folder))
    out.mkdir(parents=True, exist_ok=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        initialize_sample(folder / "books", "Sample")
        app = create_app(folder / "books", port, [])
        (path,) = (folder / "books").glob("*.sqlite")
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()

        def browser(*args):
            run = subprocess.run(
                [
                    "npx",
                    "--offline",
                    "--yes",
                    "--package",
                    "@playwright/cli",
                    "playwright-cli",
                    f"-s=fields-{port}",
                    *args,
                ],
                cwd=folder,
                capture_output=True,
                text=True,
                timeout=80,
            )
            if run.returncode or "### Error" in run.stdout:
                raise RuntimeError((run.stdout + run.stderr)[:1300])
            return run.stdout

        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            browser("open", f"http://127.0.0.1:{port}/twenty/invoices")
            try:
                import json

                result = browser(
                    "run-code", FLOW.replace("OUTPUT", json.dumps(str(out)))
                )
                assert "fields-complete" in result.split("### Ran")[0], result[:500]
            finally:
                browser("close")
            book = operations.snapshot(path)
            (entry,) = [
                a
                for a in book["acts"]
                if a["detail"].get("invoice", {}).get("number") == "CF-001"
            ]
            csv = (out / "selected.csv").read_text()
            assert all(
                x in csv
                for x in ("Project ID", "Private code", "PUBLIC456", "PRIVATE789")
            )
            pdf = delivery.pdf(path, entry["id"], port)
            assert pdf.startswith(b"%PDF")
            (out / "example.pdf").write_bytes(pdf)
            operations.check(path)
            print(
                "PASS: field setup, draft, post, scope, search, CSV, grouped report, invoice PDF generated"
            )
        finally:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="field-check-", dir=ROOT / "data") as tmp:
        run(Path(tmp))
