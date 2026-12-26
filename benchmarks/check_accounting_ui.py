"""Verify the built local UI using disposable books and no publishing."""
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
from tests.sample_book import initialize_sample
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
const context=await browser.newContext();
const page=await context.newPage();
page.setDefaultTimeout(6000);
const visit=slug=>page.goto(process.argv[1]+"/twenty/"+slug);
const button=name=>page.getByRole("button",{name,exact:true});
const selector=page.locator(".book-selector");
const rows=page.locator("tbody tr");
const errors=[];
page.on("pageerror",err=>errors.push(err.message));
try{
  const desktop=page.viewportSize();
  for(const width of [360,desktop.width]){
    await page.setViewportSize({width,height:desktop.height});
    await visit("settings?page=invoicing/branding");
    const group=page.locator(".pref-group").filter({hasText:"Invoice defaults"});
    await group.waitFor();
    await page.evaluate(()=>document.fonts.ready);
    assert.ok(await group.evaluate(card=>{
      const links=Array.from(card.querySelectorAll("a"));
      return links.length>=2 && card.scrollWidth<=card.clientWidth+1 &&
        links.every(link=>link.scrollWidth<=link.clientWidth+1 &&
          Array.from(link.querySelectorAll("span")).every(s=>s.scrollWidth<=s.clientWidth+1));
    }),"Related settings clipped at "+width+"px");
  }
  console.log("PASS related settings fit phone and desktop widths");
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
  // Leave the real workspace picker open in a second tab during creation.
  const picker=await page.context().newPage();
  picker.setDefaultTimeout(6000);
  picker.on("pageerror",err=>errors.push(err.message));
  await picker.goto(process.argv[1]+"/twenty/overview?widget=workspaces");
  const choice=name=>picker.locator(".row").filter({hasText:name});
  await choice("Northstar Studio").waitFor();
  assert.equal(await choice("Second ledger").count(),0);
  await button("New workspace").click();
  await page.getByLabel("Workspace name").fill("Second ledger");
  await button("Create workspace").click();
  await selector.filter({hasText:"Second ledger"}).waitFor();
  await choice("Second ledger").waitFor();
  assert.equal(await choice("Northstar Studio").getAttribute("aria-current"),"true");
  assert.equal(await choice("Second ledger").getAttribute("aria-current"),null);
  // Reload both tabs in one profile. Verify the actual records, not only
  // the picker checkmark. The new book is empty and the sample has 22 rows.
  const listUrl=process.argv[1]+"/twenty/transactions";
  async function checkTab(tab, name, count){
    const selected=tab.locator(".book-selector");
    await selected.waitFor();
    assert.ok((await selected.innerText()).includes(name),
      "Expected "+name+" after reload, got "+await selected.innerText());
    if(count) await tab.locator("tbody tr").filter({hasText:"INV-00014"}).waitFor();
    else await tab.getByText("No matching transactions.",{exact:true}).waitFor();
    assert.equal(await tab.locator("tbody tr").count(),count);
  }
  async function selectBook(tab, name){
    await tab.locator(".book-selector").click();
    await tab.locator("dialog button.row").filter({hasText:name}).click();
    await tab.locator(".book-selector").filter({hasText:name}).waitFor();
  }
  await Promise.all([page.goto(listUrl),picker.goto(listUrl)]);
  await Promise.all([checkTab(page,"Second ledger",0),checkTab(picker,"Northstar Studio",22)]);
  await Promise.all([selectBook(page,"Northstar Studio"),selectBook(picker,"Second ledger")]);
  await Promise.all([page.reload(),picker.reload()]);
  await Promise.all([checkTab(page,"Northstar Studio",22),checkTab(picker,"Second ledger",0)]);
  await selectBook(page,"Second ledger");
  await Promise.all([checkTab(page,"Second ledger",0),checkTab(picker,"Second ledger",0)]);
  console.log("PASS two Chrome tabs independently reload, swap and rejoin with the correct transactions");
  // Leave the second picker up while the other tab renames its book.
  await visit("accounts");
  await picker.goto(process.argv[1]+"/twenty/overview?widget=workspaces");
  await choice("Second ledger").waitFor();
  assert.equal(await choice("Second ledger").getAttribute("aria-current"),"true");
  await selector.click();
  await button("Rename current").click();
  await page.getByLabel("Book name").fill("Second renamed");
  await button("Save").click();
  await choice("Second renamed").waitFor();
  await picker.getByRole("button",{name:"Rename current"}).click();
  const bookName=picker.getByLabel("Book name");
  assert.equal(await bookName.inputValue(),"Second renamed");
  // An edit already in progress must not inherit a newer revision and
  // silently overwrite another tab's change. Back must refresh the row.
  await bookName.fill("Unsubmitted draft");
  await selector.click();
  await button("Rename current").click();
  await page.getByLabel("Book name").fill("Latest name");
  await button("Save").click();
  await selector.filter({hasText:"Latest name"}).waitFor();
  assert.equal(await bookName.inputValue(),"Unsubmitted draft");
  await picker.getByRole("button",{name:"Save",exact:true}).click();
  await picker.getByRole("alert").filter({hasText:"Books changed in another tab"}).waitFor();
  await picker.getByRole("button",{name:"Back",exact:true}).click();
  await choice("Latest name").waitFor();
  await picker.getByRole("button",{name:"Rename current"}).click();
  assert.equal(await bookName.inputValue(),"Latest name");
  await bookName.fill("Second ledger");
  const saved=picker.waitForResponse(r=>r.request().method()==="POST" &&
    /\/api\/books\/[a-f0-9]{32}$/.test(new URL(r.url()).pathname));
  await picker.getByRole("button",{name:"Save",exact:true}).click();
  assert.equal((await saved).status(),200);
  // The host normally closes this embedded picker on save.
  await picker.reload();
  await choice("Second ledger").waitFor();
  await page.reload();
  await selector.filter({hasText:"Second ledger"}).waitFor();
  console.log("PASS two open tabs rename the same book in turn without stale edits");
  // Give the picker a host binding. Keep creation and directory reads real,
  // simulating only the remote workspace addresses and the ticket service.
  const config=JSON.parse((await import("node:fs")).readFileSync("../twenty/workspace.json","utf8"));
  const {defaultHost}=config;
  let creates=0, created;
  const opens=[];
  await picker.route("**/api/books",async route=>{
    const response=await route.fetch();
    const data=await response.json();
    if(route.request().method()==="POST"){
      creates++;
      created=data.id;
    }else{
      data.books.find(b=>b.name==="Northstar Studio").origin=defaultHost;
    }
    await route.fulfill({response,json:data});
  });
  await picker.route("**/api/books/*/open",async route=>{
    opens.push(new URL(route.request().url()).pathname);
    await route.fulfill({status:503,json:{error:"Ticket service unavailable"}});
  });
  await picker.reload();
  await picker.getByRole("button",{name:"New workspace"}).click();
  await picker.getByLabel("Workspace name").fill("Recovery test");
  await picker.getByRole("button",{name:"Create workspace"}).click();
  await picker.getByRole("alert").filter({hasText:"was created"}).waitFor();
  await choice("Recovery test").click();
  await picker.getByRole("alert").filter({hasText:/^Ticket service unavailable$/}).waitFor();
  assert.equal(creates,1);
  assert.ok(created);
  assert.deepEqual(opens,Array(2).fill("/api/books/"+created+"/open"));
  assert.equal(await choice("Northstar Studio").getAttribute("aria-current"),"true");
  assert.match(await selector.innerText(),/Second ledger/);
  console.log("PASS retry opens the created book by ID and leaves the other tab alone");
  // Exercise the actual host router with the socket intercepted. Only a
  // navigation with a valid arrival can acknowledge a pending handoff.
  let registered;
  await picker.routeWebSocket(url=>url.pathname==="/workspace-tab",socket=>{
    registered(new URL(socket.url()).searchParams.get("arrival"));
    socket.send("b".repeat(32));
  });
  await picker.addInitScript(value=>{window.ownBookWorkspace=value}, {...config,bookOrigin:process.argv[1]});
  await picker.route("**/verify*",r=>r.fulfill({contentType:"text/html",body:"<body></body>"}));
  const arrival="a".repeat(32);
  for(const [hash,expected] of [["#ownbook-arrival="+arrival,arrival],["#keep",null]]){
    const connected=new Promise((resolve,reject)=>{
      const timeout=setTimeout(()=>reject(Error("Missing workspace registration")),6000);
      registered=value=>{clearTimeout(timeout);resolve(value)};
    });
    await picker.goto(process.argv[1]+"/verify?step="+(expected?"switch":"reload")+hash);
    await picker.addScriptTag({path:"../twenty/accounting-routes.js"});
    assert.equal(await connected,expected);
    assert.equal(new URL(picker.url()).hash,expected?"":hash);
  }
  console.log("PASS workspace redirect registers its own arrival and preserves unrelated fragments");
  // A native dialog can dismiss its child iframe even when the picker has
  // disabled Close. Hold an open request in flight and try Escape in Chrome.
  await picker.route(defaultHost+"/test-host",route=>route.continue({url:process.argv[1]+"/test-host"}));
  await picker.goto(defaultHost+"/test-host");
  await picker.evaluate((await import("node:fs")).readFileSync("../twenty/accounting-routes.js","utf8"));
  await picker.evaluate(()=>document.dispatchEvent(new Event("ledger-workspaces")));
  const dialog=picker.getByRole("dialog",{name:"Workspaces"});
  const embedded=dialog.frameLocator("iframe");
  let releaseOpen;
  const pending=new Promise(resolve=>{releaseOpen=resolve});
  await picker.route("**/api/books/*/open",async route=>{
    await pending;
    await route.fulfill({status:503,json:{error:"Please retry"}});
  });
  const opening=picker.waitForRequest(req=>req.url().endsWith("/"+created+"/open"),{timeout:5000});
  const recovery=embedded.locator("button.row").filter({hasText:"Recovery test"});
  await Promise.all([opening,recovery.click({timeout:5000})]);
  await dialog.focus();
  await picker.keyboard.press("Escape");
  await picker.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(()=>done()))));
  const stillOpen=await dialog.isVisible();
  releaseOpen();
  assert.ok(stillOpen,"Escape discarded an in-flight workspace switch");
  await embedded.getByRole("alert").filter({hasText:"Please retry"}).waitFor({timeout:5000});
  await embedded.getByRole("button",{name:"Close",exact:true}).press("Escape");
  await dialog.waitFor({state:"detached",timeout:3000});
  assert.match(await selector.innerText(),/Second ledger/);
  console.log("PASS Escape keeps a pending switch alive and dismisses an idle picker");
  await picker.close();
  console.log("PASS an open picker sees the new book without changing the active book");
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
        initialize_sample(folder, "Northstar Studio")
        app = create_app(folder, port, [])
        from fastapi.responses import HTMLResponse

        @app.get("/test-host")
        def test_host():
            return HTMLResponse("<body></body>")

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
            assert sorted(len(operations.snapshot(p)["acts"]) for p in folder.glob("*.sqlite")) == [0, 0, 22]
        finally:
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ui-check-", dir=ROOT / "data") as tmp:
        run(Path(tmp))
