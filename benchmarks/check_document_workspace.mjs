import { useWorkspaceSource } from "./workspace_source.mjs";
import { accountingLink } from "./accounting_link.mjs";
// Use the launcher's one-time sign-in through stdin, as in check_settings_navigation.
import fs from "node:fs";
import assert from "node:assert/strict";
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({ viewport: { width: 1273, height: 905 } });
await useWorkspaceSource(page);
page.setDefaultTimeout(20000);
try {
  await page.goto(fs.readFileSync(0, "utf8").trim(), {
    waitUntil: "domcontentloaded",
  });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const text = (name) => page.getByText(name, { exact: true }).first();
  const frame = (key) =>
    page.frameLocator('iframe[data-document-tools="' + key + '"]');
  const summary = frame("summary"),
    panel = frame("panel"),
    form = frame("form");
  const button = (f, name) => f.getByRole("button", { name, exact: true });
  const closed = () =>
    page
      .locator('iframe[data-document-tools="form"]')
      .waitFor({ state: "detached" });
  await (await accountingLink(page, "invoices")).click();
  await text("Cedar & Finch").waitFor();
  const invoiceAmount = page.locator('[data-bank-tone=green]:has([data-bank-currency])')
    .filter({hasText: "6,450.00"}).first();
  await invoiceAmount.waitFor();
  assert.equal(await invoiceAmount.innerText(), "+$6,450.00");
  await summary.getByText("$3,950.00", { exact: true }).waitFor();
  assert.equal(
    await page.getByText("Manage invoices", { exact: true }).count(),
    0,
  );
  await button(summary, "New invoice").click();
  await button(form, "Save draft").waitFor();
  await button(form, "Close").click();
  await closed();
  console.log("PASS create and cancel");
  const first = page
    .locator('[data-testid^="row-id-"]')
    .filter({ hasText: "Cedar & Finch" })
    .getByRole("checkbox")
    .first();
  await first.click();
  const download = page.waitForEvent("download");
  await button(summary, "Export selected to CSV").click();
  const csv = fs.readFileSync(await (await download).path(), "utf8");
  assert(csv.includes("INV-00014") && !csv.includes("INV-00018"));
  await first.click();
  console.log("PASS exact selection export");
  await text("Cedar & Finch").click();
  await button(panel, "Receive payment").waitFor();
  assert.equal(await button(panel, "Edit").count(), 0);
  await button(panel, "Receive payment").click();
  await button(form, "Close").click();
  await closed();
  console.log("PASS payment open and partial invoice protected");
  await text("Juniper Studio").click();
  await button(panel, "Edit").click();
  await button(form, "Close").click();
  await closed();
  await button(panel, "Duplicate invoice").click();
  await button(form, "Save draft").waitFor();
  await button(form, "Close").click();
  await closed();
  const pdf = page.waitForEvent("download");
  await button(panel, "Download PDF").click();
  assert.equal(
    fs
      .readFileSync(await (await pdf).path())
      .subarray(0, 5)
      .toString(),
    "%PDF-",
  );
  console.log("PASS edit, duplicate and PDF");
  await page.goto(new URL("/accounting/bills/manage", page.url()).href);
  await button(summary, "New bill").click();
  await button(form, "Close").click();
  await closed();
  await text("West End Offices").click();
  await button(panel, "Pay bill").waitFor();
  assert.equal(new URL(page.url()).pathname, "/accounting/bills");
  assert.deepEqual(errors, []);
  console.log("PASS bill tools and bookmark");
} catch (e) {
  console.log("FAIL", new URL(page.url()).pathname);
  if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + "/site-docError.png" });
  throw e;
} finally {
  await browser.close();
}
