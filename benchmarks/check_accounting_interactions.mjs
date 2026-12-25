import { useWorkspaceSource } from "./workspace_source.mjs";
// Northstar Studio only. Disposable browser, no saved views or book writes.
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
import { accountingLink } from "./accounting_link.mjs";

const browser = await chromium.launch({ channel: "chrome" });
const p = await browser.newPage({ viewport: { width: 1273, height: 905 } });
await useWorkspaceSource(p);
p.setDefaultTimeout(18000);
const errors = [];
p.on("pageerror", (e) => errors.push(e.message));
const frame = p.frameLocator("iframe[data-document-tools=summary]");
const metrics = frame.locator(".doc-metrics");
const bar = p.locator("iframe[data-document-tools=summary] + div");
const grid = p.locator(".record-index-container-gater-for-drag-select");
const all = grid.locator("[role=checkbox]").first();
const rows = grid.locator("[data-selectable-id]");
const exportButton = frame.getByRole("button", { name: /Export.*CSV/ });
const settled = () =>
  p.evaluate(
    () =>
      new Promise((done) =>
        requestAnimationFrame(() => requestAnimationFrame(() => done())),
      ),
  );
async function ready(slug) {
  await p.waitForURL((url) => url.pathname === "/accounting/" + slug);
  await p
    .frameLocator(
      'iframe[data-document-tools=summary][data-section="' + slug + '"]',
    )
    .locator(".doc-metrics")
    .waitFor();
  await rows.first().waitFor();
  await settled();
}
async function nav(slug) {
  await (await accountingLink(p, slug)).click();
  await ready(slug);
}
async function selectAll() {
  const before = await metrics.innerText();
  await all.click();
  await p
    .getByText(/^[0-9,]+ selected$/)
    .first()
    .waitFor();
  await settled();
  assert.equal(await metrics.innerText(), before);
  return before;
}
async function clear(before) {
  await all.click();
  await p
    .getByText(/^[0-9,]+ selected$/)
    .first()
    .waitFor({ state: "hidden" });
  await settled();
  assert.equal(await metrics.innerText(), before);
}
async function download(count) {
  const [file] = await Promise.all([
    p.waitForEvent("download"),
    exportButton.click(),
  ]);
  const csv = fs.readFileSync(await file.path(), "utf8");
  const lines = csv.trim().split("\n").slice(1);
  assert.equal(lines.length, count);
  assert.equal(new Set(lines).size, count);
  return csv;
}
async function addFilter() {
  const add = bar.getByText("Add filter", { exact: true }).first();
  if (await add.isVisible()) await add.click();
  else await bar.getByText("Filter", { exact: true }).first().click();
}
async function filter(field, value) {
  await addFilter();
  await p.getByText(field, { exact: true }).last().click();
  await p.keyboard.insertText(value);
  await p.keyboard.press("Enter");
  await frame.getByRole("group", { name: "Filtered totals" }).waitFor();
}
async function reset() {
  await bar.getByText("Reset", { exact: true }).first().click();
  await frame.getByRole("group", { name: "Book totals" }).waitFor();
}
try {
  await p
    .goto(fs.readFileSync(0, "utf8").trim(), { waitUntil: "domcontentloaded" })
    .catch(() => {});
  await p
    .locator('[data-testid="workspace-dropdown"]')
    .first()
    .waitFor({ timeout: 45000 });
  const base = new URL(p.url()).origin;
  const sequence = [
    "invoices",
    "bills",
    "bank-transactions",
    "chart-of-accounts",
    "recurring",
    "reconcile",
    "reports",
  ];
  for (const slug of sequence) {
    await nav(slug);
    const before = await selectAll();
    if (slug === "invoices") await download(3);
    if (slug === "bills") await download(2);
    if (slug === "bank-transactions") {
      await download(17);
      await rows
        .filter({ hasText: "Site consultation" })
        .first()
        .getByRole("checkbox")
        .click();
      await frame.getByText("16 selected", { exact: true }).waitFor();
      assert.doesNotMatch(await download(16), /Site consultation/);
    }
    await clear(before);
    console.log("PASS selection and stable totals", slug);
  }
  for (const slug of sequence.slice(0, -1).reverse()) {
    await p.goBack({ waitUntil: "commit" });
    await ready(slug);
  }
  for (const slug of sequence.slice(1)) {
    await p.goForward({ waitUntil: "commit" });
    await ready(slug);
  }
  console.log("PASS Back and Forward");
  for (const title of [
    "Balance sheet",
    "Cash flow",
    "Custom detail",
    "Profit & loss",
    "Trial balance",
    "General ledger",
  ]) {
    await rows.getByText(title, { exact: true }).first().click();
    await frame.getByRole("heading", { name: title, exact: true }).waitFor();
    await frame.getByRole("button", { name: "View records" }).click();
    await metrics.waitFor();
  }
  console.log("PASS all six report rows");
  for (const [slug, column] of [
    ["bills", "Amount"],
    ["expenses", "Amount"],
    ["sales-and-expenses", "Money out"],
    ["bank-transactions", "Spent"],
    ["reconcile", "Payment"],
  ]) {
    await nav(slug);
    await filter(column, "0");
    await rows.first().waitFor({ state: "hidden" });
    await reset();
    await rows.first().waitFor();
    console.log("PASS signed numeric filter", slug);
  }
  await nav("bills");
  await bar.getByText("Sort", { exact: true }).first().click();
  await p.getByText("Amount", { exact: true }).last().click();
  // Virtualized rows move on screen without changing DOM order.
  await p.waitForFunction(() => {
    const y = (name) =>
      [...document.querySelectorAll("[data-selectable-id]")]
        .find((el) => el.innerText.includes(name))
        ?.getBoundingClientRect().y;
    return y("West End Offices") < y("Fieldwork Supply");
  });
  await reset();
  // Show both field groups and the advanced picker without menu scrolling.
  await p.setViewportSize({ width: 1273, height: 1450 });
  await addFilter();
  const advanced = p.getByText("Advanced filter", { exact: true }).last();
  await advanced.click();
  await p.getByText("Where", { exact: true }).last().waitFor();
  const vendor = p.getByText("Vendor", { exact: true });
  assert.ok((await vendor.count()) >= 2);
  await vendor.last().click();
  const search = p.getByPlaceholder("Search fields").last();
  await search.fill("Bill date");
  await p.getByText("Bill date", { exact: true }).nth(1).click();
  await search.waitFor({ state: "hidden" });
  assert.equal(await p.getByText("Bill date", { exact: true }).count(), 2);
  await p.keyboard.press("Escape");
  await p.setViewportSize({ width: 1273, height: 905 });
  console.log("PASS visual sort and advanced labels");

  await nav("bank-transactions");
  await filter("From/To", "Orbit");
  const filtered = await selectAll();
  assert.match(await download(2), /Orbit Architects/);
  await rows.first().getByRole("checkbox").click();
  await frame.getByText("1 selected", { exact: true }).waitFor();
  await frame.getByRole("button", { name: "View transaction" }).click();
  const detail = p.frameLocator("iframe[data-document-tools=form]");
  await detail
    .getByRole("button", { name: "Close", exact: true })
    .first()
    .click();
  await p
    .locator("iframe[data-document-tools=form]")
    .waitFor({ state: "detached" });
  await clear(filtered);
  await reset();
  console.log("PASS filtered CSV");

  // Expand a real list response in this tab only. The native count probe
  // returns one row. It must not start a second set of KPI pagination reads.
  const extra = Array.from({ length: 138 }, () => randomUUID());
  let followUps = 0;
  await p.route(base + "/graphql", async (route) => {
    const q = route.request().postDataJSON();
    if (!q?.query?.includes("transactions(")) return route.continue();
    if (q.variables.lastCursor) followUps++;
    const raw = structuredClone(q);
    delete raw.variables.lastCursor;
    raw.variables.limit = 60;
    const res = await route.fetch({ postData: raw });
    const body = await res.json();
    const data = body.data?.transactions;
    if (data?.totalCount === 22) {
      data.totalCount += extra.length;
      if (data.edges?.length === 22) {
        const first = data.edges[0];
        data.edges.push(
          ...extra.map((id, i) => ({
            ...first,
            node: {
              ...first.node,
              id,
              position: 500 + i,
              transactionTitle: "Sample client " + i,
              name: "INV-" + (22000 + i),
            },
          })),
        );
        const start = Number(q.variables.lastCursor?.slice(4) || 0);
        const end = Math.min(start + q.variables.limit, data.totalCount);
        data.edges = data.edges.slice(start, end);
        data.edges.forEach(
          (edge, i) => (edge.cursor = "page" + (start + i + 1)),
        );
        data.pageInfo.hasNextPage = end < data.totalCount;
        data.pageInfo.endCursor = "page" + end;
      }
    }
    return route.fulfill({ response: res, json: body });
  });
  let missingLastRow = false;
  await p.route("**/api/books/*?native=true", async (route) => {
    const res = await route.fetch();
    const book = await res.json();
    const first = book.acts.find(
      (a) => a.party === "Elm House" && a.kind === "Invoice",
    );
    assert.ok(first);
    book.acts.push(
      ...extra.map((recordId, i) => ({
        ...first,
        id: 600 + i,
        recordId,
        party: "Sample client " + i,
        num: "INV-" + (22000 + i),
      })),
    );
    if (missingLastRow) book.acts.pop();
    return route.fulfill({ response: res, json: book });
  });
  await p.setViewportSize({ width: 1200, height: 660 });
  const slug = "sales-and-expenses";
  await p.goto(base + "/accounting/" + slug, { waitUntil: "domcontentloaded" });
  await ready(slug);
  const before = await selectAll();
  await frame
    .getByText("Export 160 selected to CSV", { exact: true })
    .waitFor();
  assert.ok((await rows.count()) < 160);
  assert.match(await download(160), /Sample client 137/);
  assert.equal(followUps, 0);
  await clear(before);
  console.log("PASS 160 unique CSV rows including offscreen results");
  missingLastRow = true;
  await p.reload({ waitUntil: "domcontentloaded" });
  await ready(slug);
  await selectAll();
  await frame.getByText(/verify every selected row/).waitFor();
  assert.equal(await exportButton.count(), 0);
  console.log("PASS incomplete book blocks export");
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
