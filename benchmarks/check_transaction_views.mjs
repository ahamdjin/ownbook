import { openWorkflow } from "./accounting_link.mjs";
// Use the launcher's one-time sign-in through stdin, as in check_settings_navigation.
import fs from "node:fs";
import assert from "node:assert/strict";
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({ viewport: { width: 1273, height: 905 } });
page.setDefaultTimeout(20000);
try {
  await page.goto(fs.readFileSync(0, "utf8").trim(), {
    waitUntil: "domcontentloaded",
  });
  await page.locator('[data-testid="workspace-dropdown"]').first().waitFor();
  await page.goto("http://127.0.0.1:8317/twenty/transactions");
  const f = page;
  const btn = (name) => f.getByRole("button", { name, exact: true });
  const shot = (name) =>
    page.screenshot({ path: "data/integration/site-" + name + ".png" });
  await btn("Filter").waitFor();
  const rows = f.locator("tbody tr");
  const filter = async (label, name) => {
    await f.getByRole("button", { name: /^Filter/ }).click();
    const menu = f.locator('[aria-label="Transaction filters"]').first();
    if (label === "Transaction type") {
      await menu.getByLabel("Search fields").fill("trans");
      assert.equal(await menu.getByText("Account", { exact: true }).count(), 0);
    }
    await menu.getByText(label, { exact: true }).first().click();
    if (name) await menu.getByText(name, { exact: true }).last().click();
  };
  const show = (label) =>
    f
      .locator('[aria-label="Display options"]')
      .getByText(label, { exact: true });
  const escape = async () => {
    await page.keyboard.press("Escape");
    await f
      .locator(
        '[aria-label="Transaction filters"]:visible,[aria-label="Display options"]:visible',
      )
      .first()
      .waitFor({ state: "hidden" });
  };
  const shots = process.env.SHOTS;
  if (shots) await shot("sales");
  assert.equal(await rows.count(), 22);

  await filter("Transaction type", "Invoice");
  assert.equal(await rows.count(), 3);
  await filter("Account", "Accounts receivable");
  await filter("Name", "Cedar & Finch");
  await filter("Status", "Overdue");
  await filter("Amount");
  await f.getByLabel("Minimum amount").fill("6450");
  await f.getByLabel("Maximum amount").fill("6450.00");
  await escape();
  await filter("Date range");
  const date = await rows.first().locator("td").nth(1).innerText();
  const day = new Date(date + " 12:00:00 GMT").toISOString().slice(0, 10);
  await f.getByLabel("From", { exact: true }).fill(day);
  await f.getByLabel("Through", { exact: true }).fill(day);
  assert.equal(await rows.count(), 1);
  assert.match(await rows.innerText(), /INV-00014/);
  assert.equal(
    await f.locator(".cash-controls .collect b").innerText(),
    "$3,950.00",
  );
  if (shots) await shot("filter");
  await escape();
  await filter("Amount");
  await f.getByLabel("Maximum amount").fill("6449.99");
  await escape();
  assert.equal(await rows.count(), 0);
  await btn("Clear filters").click();
  assert.equal(await rows.count(), 22);
  console.log("PASS combined filters, boundaries, partial balance and reset");
  await btn("Display").click();
  await show("Money in").click();
  await show("Overdue invoices").click();
  await show("Due date").click();
  await show("Memo").click();
  if (shots) await shot("display");
  await escape();
  const overdue = f
    .locator(".document-summary button")
    .filter({ hasText: "Overdue invoices" });
  await overdue.click();
  assert.equal(await rows.count(), 1);
  await overdue.click();
  await f.getByLabel("Rows per page").click();
  await f.getByRole("option", { name: "10", exact: true }).click();
  assert.equal(await rows.count(), 10);
  await btn("Next page").click();
  await btn("Next page").click();
  assert.equal(await rows.count(), 2);
  assert.ok(await btn("Next page").isDisabled());
  await f.getByLabel("Search", { exact: true }).fill("INV-00014");
  assert.equal(await rows.count(), 1);
  await page.reload();
  await btn("Display").waitFor();
  assert.equal(await rows.count(), 10);
  assert.ok(!(await f.locator(".cash-controls .received").count()));
  assert.ok(!(await f.getByRole("columnheader", { name: "Due date" }).count()));
  assert.ok(await f.getByRole("columnheader", { name: "Memo" }).isVisible());
  await btn("Display").click();
  await btn("Restore defaults").click();
  assert.equal(await rows.count(), 22);
  console.log(
    "PASS pagination, search reset, persistent columns and summary choices",
  );
  await page.goto("http://127.0.0.1:8325/accounting/sales-and-expenses");
  await page.getByText("Filter", { exact: true }).first().click();
  await page.getByText("Visible fields", { exact: true }).first().waitFor();
  await page.getByText("Elm House", { exact: true }).first().waitFor();
  await page.keyboard.press("Escape");
  console.log("PASS native Twenty record filters and projected transactions");
  for (const [slug, message] of [
    ["estimates-and-orders", "No matching forms"],
    ["employees-and-time", /No employees|No matching records/],
    ["opening-inventory", "No opening inventory"],
  ]) {
    await openWorkflow(page, slug);
    await page.waitForURL((url) => url.pathname === "/accounting/" + slug);
    const child = page
      .frameLocator('iframe[src$="&view=' + slug + '"]')
      .first();
    await child.getByText(message).first().waitFor();
    assert.equal(await child.getByRole("tab").count(), 0);
    assert.equal(await child.locator(".cash-controls").count(), 0);
    await page.reload();
    await child.locator('[aria-controls="accounting-workflow"]').click();
    await child.getByText(message).first().waitFor();
    console.log("PASS", slug, "and reload");
  }
  // Read-only synthetic stress case. Only modify responses inside this browser.
  await page.route("**/api/books/*", async (route) => {
    if (route.request().method() !== "GET") return route.abort();
    const response = await route.fetch();
    const book = await response.json();
    if (!book.acts?.length) return route.fulfill({ response });
    book.customFields = [
      { id: "zone", label: "Region", active: true, column: true },
    ];
    const template = book.acts[0];
    book.acts = Array.from({ length: 5000 }, (_, i) => ({
      ...template,
      id: i + 1,
      party: "Customer " + i,
      detail: {
        ...template.detail,
        custom: {
          zone: { label: "Region", value: i === 4999 ? "South" : "North" },
        },
      },
    }));
    book.sourceForms = [
      {
        id: 1,
        title: "Estimate QA",
        party: "Customer QA",
        links: [],
        categories: [],
        day: book.today,
      },
    ];
    book.openingStock = [
      {
        id: 1,
        day: book.today,
        name: "Test product",
        quantity: "3",
        value: "5.50",
      },
    ];
    book.sourceEmployees = [
      { id: 1, name: "Employee QA", sourceId: "30", active: true },
    ];
    book.sourceTime = [];
    book.workforceSummary = { incomplete: [], employees: 1, entries: 0 };
    await route.fulfill({ response, json: book });
  });
  await page.goto("http://127.0.0.1:8317/twenty/transactions");
  await f.getByText("1–50 of 5000", { exact: true }).waitFor();
  assert.equal(await rows.count(), 50);
  await filter("Custom field", "Region");
  await filter("Value contains");
  await f.getByLabel("Value contains", { exact: true }).fill("Sou");
  await escape();
  assert.equal(await rows.count(), 1);
  assert.match(await rows.innerText(), /Customer 4999/);
  await btn("Clear filters").click();
  await filter("Name");
  await f.getByLabel("Search Name", { exact: true }).fill("Customer 4999");
  await f
    .locator('[aria-label="Transaction filters"]')
    .getByText("Customer 4999", { exact: true })
    .click();
  assert.equal(await rows.count(), 1);
  console.log(
    "PASS 5000 synthetic rows, custom value and name search beyond the first page",
  );
  await page.goto("http://127.0.0.1:8325/accounting/sales-and-expenses");
  for (const [slug, text] of [
    ["estimates-and-orders", "Estimate QA"],
    ["employees-and-time", "Employee QA"],
    ["opening-inventory", "Test product"],
  ]) {
    await openWorkflow(page, slug);
    await page
      .frameLocator('iframe[src$="&view=' + slug + '"]')
      .first()
      .getByText(text, { exact: true })
      .waitFor();
  }
  console.log("PASS synthetic imported records on all three pages");
} catch (e) {
  await page.screenshot({ path: "data/integration/site-failed.png" });
  throw e;
} finally {
  await browser.close();
}
