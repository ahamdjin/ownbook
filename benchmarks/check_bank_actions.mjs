// Disposable browser session. Never submit a form or change the current book.
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
import fs from "node:fs";
import assert from "node:assert/strict";
const browser = await chromium.launch({ channel: "chrome" });
const p = await browser.newPage({ viewport: { width: 1273, height: 905 } });
p.setDefaultTimeout(9000);
const shot = async (name) => {
  if (process.env.SHOTS)
    await p.screenshot({ path: process.env.SHOTS + "/" + name + ".png" });
};
const btn = (name) => p.getByRole("button", { name, exact: true });
p.on("pageerror", (e) => console.log(e.message.slice(0, 120)));
try {
  await p
    .goto(fs.readFileSync(0, "utf8").trim(), { waitUntil: "domcontentloaded" })
    .catch(() => {});
  await p
    .locator('[data-testid="workspace-dropdown"]')
    .first()
    .waitFor({ timeout: 22000 });
  const origin = new URL(p.url()).origin;
  await p.goto(origin + "/accounting/bank-transactions", {
    waitUntil: "domcontentloaded",
  });
  // Northstar Studio sample only. Never submit a correction.
  const table = p.locator('[id^="record-table-ledgerBankLines-"]').first();
  await table.getByText("Orbit Architects", { exact: true }).first().waitFor();
  const headers = (
    await table.locator(".header-cell").allTextContents()
  ).filter(Boolean);
  assert.deepEqual(headers, [
    "Date",
    "Bank description",
    "Spent",
    "Received",
    "From/To",
    "Category",
    "Status",
  ]);
  assert.equal(
    await table.getByText("Site consultation", { exact: true }).count(),
    1,
  );
  const incoming = table.locator('[data-bank-tone="green"]').first(),
    outgoing = table.locator('[data-bank-tone="red"]').first();
  await outgoing.waitFor();
  assert.equal(await incoming.innerText(), "+$1,750.00");
  assert.equal(await outgoing.innerText(), "−$315.50");
  await table.getByText("Open", { exact: true }).first().waitFor();
  await shot("register");
  const boxes = table.locator("[data-selectable-id] [role=checkbox]");
  const toolbar = p.frameLocator("iframe[data-document-tools=summary]");
  const voidAction = toolbar.getByText("Void transaction", { exact: true });
  await boxes.first().click();
  await voidAction.waitFor();
  await boxes.nth(1).click();
  await toolbar.getByText("2 selected", { exact: true }).waitFor();
  assert.equal(await voidAction.count(), 0);
  const [download] = await Promise.all([
    p.waitForEvent("download"),
    toolbar.getByText("Export CSV", { exact: true }).click(),
  ]);
  const csv = fs.readFileSync(await download.path(), "utf8");
  assert.ok(
    csv.includes("Orbit Architects") && csv.includes("Fieldwork Supply"),
  );
  assert.equal(csv.trim().split("\n").length, 3);
  await boxes.nth(1).click();
  await voidAction.waitFor();
  await shot("selected");
  await voidAction.click();
  const form = p.frameLocator("iframe[data-document-tools=form]");
  await form.getByText("Reason").first().waitFor();
  assert.ok((await form.locator("body").innerText()).includes("SALE-00021"));
  await shot("confirm-bank");
  console.log(
    "PASS bank amounts, layout, multi-selection CSV and void confirmation",
  );
} finally {
  await browser.close();
}
