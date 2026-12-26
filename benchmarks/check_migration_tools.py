"""Use real forms and a temporary ledger. No external provider calls."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from api_suite import serve
from tests.test_migration_tools import synthetic,write
import crm
import operations

SCRIPT=r"""
import {chromium} from "playwright-core";
import assert from "node:assert/strict";
const evidence=process.env.MIGRATION_SCREENSHOTS;
const capture=async name=>{if(evidence)await page.screenshot({path:evidence+"/"+name+".png"})};
const [origin,pay]=process.argv.slice(1);
const browser=await chromium.launch({channel:"chrome",headless:true});
const page=await browser.newPage({viewport:{width:1180,height:900}});
page.setDefaultTimeout(5500);
const errors=[];
page.on("pageerror",e=>errors.push(e.message));
const button=name=>page.getByRole("button",{name,exact:true});
const open=slug=>page.goto(origin+"/twenty/"+slug);
try{
 await open("migration");
 await button("Products and services").click();
 await page.locator('input[accept=".csv,text/csv"]').first().setInputFiles({
 name:"products.csv",mimeType:"text/csv",buffer:Buffer.from("Product,Unit price,Income account,Unit\nInstallation,20,Service revenue,Hour")});
 await button("Import 1 item").click();
 await page.getByText("1 catalog item imported.").waitFor();
 console.log("PASS catalog upload and commit");
 await open("transactions?view=products-and-services");
 await button("Installation").click();
 await page.getByLabel("Unit price",{exact:true}).fill("25");
 await button("Save").click();
 await page.getByText("$25.00",{exact:true}).first().waitFor();
 await button("New product or service").click();
 await page.getByLabel("Name",{exact:true}).fill("Design time");
 await page.getByLabel("Unit price",{exact:true}).fill("30");
 await button("Save").click();
 await button("Design time").waitFor();
 console.log("PASS edit and add invoice products");
 await open("transactions?view=inventory-counts");
 await page.getByLabel("Count product").click();
 await page.getByRole("option",{name:/Wool roll/}).click();
 await page.getByLabel("Warehouse",{exact:true}).fill("North");
 await page.getByLabel("Counted quantity").fill("2");
 await button("Save count").click();
 await page.getByText(/Difference -1/).waitFor();
 await capture("warehouse-count");
 console.log("PASS warehouse count and variance");
 await open("transactions?view=estimates-and-orders");
 await button("Estimate 500").click();
 await button("Choose quantities").click();
 await page.getByLabel("Quantity for line 1").fill("2");
 await capture("order-portion");
 await button("Create invoice draft").click();
 await button("Save and close").click();
 await page.getByText("Partly billed").waitFor();
 await button("Estimate 500").click();
 await page.getByText(/2 of 4 remaining/).waitFor();
 await button(/View invoice INV/).click();
 await page.getByText(/Related records/).waitFor();
 console.log("PASS partial conversion, remaining quantity and document links");
 await open("transactions");
 await page.getByText(pay,{exact:true}).first().click();
 await button("Apply balance").click();
 await button("Allocate earliest due first").click();
 const fills=await page.locator('input[aria-label^="Apply "]').evaluateAll(els=>els.map(e=>e.value));
 await capture("payment-allocation");
 assert.deepEqual(fills.filter(Boolean).map(Number).sort((a,b)=>a-b),[5,10]);
 await button("Apply balance").click();
 await page.locator("dialog[open]").waitFor({state:"hidden"});
 assert.deepEqual(errors,[]);
 console.log("PASS one receipt across two invoices");
}catch(e){
 console.log((await page.locator('body').innerText()).slice(-650), errors);
 console.log(e.message.slice(0,550)); process.exitCode=1
}finally{await browser.close()}
"""
with TemporaryDirectory() as tmp,patch.object(crm,"KEY",Path(tmp)/"no-key"):
    folder=Path(tmp)
    path=synthetic(folder)
    book=operations.snapshot(path)
    contact=write(path,"contact",kind="Customer",name="Pay test")
    account=next(x["id"] for x in book["accounts"] if x["role"]=="OPERATING_REVENUE")
    bank=next(x["id"] for x in book["accounts"] if x["role"]=="BANK")
    for amount in ["10","20"]:
        write(path,"post",day=book["today"],due=book["today"],kind="Invoice",contact=contact,
              items=[dict(account=account,amount=amount)])
    pay=write(path,"post",kind="Receipt",contact=contact,amount="15",bank=bank,day=book["today"],allocations=[])
    num=next(a["num"] for a in operations.snapshot(path)["acts"] if a["id"]==pay)
    with serve(folder) as port:
        subprocess.run(["node","--input-type=module","-e",SCRIPT,f"http://127.0.0.1:{port}",num],cwd=ROOT/"web",check=True)
    after=operations.snapshot(path)
    assert next(a["balance"] for a in after["acts"] if a["id"]==pay)==0
    assert after["stockCounts"][0]["counted"]=="2"
    assert any(product["name"]=="Installation" and float(product["rate"])==25 for product in after["products"])
    assert any(product["name"]=="Design time" for product in after["products"])
    assert operations.check(path)["entries"]==26
