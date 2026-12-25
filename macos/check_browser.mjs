// Only run against the locally extracted Mac preview. Never accept a remote login URL.
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import assert from "node:assert/strict";
import { openWorkflow } from "../benchmarks/accounting_link.mjs";

const previous = process.env.LA_TEST_PREVIOUS === "1";
const login = readFileSync(0, "utf8").trim();
const primary = "http://127.0.0.1:28325";
assert.equal(new URL(login).origin, primary);
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({ viewport: { width: 1390, height: 950 } });
page.setDefaultTimeout(35000);
const frame = name => page.frameLocator('iframe[src*="' + name + '"]').first();
const button = (f, name) => f.getByRole("button", {name, exact: true}).first();
let step = "Sign in";
try {
  await page.goto(login, { waitUntil: "domcontentloaded" });
  const summary = frame("widget=summary");
  const expected = previous ? "Northstar Studio" : "My business";
  await summary.getByText(expected, {exact: true}).first().waitFor();
  console.log("Dashboard loaded for", expected);
  if (!previous) {
    const base = "http://127.0.0.1:28317/api/books";
    const response = await fetch(base);
    const { books, sources } = await response.json();
    assert.equal(books.length, 1);
    assert.equal(books[0].sample, 0);
    assert.equal(sources.length, 0);
    const book = await (await fetch(base + "/" + books[0].id)).json();
    assert.equal(book.acts.length, 0);
    assert.ok(book.reports.trial.every(a => a.net === 0));
    console.log("Empty ledger, no saved imports, all accounts at zero.");
  }
  await page.screenshot({path:"dashboard.png"});
  step = "Invoices";
  await openWorkflow(page, "invoices");
  if (previous) await page.getByText("INV-00022", {exact: false}).first().waitFor();
  else assert.equal(await page.getByText("INV-00022").count(), 0);
  console.log("Invoice list available.");
  step = "Import data";
  await page.goto(primary + "/settings/import-data");
  const f = page.frameLocator('#ledger-settings-frame');
  await button(f, "Import QuickBooks files").waitFor();
  await page.screenshot({path:"import.png"});
  console.log("QuickBooks import available.");
  if (process.argv[2]) {
    step = "File selection";
    await button(f, "Import QuickBooks files").click();
    const files = readdirSync(process.argv[2]).filter(name => !name.startsWith("."));
    assert.equal(files.length, 5);
    await f.locator('input[type="file"]').first().setInputFiles(
      files.map(name => resolve(process.argv[2], name)));
    await button(f, "Continue").click();
    step = "Company details";
    await f.getByLabel("Company name").fill("Northline Consulting");
    await f.getByLabel("QuickBooks company ID").fill("987654");
    await f.getByLabel("First date").fill("2026-01-01");
    await f.getByLabel("Last date").fill("2026-12-31");
    await f.locator('input[type="checkbox"]').last().check();
    const result = page.waitForResponse(res => res.url().endsWith("/imports/quickbooks-files"));
    await button(f, "Save and review files").click();
    step = "Review";
    const saved = await result;
    assert.equal(saved.status(), 200);
    const {fileReview} = await saved.json();
    assert.equal(fileReview.transactions, 6);
    console.log("Six transactions in the import review.");
    await button(f, "Verify for import").click();
    await button(f, "Create workspace from import").waitFor({timeout:90000});
    await page.screenshot({path:"verified.png"});
    console.log("Verification passed. Stopped before creating a second workspace.");
  }
} catch (error) {
  console.error(step, error.name, error.message.split("\n")[0].replace(/http\S+/g,"[local URL]"));
  await page.screenshot({path:"failure.png"});
  process.exitCode = 1;
} finally {
  await browser.close();
}
