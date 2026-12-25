"""Verify the built local UI using two disposable books and no publishing."""
import json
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
import operations

CHECK = r"""
import assert from "node:assert/strict";
import {chromium} from "playwright-core";
import {motion} from "./movement.ts";
const flow=motion([{role:"BANK",id:1},{role:"BANK",id:2}],"2026-12-16");
const deposit={day:"2026-12-01",lines:[{account:1,value:500},{account:4,value:-500}]};
assert.equal(flow(deposit).delta,500);
assert.equal(flow({...deposit,voided:true}).delta,0);
assert.equal(flow({...deposit,day:"2027-01-01"}).delta,0);
assert.equal(flow({...deposit,lines:[{account:1,value:500},{account:2,value:-500}]}).delta,0);
assert.equal(flow({...deposit,correction:"Reverse"}).delta,500);
assert.equal(flow({...deposit,original:20,lines:[{account:1,value:-500},{account:4,value:500}]}).delta,-500);
const browser=await chromium.launch({channel:"chrome",headless:true});
const page=await browser.newPage();
page.setDefaultTimeout(6000);
const visit=slug=>page.goto(process.argv[1]+"/twenty/"+slug);
const button=name=>page.getByRole("button",{name,exact:true});
const selector=page.locator(".book-selector");
const rows=page.locator("tbody tr");
const errors=[];
page.on("pageerror",err=>errors.push(err.message));
try{
  await visit("transactions");
  const partial=rows.filter({hasText:"INV-00014"});
  await partial.waitFor();
  assert.equal(await partial.locator("td").nth(4).innerText(),"+$6,450.00");
  assert.match(await partial.locator("td").last().innerText(),/To collect\s*\+\$3,950.00/);
  for(const [label,count] of [["Money in",9],["Money out",8],["To collect",3],["To pay",2]]){
    await page.locator(".cash-controls button").filter({hasText:label}).click();
    assert.equal(await rows.count(),count);
    await page.getByRole("tab",{name:"All",exact:true}).click();
    assert.equal(await rows.count(),22);
  }
  await page.getByLabel("Transaction dates").click();
  await page.getByRole("option",{name:"This month",exact:true}).click();
  const expected=JSON.parse(process.argv[2]);
  assert.equal(await rows.count(),expected.count);
  for(const key of ["received","spent"]){
    const formatted=(expected[key]/100).toLocaleString("en-US",{style:"currency",currency:"USD"});
    assert.equal(await page.locator(".cash-controls ."+key+" b").innerText(),formatted);
  }
  for(const label of ["Invoice","Receive payment","Sales receipt","Bill","Pay bills","Expense","Journal entry"]){
    await button("Create").click();
    await page.locator(".create-choice").filter({hasText:new RegExp("^"+label)}).first().click();
    await page.locator("dialog form").first().waitFor();
    await button("Close").first().click();
  }
  await visit("accounts");
  await page.locator("summary").click();
  await page.getByRole("checkbox",{name:"Credit",exact:true}).click();
  await selector.click();
  await button("New workspace").click();
  await page.getByLabel("Workspace name").fill("Second ledger");
  await button("Create workspace").click();
  await selector.filter({hasText:"Second ledger"}).waitFor();
  assert.equal(await page.getByRole("columnheader",{name:"Credit"}).count(),0);
  await visit("transactions");
  await page.getByText("No matching transactions.",{exact:true}).waitFor();
  assert.equal(await rows.count(),0);
  await selector.click();
  await page.locator("dialog .row").filter({hasText:"Northstar Studio"}).click();
  await partial.waitFor();
  assert.equal(await rows.count(),22);
  await visit("accounts");
  await page.getByRole("columnheader",{name:"Credit"}).waitFor();
  await page.getByLabel("Account group").click();
  await page.getByRole("option",{name:"Assets",exact:true}).click();
  assert.equal(await rows.count(),3);
  await button("Balance").click();
  await button("Balance").click();
  assert.match(await rows.first().innerText(),/Checking/);
  // The embedded shortcut bypasses the standalone sidebar.
  await visit("reports");
  const embeddedStart=page.locator(".report input[type=date]").first();
  const baseDate=await embeddedStart.inputValue();
  await embeddedStart.fill("2000-01-01");
  await button("Run report").click();
  await page.locator(".report p").filter({hasText:"2000"}).first().waitFor();
  await button("Planning").click();
  await page.locator("header .return").click();
  assert.equal(await embeddedStart.inputValue(),baseDate);
  assert.doesNotMatch(await page.locator(".report p").first().innerText(),/2000/);
  // Delayed report responses must be scoped to Reports across tab changes.
  await page.goto(process.argv[1]);
  const menu=name=>page.locator("nav").getByRole("button",{name,exact:true});
  await menu("Reports").click();
  const start=page.locator(".report input[type=date]").first();
  const original=await start.inputValue();
  const custom="2000-01-01";
  await start.fill(custom);
  await button("Run report").click();
  await page.locator(".report p").filter({hasText:"2000"}).first().waitFor();
  const planning=()=>menu("Planning").click();
  await planning();
  await menu("Reports").click();
  assert.equal(await start.inputValue(),original);
  assert.doesNotMatch(await page.locator(".report p").first().innerText(),/2000/);
  let release;
  const waiting = new Promise(resolve=>{release=resolve});
  const pattern = "**/api/books/*?start=2000*";
  await page.route(pattern,async route=>{
    const response=await route.fetch();
    await waiting;
    await route.fulfill({response});
  });
  await start.fill(custom);
  const sent=page.waitForRequest(pattern);
  await button("Run report").click();
  await sent;
  await planning();
  const finished=page.waitForResponse(pattern);
  release();
  await (await finished).finished();
  await menu("Reports").click();
  assert.equal(await start.inputValue(),original);
  assert.doesNotMatch(await page.locator(".report p").first().innerText(),/2000/);
  console.log("PASS report periods and late responses stay within Reports");
  await page.evaluate(()=>{
    const key=localStorage.getItem("company");
    if (!key) throw Error("Sample workspace unavailable");
    localStorage.setItem("saved-report-"+key,"{");
  });
  await page.locator(".report .filters").first().getByRole("combobox").first().click();
  await page.getByRole("option",{name:"Custom detail",exact:true}).click();
  await page.getByText("Saved view unavailable. Showing default filters.",{exact:true}).waitFor();
  await button("Save view").click();
  await button("View saved").waitFor();
  console.log("PASS recovery from an unreadable saved report");
  // Simulate prior-year income carried to equity for the source trial only.
  const pickReport=async name=>{
    await page.locator(".report .filters").first().getByRole("combobox").first().click();
    await page.getByRole("option",{name,exact:true}).click();
  };
  const projected="**/api/books/*?start=2001*";
  await page.route(projected,async route=>{
    const response=await route.fetch();
    const data=await response.json();
    const revenue=data.reports.trial.find(a=>a.name==="Service revenue");
    const equity=data.reports.trial.find(a=>a.group==="Equity");
    assert.ok(revenue.journalNet<0);
    equity.net-=12345;
    revenue.net+=12345;
    await route.fulfill({response,json:data});
  });
  await start.fill("2001-01-01");
  await button("Run report").click();
  await page.locator(".report p").filter({hasText:"2001"}).first().waitFor();
  await pickReport("General ledger");
  const revenue=page.locator(".report details").filter({hasText:"Service revenue"});
  await revenue.locator("summary").click();
  assert.match(await revenue.locator(".line").first().innerText(),/\$0\.00/);
  const closing=await revenue.locator(".total").innerText();
  assert.match(closing,/80,950\.00/);
  await pickReport("Trial balance");
  assert.match(await page.locator(".report tr").filter({hasText:"Service revenue"}).innerText(),/80,826\.55/);
  console.log("PASS fiscal carry affects the trial balance and preserves ledger postings");
  assert.deepEqual(errors,[]);
  console.log("PASS: cash movement, dates, partial balances, seven Create forms, book isolation, columns and sorting");
}finally{await browser.close()}
"""


def run(folder):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        operations.initialize(folder, "Northstar Studio", sample=True)
        app = create_app(folder, port, [])
        sample, = folder.glob("*.sqlite")
        before = sample.read_bytes()
        snapshot = operations.snapshot(sample)
        month = snapshot["today"][:7]
        cash = snapshot["reports"]["months"][month]
        expected = {
            "count": sum(a["day"].startswith(month) for a in snapshot["acts"]),
            "received": cash["inflow"],
            "spent": cash["outflow"],
        }
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.05)
            assert server.started
            result = subprocess.run(
                ["node", "--input-type=module", "-e", CHECK, f"http://127.0.0.1:{port}", json.dumps(expected)],
                cwd=ROOT / "web", timeout=100,
            )
            assert result.returncode == 0
            assert sample.read_bytes() == before
            assert sorted(len(operations.snapshot(p)["acts"]) for p in folder.glob("*.sqlite")) == [0, 22]
        finally:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ui-check-", dir=ROOT / "data") as tmp:
        run(Path(tmp))
