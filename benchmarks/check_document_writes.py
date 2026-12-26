"""Run real document actions against a disposable sample with no Twenty publisher."""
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
from ledger_views import record_id
from tests.sample_book import initialize_sample
import operations

CHECK = r"""
import {chromium} from "playwright-core";
const browser=await chromium.launch({channel:"chrome",headless:true});
const page=await browser.newPage({viewport:{width:1273,height:905}});
page.setDefaultTimeout(10000);
const [origin,invoice,partial,bill]=process.argv.slice(1);
const f=page.frameLocator("iframe");
const button=name=>f.getByRole("button",{name,exact:true});
try{
  for(const [intent,save,record=invoice,slug="invoices"] of [
    ["copy","Save draft"],
    ["drafts","Save and close"],
    ["edit","Save changes"],
    ["pay","Record payment",partial],
    ["pay","Record payment",bill,"bills"]
  ]){
    await page.goto("http://127.0.0.1:8325/healthz");
    await page.setContent(
      '<script>onmessage=e=>{if(e.data.type==="ledger:finish"&&e.data.changed)document.title="Committed"}</script>'+
      '<iframe width="1190" height="810" src="'+origin+'/twenty/'+slug+'?surface=form&intent='+intent+'&record='+record+'"></iframe>');
    if(intent==="drafts")await f.locator("dialog .row").first().click();
    await button(save).click();
    await page.waitForFunction(()=>document.title==="Committed");
    console.log("PASS",slug,save);
  }
}catch(error){
  console.error((await f.locator("body").innerText()).slice(-480));
  console.error(error.message.slice(0,1800));
  process.exitCode=1;
}finally{await browser.close()}
"""

with tempfile.TemporaryDirectory(prefix="document-check-",dir=ROOT/"data") as tmp, socket.socket() as sock:
    folder=Path(tmp)
    sock.bind(("127.0.0.1",0))
    port=sock.getsockname()[1]
    initialize_sample(folder, "Northstar Studio")
    sample,=folder.glob("*.sqlite")
    original=operations.snapshot(sample)
    invoice=next(a for a in original["acts"] if a["kind"]=="Invoice" and not a["links"])
    partial=next(a for a in original["acts"] if a["kind"]=="Invoice" and a["links"] and a["balance"])
    bill=next(a for a in original["acts"] if a["kind"]=="Bill" and a["balance"])
    server=uvicorn.Server(uvicorn.Config(create_app(folder,port,[]),log_level="error"))
    thread=threading.Thread(target=server.run, kwargs={"sockets":[sock]},daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:break
            time.sleep(.05)
        assert server.started
        result=subprocess.run(["node","--input-type=module","-e",CHECK,
           f"http://127.0.0.1:{port}", *[record_id(sample.stem,"entry",a["id"]) for a in (invoice,partial,bill)]],cwd=ROOT/"web",timeout=65)
        assert result.returncode==0
        saved=operations.snapshot(sample)
        assert not saved["drafts"]
        assert any(a.get("replacedBy") and a["id"]==invoice["id"] for a in saved["acts"])
        assert sum(a["balance"] for a in saved["acts"] if a["kind"]=="Invoice")==invoice["balance"]-partial["balance"]+sum(a["balance"] for a in original["acts"] if a["kind"]=="Invoice")
        for a in (partial,bill):
            assert next(x for x in saved["acts"] if x["id"]==a["id"])["balance"]==0
    finally:
        server.should_exit=True
        thread.join(timeout=5)
