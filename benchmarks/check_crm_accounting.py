"""Read-only smoke test on the dedicated local Twenty sample, with no document saves."""

import json
import subprocess
import sys
from check_routes import ROOT, ORIGIN, sign_in_url

sys.path.insert(0, str(ROOT))
import crm

CHECK = r"""
import { chromium } from "playwright-core";
import {readFileSync} from "node:fs";
import assert from "node:assert/strict";
const {login,base,deal}=JSON.parse(readFileSync(0,"utf8"));
const browser=await chromium.launch({channel:"chrome",headless:true});
const page=await browser.newPage({viewport:{width:1273,height:905}});
page.setDefaultTimeout(20000);
try {
  await page.goto(login);
  await page.locator('iframe[src*="widget=summary"]').first().waitFor();
  const frame=page.frameLocator('iframe[data-document-tools="form"]');
  const modal=frame.locator(".related-record");
  for (const [kind,id] of [["person",deal.person],["company",deal.company],["opportunity",deal.uid]]) {
    await page.goto(base+"/object/"+kind+"/"+id);
    await page.locator(".ledger-record").click();
    await modal.waitFor();
    assert.equal(await modal.locator("a").getAttribute("href"),base+"/object/"+kind+"/"+id);
    if(kind==="person"){
      await modal.getByText("New bill",{exact:true}).click();
      await frame.getByLabel("Vendor",{exact:true}).first().waitFor();
      assert.equal(await frame.getByText("Open person",{exact:true}).getAttribute("href"),base+"/object/person/"+id);
    }else{
      await modal.getByText(kind==="company"?"New invoice":"Create invoice",{exact:true}).click();
      if(kind==="company"){
        await frame.getByLabel("Opportunity",{exact:true}).first().click();
        await frame.getByText(deal.name+" · ",{exact:false}).first().click();
      }else{
        const money=Number(deal.amount).toLocaleString("en-US",{style:"currency",currency:"USD"});
        await frame.locator(".invoice-paper").getByText(money,{exact:true}).first().waitFor();
      }
      assert.equal(await frame.getByText("Open opportunity",{exact:true}).getAttribute("href"),base+"/object/opportunity/"+deal.uid);
    }
    console.log("PASS",kind,"accounting handoff");
  }
  await page.goto(base+"/workflows");
  for (const label of ["Prepare invoice when a deal is won","Create a review task for a new invoice"])
    await page.getByText(label,{exact:true}).first().waitFor();
  console.log("PASS accounting workflows");
} finally { await browser.close(); }
"""

if __name__ == "__main__":
    deal = next(
        r
        for r in crm.lookup("opportunities")["rows"]
        if r["person"] and r["company"] and r["amount"]
    )
    subprocess.run(
        ["node", "--input-type=module", "-e", CHECK],
        cwd=ROOT / "web",
        text=True,
        input=json.dumps(dict(login=sign_in_url(), base=ORIGIN, deal=deal)),
        check=True,
        timeout=160,
    )
