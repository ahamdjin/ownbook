"""Read-only browser check for the local workspace creation and dashboard UI."""

import subprocess
from check_routes import ROOT, ORIGIN, sign_in_url

CHECK = r"""
import { chromium } from "playwright-core";
import fs from "node:fs";
import assert from "node:assert/strict";
const b=await chromium.launch({channel:"chrome",headless:true});
const p=await b.newPage({viewport:{width:1273,height:905}});
p.setDefaultTimeout(20000);
try {
 await p.goto(fs.readFileSync(0,"utf8").trim());
 const cash=p.frameLocator('iframe[src*="widget=cash"]').first();
 await cash.getByText("Last 6 months").waitFor();
 await p.locator('[data-testid="workspace-dropdown"]').first().click();
 await p.getByText("Switch or create workspace",{exact:true}).click();
 const w=p.frameLocator('iframe[src*="widget=workspaces"]').first();
 await w.getByText("New workspace",{exact:true}).click();
 await w.getByLabel("Workspace name").fill("Scratch");
 await w.getByText("Create workspace",{exact:true}).waitFor();
 await w.getByText("Back",{exact:true}).click();
 await w.getByText("Close",{exact:true}).click();
 console.log("PASS workspace menu, creation form and cancel");
 await p.getByRole('button',{name:"Customize Cash flow",exact:true}).click();
 const ed=p.frameLocator('iframe[src*="widget=customize"]').first();
 await ed.getByLabel("Chart style").click();
 await ed.getByRole("option",{name:"Lines"}).click();
 await ed.getByLabel("Cash flow",{exact:true}).click();
 await ed.getByRole("option",{name:"12 months"}).click();
 await ed.getByText("Save changes").click();
 await cash.getByText("Last 12 months").waitFor();
 assert.equal(await cash.locator('polyline').count(),2);
 await p.reload();
 await cash.getByText("Last 12 months").waitFor();
 console.log("PASS widget settings, chart type and persistence");
 await p.getByText('Edit',{exact:true}).filter({visible:true}).first().click();
 const grid=p.locator('.react-grid-layout').first();
 const overlay=p.locator('[data-ledger-overlay]').first();
 await overlay.waitFor();
 assert.equal((await overlay.boundingBox()).height-(await grid.boundingBox()).height,63);
 const r=await p.locator('iframe[src*="widget=cash"]').first().boundingBox();
 await p.mouse.click(r.x+145,r.y+85);
 const panel=p.frameLocator('[data-ledger-custom]');
 await panel.getByLabel("Colors").waitFor();
 assert.equal(await p.getByText("URL to Embed",{exact:true}).isVisible(),false);
 await panel.getByText("Cancel",{exact:true}).click();
 await p.locator('[data-ledger-custom]').waitFor({state:"hidden"});
 console.log("PASS one blank grid row and widget side panel");
} catch(e) {
 console.log(e.name,e.message.split("\n")[0].split("?")[0],new URL(p.url()).pathname);
 process.exitCode=1;
} finally {await b.close()}
"""
if __name__ == "__main__":
    result = subprocess.run(
        ["node", "--input-type=module", "-e", CHECK, ORIGIN],
        cwd=ROOT / "web",
        input=sign_in_url(),
        text=True,
        timeout=120,
    )
    raise SystemExit(result.returncode)
