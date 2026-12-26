import { checkDashboard, checkWorkspaceTabs, switchBook } from "./workspace_tabs.mjs";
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
const context = await browser.newContext({ viewport: { width: 1273, height: 905 } });
context.setDefaultTimeout(130000);
const page = await context.newPage();
const primary = "http://127.0.0.1:8325";
try {
  await page.goto(fs.readFileSync(0, "utf8").trim());
  await checkDashboard(page, "Northstar Studio");
  const peer = await context.newPage();
  await peer.goto(primary + "/accounting/overview");
  await checkWorkspaceTabs(page, peer, "Northstar Studio", "New studio QA");
  await openWorkflow(page,"invoices");
  const inv = page.frameLocator('iframe[src*="/twenty/invoices"]').first();
  await inv.getByRole("button", { name: "New invoice", exact: true }).waitFor();
  assert.equal(await inv.getByText("INV-00022").count(), 0);
  console.log("PASS secondary workspace invoices");
  await switchBook(page, "Northstar Studio");
  await checkDashboard(peer, "Northstar Studio");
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
