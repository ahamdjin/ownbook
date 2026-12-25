import { chromium } from "../web/node_modules/playwright-core/index.mjs";
import { execFileSync } from "node:child_process";
import assert from "node:assert/strict";

const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage({viewport: {width: 1040, height: 820}});
  const login = execFileSync(".venv/bin/python", ["-B", "-c",
    "from twenty.launch import sign_in_url;print(sign_in_url())"], {encoding: "utf8"}).trim();
  await page.goto(login, {waitUntil:"domcontentloaded"}).catch(() => {});
  await page.locator(".navigation-drawer-item").first().waitFor();
  const frame = page.frameLocator("#ledger-settings-frame");
  for (const failed of [false,true]) {
    await page.route(/\/imports\/(xero-)?connection$/, route =>
      route.fulfill({status: failed ? 503 : 200, json: failed ? {error:"Offline"} : {ready:false}}));
    for (const name of ["QuickBooks Online", "Xero"]) {
      await page.goto("http://127.0.0.1:8325/settings/import-data",{waitUntil:"domcontentloaded"});
      await frame.getByRole("button",{name, exact:true}).click();
      const xero = name === "Xero";
      await frame.getByText(failed ? /Couldn’t check/ : xero ? /No Xero organisation/ : /No company is connected/).first().waitFor();
      if (!xero) await frame.getByRole("button",{name:"Import QuickBooks files"}).click();
      await frame.locator('input[type=file]').first().waitFor({state:"attached"});
      assert(await frame.locator("body").evaluate(el=>el.scrollWidth<=innerWidth+1));
      if (process.env.SHOTS) await page.screenshot({path:process.env.SHOTS+"/"+(xero?"xero":"quickbooks")+"-"+failed+".png"});
      console.log("PASS",name,failed?"outage":"disconnected");
    }
  }
} finally { await browser.close(); }
