// Northstar Studio, disposable browser. Never click Update view or write a record.
import assert from "node:assert/strict";
import { accountingLink } from "./accounting_link.mjs";
import fs from "node:fs";
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
const browser = await chromium.launch({ channel: "chrome" });
const p = await browser.newPage();
p.setDefaultTimeout(45000);
try {
  await p
    .goto(fs.readFileSync(0, "utf8").trim(), { waitUntil: "domcontentloaded" })
    .catch(() => {});
  await p
    .locator('[data-testid="workspace-dropdown"]')
    .first()
    .waitFor({ timeout: 25000 });
  const origin = new URL(p.url()).origin;
  // Removing the editable Type chip must never broaden the page itself.
  // Exercise the native cache too by switching between shared transaction views.
  for (const [slug, count] of Object.entries({
    invoices: 3,
    bills: 2,
    expenses: 8,
    "sales-receipts": 7,
    "payments-received": 1,
    "bill-payments": 0,
    estimates: 0,
    "purchase-orders": 0,
  })) {
    await (await accountingLink(p, slug)).click();
    const selector =
      'iframe[data-document-tools="summary"][data-section="' + slug + '"]';
    const metrics = p.frameLocator(selector).locator(".doc-metrics");
    const bar = p.locator(selector + " + div");
    const chip = bar.locator('[data-testid^="remove-icon-"]').first();
    const rows = p.locator("[data-selectable-id] .record-table-cell-display");
    await chip.waitFor();
    if (count) await rows.first().waitFor();
    const before = await metrics.innerText();
    const ids = () =>
      p
        .locator("[data-selectable-id]")
        .evaluateAll((nodes) =>
          nodes.map((row) => row.dataset.selectableId).sort(),
        );
    const initial = await ids();
    assert.equal(initial.length, count, slug);
    const read = p.waitForResponse((response) => {
      const req = response.request();
      if (req.url() !== origin + "/graphql" || req.method() !== "POST")
        return false;
      const { query, variables } = req.postDataJSON();
      return (
        query?.startsWith("query FindMany") &&
        variables?.limit > 1 &&
        / (transactions|ledgerSourceForms)\(/.test(query)
      );
    });
    await chip.click();
    const result = await (await read).json();
    const list = result.data.transactions || result.data.ledgerSourceForms;
    assert.equal(list.totalCount, count, slug);
    assert.deepEqual(
      list.edges.map((edge) => edge.node.id).sort(),
      initial,
      slug,
    );
    await bar.getByText("Reset", { exact: true }).waitFor();
    assert.deepEqual(await ids(), initial, slug);
    assert.equal(await metrics.innerText(), before, slug);
    await bar.getByText("Reset", { exact: true }).click();
    await chip.waitFor();
    console.log("PASS fixed page scope", slug, count);
  }
  let followUps = 0;
  await p.route(origin + "/graphql", async (route) => {
    const req = route.request();
    if (req.method() !== "POST") return route.continue();
    const body = req.postDataJSON();
    if (
      body.query?.startsWith("query FindManyTransactions") &&
      body.variables.filter?.entryKind
    ) {
      // Force actual cursor pagination with two existing bills, one per response.
      body.variables.limit = 1;
      if (body.variables.lastCursor && !body.query.includes("transactionTitle"))
        followUps++;
      const res = await route.fetch({ postData: body });
      return route.fulfill({ response: res });
    }
    return route.continue();
  });
  const frame = p.frameLocator("iframe[data-document-tools=summary]");
  const metrics = frame.locator(".doc-metrics");
  const cases = [
    [
      "sales-and-expenses",
      "Type",
      "Bill",
      ["$0.00", "$0.00", "$0.00", "$3,740.00"],
    ],
    [
      "sales-and-expenses",
      "Type",
      "NoMatchingType",
      ["$0.00", "$0.00", "$0.00", "$0.00"],
    ],
    [
      "chart-of-accounts",
      "Account name",
      "Checking",
      ["$57,130.50", "$0.00", "$0.00", "$0.00"],
    ],
    [
      "bank-transactions",
      "From/To",
      "Orbit",
      ["+$10,400.00", "$0.00", "+$10,400.00", "2"],
    ],
    [
      "reconcile",
      "Payee",
      "Orbit",
      ["+$10,400.00", "$0.00", "+$10,400.00", "2"],
    ],
    ["bills", "Vendor", "West End", ["$0.00", "$2,400.00", "$0.00", "$0.00"]],
  ];
  for (const [slug, field, value, expected] of cases) {
    await p.goto(origin + "/accounting/" + slug, {
      waitUntil: "domcontentloaded",
    });
    await metrics.waitFor();
    const before = await metrics.innerText();
    await p
      .locator("[data-selectable-id] .record-table-cell-display")
      .first()
      .waitFor();
    const add = p.getByText("Add filter", { exact: true }).first();
    if (await add.isVisible()) await add.click();
    else await p.getByText("Filter", { exact: true }).first().click();
    await p.getByText(field, { exact: true }).last().click();
    await p.keyboard.insertText(value);
    await p.keyboard.press("Enter");
    await frame.getByRole("group", { name: "Filtered totals" }).waitFor();
    const result = await metrics.locator("strong").allTextContents();
    console.log(slug, value, result);
    assert.deepEqual(result, expected);
    await p.getByText("Reset", { exact: true }).first().click();
    await frame.getByRole("group", { name: "Book totals" }).waitFor();
    assert.equal(await metrics.innerText(), before);
  }
  assert.ok(followUps > 0);
  console.log("Filter, zero matches, cursor pagination and reset passed.");
} finally {
  await browser.close();
}
