// Disposable browser session. Never submit a form or change the current book.
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
import { addSamples, samples } from "./accounting_samples.mjs";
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
  const views = {
    "sales-and-expenses": [
      "Date",
      "Type",
      "Name",
      "Money in",
      "Money out",
      "Open balance",
      "Status",
    ],
    "chart-of-accounts": [
      "Account name",
      "Account type",
      "Detail type",
      "Balance",
    ],
    reconcile: [
      "Date",
      "Payee",
      "Description",
      "Account",
      "Payment",
      "Deposit",
      "Status",
    ],
    "bank-transactions": [
      "Date",
      "Bank description",
      "Spent",
      "Received",
      "From/To",
      "Category",
      "Status",
    ],
    invoices: [
      "Invoice date",
      "Customer",
      "Due date",
      "Amount",
      "Balance due",
      "Status",
    ],
    bills: [
      "Bill date",
      "Vendor",
      "Due date",
      "Amount",
      "Balance due",
      "Status",
    ],
    expenses: ["Payee", "Date", "Memo", "Amount"],
    "payments-received": ["Customer", "Date", "Memo", "Amount"],
    "sales-receipts": ["Customer", "Date", "Memo", "Amount"],
    "bill-payments": ["Vendor", "Date", "Memo", "Amount"],
    estimates: ["Estimate no.", "Date", "Customer", "Amount", "Status"],
    "purchase-orders": ["Order no.", "Date", "Vendor", "Amount", "Status"],
    "estimates-and-orders": ["Date", "Type", "Name", "Amount", "Status"],
    recurring: [
      "Template name",
      "Type",
      "Frequency",
      "Next run",
      "Amount",
      "Status",
    ],
    planning: ["Name", "Type", "Period", "Amount", "Status"],
    reports: ["Report", "Category", "Period"],
    portfolio: [
      "Symbol",
      "Type",
      "Units",
      "Quote date",
      "Market value",
      "Cost basis",
      "Realized",
    ],
    "employees-and-time": [
      "Date",
      "Name",
      "Type",
      "Customer",
      "Time (sec)",
      "Status",
    ],
    "opening-inventory": ["Product", "SKU", "Quantity", "Asset value", "Date"],
  };
  const simulate = process.env.ACCOUNTING_SAMPLES === "1";
  if (simulate) await addSamples(p, origin);
  const failures = [];
  for (const [slug, expected] of Object.entries(views)) {
    if (simulate && !samples[slug]) continue;
    try {
      await p.goto(origin + "/accounting/" + slug, {
        waitUntil: "domcontentloaded",
      });
      await btn("Options").first().waitFor({ timeout: 15000 });
      await p
        .locator("iframe[data-document-tools=summary]")
        .waitFor({ state: "attached" });
      const frame = p.frameLocator("iframe[data-document-tools=summary]");
      const metrics = frame.locator(".doc-metrics");
      await metrics.waitFor();
      const headers = p.locator(".header-cell");
      if (!(await headers.count())) {
        await p
          .getByText(/Nothing to|No .* yet|No .*found/i)
          .first()
          .waitFor();
        assert.ok(
          !simulate && !["recurring", "invoices"].includes(slug),
          "Expected rows",
        );
        console.log(slug, "empty");
      } else {
        await headers.filter({ hasText: expected[0] }).first().waitFor();
        const actual = (await headers.allTextContents())
          .map((x) => x.trim())
          .filter(Boolean);
        console.log(slug, actual.join(" | "));
        assert.deepEqual(actual, expected);
        if (simulate) {
          await p
            .locator("[data-selectable-id] .record-table-cell-display")
            .first()
            .waitFor();
          if (samples[slug][2].length)
            await p
              .locator("[data-bank-currency]")
              .first()
              .waitFor({ state: "attached" });
        }
        const cells = p.locator(".table-cell .record-table-cell-display");
        if (
          [
            "chart-of-accounts",
            "sales-and-expenses",
            "reconcile",
            "bank-transactions",
            "invoices",
            "recurring",
            "bills",
            "expenses",
            "payments-received",
            "sales-receipts",
          ].includes(slug)
        ) {
          await cells
            .locator("[data-bank-currency]")
            .first()
            .waitFor({ state: "attached" });
        } else if (
          expected.some((name) =>
            ["Amount", "Asset value", "Market value"].includes(name),
          )
        ) {
          await cells
            .locator("[data-bank-currency]")
            .or(p.getByText(/^No .* (records|yet|found)/i))
            .first()
            .waitFor({ state: "attached" });
        }
        const amounts = await cells.evaluateAll((nodes) =>
          nodes.flatMap((cell) => {
            const symbol = cell.querySelector("span");
            if (!["$", "€"].includes(symbol?.textContent)) return [];
            return [
              {
                text: cell.innerText.trim(),
                tone: cell.dataset.bankTone,
                color: getComputedStyle(symbol.parentElement).color,
              },
            ];
          }),
        );
        if (simulate)
          assert.deepEqual(
            amounts.map((a) => a.text).sort(),
            [...samples[slug][2]].sort(),
          );
        for (const { text, tone, color } of amounts) {
          if (text === "$0.00") {
            assert.equal(tone, undefined);
            continue;
          }
          assert.match(text, /^[+−][$€][\d,]+\.\d{2}$/);
          const positive = text.startsWith("+");
          assert.equal(tone, positive ? "green" : "red");
          const [red, green] = color
            .slice(color.indexOf("(") + 1)
            .replace(/^display-p3 /, "")
            .match(/[\d.]+/g)
            .map(Number);
          assert.ok(positive ? green > red : red > green, text + " " + color);
        }
        if (slug === "invoices") {
          assert.equal(
            await p.getByText("Deleted at", { exact: true }).count(),
            0,
          );
          assert.ok(amounts.some((a) => a.text === "+$4,800.00"));
        }
        if (slug === "recurring")
          assert.ok(amounts.some((a) => a.text === "−$89.00"));
        if (slug === "sales-and-expenses") {
          assert.ok(
            amounts.some((a) => a.text === "−$2,400.00"),
            "Bill balance should be negative",
          );
          assert.ok(
            amounts.some((a) => a.text === "+$4,800.00"),
            "Invoice balance should be positive",
          );
        }
        if (
          ["bills", "bill-payments", "expenses", "purchase-orders"].includes(
            slug,
          )
        )
          assert.ok(
            amounts.every((a) => a.tone !== "green"),
            "Payables must not look like income",
          );
        if (slug === "chart-of-accounts") {
          assert.deepEqual(
            new Set(amounts.map((a) => a.tone)),
            new Set(["red", "green", undefined]),
          );
        }
        console.log(slug, amounts.length, "currency cells checked");
      }
      if (!simulate) {
        // Exercise zero results and reset through each summary's event boundary.
        const setScope = (ids) =>
          p
            .locator("iframe[data-document-tools=summary]")
            .evaluate(
              (frame, ids) =>
                frame.contentWindow.postMessage(
                  { type: "ledger:scope", state: "ready", ids },
                  new URL(frame.src).origin,
                ),
              ids,
            );
        const before = await metrics.innerText();
        assert.equal(await metrics.locator("strong").count(), 4);
        await setScope([]);
        await frame.getByRole("group", { name: "Filtered totals" }).waitFor();
        for (const value of await metrics.locator("strong").allTextContents())
          assert.match(value, /^(?:—|0|\$0\.00)$/);
        await setScope(null);
        await frame.getByRole("group", { name: "Book totals" }).waitFor();
        assert.equal(await metrics.innerText(), before);
      }
      if (["sales-and-expenses", "recurring"].includes(slug)) {
        // Suppress the Type header only in this disposable document.
        const expected = await p
          .locator("[data-bank-tone=red]:has([data-bank-currency])")
          .allInnerTexts();
        assert.ok(expected.length);
        await headers
          .getByText("Type", { exact: true })
          .first()
          .evaluate((el) => (el.textContent = "Hidden"));
        await p.evaluate(
          () =>
            new Promise((done) =>
              requestAnimationFrame(() => requestAnimationFrame(() => done())),
            ),
        );
        assert.deepEqual(
          await p
            .locator("[data-bank-tone=red]:has([data-bank-currency])")
            .allInnerTexts(),
          expected,
        );
      }
      if (simulate && slug === "portfolio") {
        const signs = await metrics
          .locator("strong")
          .evaluateAll((nodes) =>
            nodes.slice(2).map((el) => [el.innerText, el.style.color]),
          );
        assert.deepEqual(signs, [
          ["−$6.55", "var(--out)"],
          ["−$6.55", "var(--out)"],
        ]);
      }
      await shot(slug);
      await btn("Options").first().click();
      await p.keyboard.press("Escape");
    } catch (error) {
      console.log("FAIL", slug, error.message.slice(0, 200));
      failures.push(slug);
      await shot(slug);
    }
  }
  assert.deepEqual(failures, []);
} finally {
  await browser.close();
}
