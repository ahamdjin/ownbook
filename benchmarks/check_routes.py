"""Read-only browser checks for the configured local Twenty demo workspace."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "twenty"))
from launch import ORIGIN, sign_in_url

# Pass the launcher's one-use URL through stdin, never in arguments or output.
CHECK = r"""
import { chromium } from "playwright-core";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
const base = process.argv[1];
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage();
page.setDefaultTimeout(20000);
const path = () => new URL(page.url()).pathname;
import { accountingLink } from "../benchmarks/accounting_link.mjs";
const link = slug=>accountingLink(page,slug);
async function verify(slug, section) {
  await page.waitForURL((url) => url.pathname === "/accounting/" + slug);
  if (!slug.endsWith("/manage") && slug !== "overview") {
    for (const label of ["Filter","Sort","Options"])
      await page.getByText(label,{exact:true}).first().waitFor();
    if(["invoices","bills"].includes(slug)) {
      await page.frameLocator('iframe[data-document-tools="summary"]').getByRole("button",{name:slug==="invoices"?"New invoice":"New bill",exact:true}).waitFor();
    } else await page.frameLocator('iframe[data-document-tools="summary"][data-section="'+slug+'"]').locator(".document-tools").waitFor();
    return;
  }
  if (section) {
    const selector = 'iframe[src*="/twenty/' + section + '"]';
    await page.locator(selector).first().waitFor();
    if (["invoices", "bills"].includes(section))
      await page
        .frameLocator(selector)
        .first()
        .getByRole("button", {
          name: section === "invoices" ? "New invoice" : "New bill",
          exact: true,
        })
        .waitFor();
  } else await page.getByText("Checking", { exact: true }).first().waitFor();
  assert.equal(path(), "/accounting/" + slug);
}
try {
  await page.goto(readFileSync(0, "utf8").trim(), {
    waitUntil: "domcontentloaded",
  });
  await verify("overview", "overview");
  for (const folder of ["Transactions","Banking","Reports & planning","Imported records"])
    await page.getByText(folder,{exact:true}).first().waitFor();
  const summary=page.frameLocator('iframe[src*="widget=summary"]').first();
  const editor=page.frameLocator('iframe[src*="widget=customize"]').first();
  await summary.getByRole("button",{name:"Customize"}).click();
  await editor.getByRole("checkbox",{name:"Bank accounts",exact:true}).uncheck();
  await editor.getByRole("checkbox",{name:"Overdue invoices",exact:true}).check();
  await editor.getByRole("button",{name:"Move Overdue invoices up"}).click();
  await editor.getByLabel("Cash flow",{exact:true}).click();
  await editor.getByRole("option",{name:"3 months"}).click();
  await editor.getByRole("button",{name:"Save changes"}).click();
  await summary.getByText("Overdue invoices",{exact:true}).waitFor();
  await page.reload();
  await summary.getByText("Overdue invoices",{exact:true}).waitFor();
  await page.frameLocator('iframe[src*="widget=cash"]').first().getByText("Last 3 months").waitFor();
  assert.ok((await page.getByText("Transactions",{exact:true}).first().boundingBox()).y < (await page.getByText("People",{exact:true}).first().boundingBox()).y);
  console.log("PASS: accounting first, dashboard customization and readable sidebar links");
  const popup = page.waitForEvent("popup");
  await summary.getByRole("button",{name:"Create",exact:true}).click();
  const createPage = await popup;
  await createPage.frameLocator('iframe[data-document-tools="form"]').first().getByText("Invoice from opportunity",{exact:false}).first().waitFor({timeout:20000});
  await createPage.close();
  console.log("PASS: dashboard Create opens transactions with the chooser ready");
  await (await link("invoices")).click();
  await verify("invoices", "invoices");
  const invoices=page.frameLocator('iframe[data-document-tools="summary"]');
  await page.locator('[data-testid^="row-id-"]').filter({hasText:"INV-00014"}).getByRole("checkbox").first().click();
  const download=page.waitForEvent("download");
  await invoices.getByText("Export selected to CSV").click();
  const file=await download;
  assert.equal(file.suggestedFilename(),"invoices.csv");
  const exported=readFileSync(await file.path(),"utf8");
  assert.ok(exported.includes("INV-00014"));
  await page.getByText("Filter",{exact:true}).first().click();
  await page.getByText("Status",{exact:true}).last().click();
  await page.getByPlaceholder("Status",{exact:true}).fill("Overdue");
  await page.keyboard.press("Enter");
  await page.getByText("INV-00018",{exact:true}).first().waitFor({state:"hidden"});
  await page.getByText("INV-00014",{exact:true}).first().waitFor();
  await page.getByText("Reset",{exact:true}).first().click();
  console.log("PASS: selected CSV export and native invoice status filter");
  await page.goto(base + "/accounting/invoices?filter=open#details");
  await verify("invoices", "invoices");
  await page.reload();
  await verify("invoices", "invoices");
  assert.equal(page.url(), base + "/accounting/invoices?filter=open#details");
  // Opening a collapsed native folder takes you to its first child.
  // Start the history check with both child links already in the drawer.
  const billLink = await link("bills");
  if(path()!=="/accounting/invoices") {
    await (await link("invoices")).click();
    await verify("invoices","invoices");
  }
  await billLink.click();
  await verify("bills", "bills");
  await page.goBack();
  await verify("invoices", "invoices");
  await page.goForward();
  await verify("bills", "bills");
  console.log("PASS: direct load, refresh, query, hash, Back and Forward");
  for (const [slug, section] of Object.entries({
    "sales-and-expenses": "transactions",
    "bank-transactions": "register",
    reconcile: "reconciliation",
    reports: "reports",
    recurring: "recurring",
    planning: "planning",
    portfolio: "portfolio",
    "import-data": "migration",
    "chart-of-accounts": "accounts",
  })) {
    await (await link(slug)).click();
    await verify(slug, section);
  }
  await page.reload();
  await verify("chart-of-accounts", "accounts");
  await page.goto(base+"/accounting/chart-of-accounts/manage");
  await verify("chart-of-accounts","accounts");
  const chart=page.frameLocator('iframe[src*="/twenty/accounts"]').first();
  await chart.getByRole("button",{name:"Account balances"}).click();
  await chart.locator("summary").click();
  await chart.getByRole("checkbox",{name:"Credit",exact:true}).check();
  await chart.getByRole("checkbox",{name:"Hide zero balances",exact:true}).check();
  await page.reload();
  await chart.getByRole("button",{name:"Account balances"}).click();
  await chart.getByRole("columnheader",{name:"Credit"}).waitFor();
  await chart.getByLabel("Search",{exact:true}).fill("Checking");
  await chart.getByText("Checking",{exact:true}).waitFor();
  assert.equal(await chart.locator("tbody tr").count(),1);
  await page.goto(base+"/accounting/manage-accounts");
  await verify("chart-of-accounts","accounts");
  await page.goto(base+"/accounting/chart-of-accounts/saved-view");
  await page.getByText("Checking",{exact:true}).first().waitFor();
  console.log("PASS: book-specific columns, search, old accounts bookmark and workspace view");
  await page.goto(base + "/page/8623ace1-93d8-44e9-970c-fec4b66881a2");
  await verify("invoices","invoices");
  await page.goto(base+"/accounting/invoices/manage");
  await verify("invoices","invoices");
  await page.goto(base + "/accounting/invoices/saved-view");
  await verify("invoices","invoices");
  await page.getByText("Northstar Studio", { exact: true }).first().waitFor();
  await page.getByText("People", { exact: true }).first().click();
  await page.waitForURL((url) => url.pathname === "/objects/people");
  await page.locator("#root.ledger-shell").waitFor({state:"detached"});
  assert.equal(await page.locator("#ledger-shortcuts").count(),0);
  console.log(
    "PASS: accounting pages, saved view, old invoice bookmark and native People route",
  );
} catch (e) {
  console.error(
    "Failed at",
    path(),
    e.name,
    e.message.split("\n").slice(0,12).map(s=>s.split("?")[0].slice(0,165)).join("\n"),
  );
  process.exitCode = 1;
} finally {
  await browser.close();
}
"""

if __name__ == "__main__":
    subprocess.run(
        ["node", "--input-type=module", "-e", CHECK, ORIGIN],
        cwd=ROOT / "web",
        input=sign_in_url(),
        text=True,
        check=True,
        timeout=165,
    )
