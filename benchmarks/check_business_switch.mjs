import { openWorkflow } from "./accounting_link.mjs";
// Use a private scratch registry. Direct only the ledger requests to its port.
// The test reads the single-use primary launcher URL from stdin.
import fs from "node:fs";
import assert from "node:assert/strict";
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
const browser = await chromium.launch({
  channel: "chrome",
  headless: true,
  args: ["--host-resolver-rules=MAP 127.0.0.1:8317 127.0.0.1:18317"],
});
const page = await browser.newPage({ viewport: { width: 1273, height: 905 } });
page.setDefaultTimeout(130000);
const summary = page.frameLocator('iframe[src*="widget=summary"]').first();
const primary = "http://127.0.0.1:8325";
async function select(name) {
  await page.locator('[data-testid="workspace-dropdown"]').first().click();
  await page.getByText("Switch or create workspace", { exact: true }).click();
  const picker = page.frameLocator('iframe[src*="widget=workspaces"]').first();
  await picker.locator("button.row").filter({ hasText: name }).first().click();
  await summary.locator(".book-selector").filter({ hasText: name }).waitFor();
  console.log("PASS switched to", name, new URL(page.url()).origin);
}
try {
  await page.goto(fs.readFileSync(0, "utf8").trim());
  await summary
    .locator(".book-selector")
    .filter({ hasText: "Northstar Studio" })
    .waitFor();
  await select("New studio QA");
  assert.notEqual(new URL(page.url()).origin, primary);
  await openWorkflow(page,"invoices");
  const inv = page.frameLocator('iframe[src*="/twenty/invoices"]').first();
  await inv.getByRole("button", { name: "New invoice", exact: true }).waitFor();
  assert.equal(await inv.getByText("INV-00022").count(), 0);
  console.log("PASS secondary workspace invoices");
  await select("Northstar Studio");
  assert.equal(new URL(page.url()).origin, primary);
} catch (e) {
  console.log(
    "Failure",
    new URL(page.url()).pathname.split("/")[1],
    e.name,
    e.message.split("\n")[0].split("?")[0],
  );
  process.exitCode = 1;
} finally {
  await browser.close();
}
