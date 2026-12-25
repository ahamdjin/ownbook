import { accountingLink } from "./accounting_link.mjs";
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
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const slugs = [
    "sales-and-expenses",
    "invoices",
    "bills",
    "recurring",
    "bank-transactions",
    "reconcile",
    "chart-of-accounts",
    "reports",
    "planning",
    "portfolio",
    "estimates-and-orders",
    "employees-and-time",
    "opening-inventory",
    "import-data",
  ];
  const text = (name) => page.getByText(name, { exact: true }).first();
  const action = (slug) => page.locator('[data-ledger-action="' + slug + '"]');
  for (const slug of slugs) {
    await (await accountingLink(page, slug)).click();
    await page.waitForURL((url) => url.pathname === "/accounting/" + slug);
    if (slug === "import-data") {
      const frame = page.frameLocator('iframe[data-document-tools="summary"][data-section="import-data"]');
      await frame.getByRole("button", {name: "View imported records"}).click();
    }
    await text("Filter").waitFor();
    await text("Sort").waitFor();
    await text("Options").waitFor();
    if (["invoices", "bills"].includes(slug)) {
      await page
        .frameLocator('iframe[data-document-tools="summary"]')
        .getByRole("button", {
          name: slug === "invoices" ? "New invoice" : "New bill",
          exact: true,
        })
        .waitFor();
      assert.equal(await action(slug).count(), 0);
      console.log(slug, "embedded actions");
    } else {
      assert.equal(await action(slug).count(), 0);
      const f = page.frameLocator(
        'iframe[data-document-tools="summary"][data-section="' + slug + '"]',
      );
      await f.locator(".document-tools").waitFor();
      if (slug === "sales-and-expenses") {
        await f.getByText("$11,950.00", { exact: true }).waitFor();
        const table = page.locator('[id^="record-table-transactions-"]');
        await table.locator("[data-bank-currency]").first().waitFor({state:"attached"});
        const headers = await table.locator(".header-cell").allTextContents();
        assert.deepEqual(
          headers
            .map((h) => h.trim())
            .filter(Boolean)
            .slice(0, 4),
          ["Date", "Type", "Name", "Money in"],
        );
        assert(!headers.includes("Document"));
        assert.equal(await text("INV-00014").count(), 0);
        await text("Options").click();
        await text("Fields").click();
        await text("Hidden Fields").click();
        await page
          .getByText(/^Document$/)
          .last()
          .waitFor();
        await page.keyboard.press("Escape");
        await page.keyboard.press("Escape");
        await page.keyboard.press("Escape");
        const column = (value) =>
          table.locator(".record-table-cell-display").filter({hasText:value}).first().evaluate(
            (el) =>
              el.closest("[data-record-table-col]").dataset.recordTableCol,
          );
        assert.equal(await column("+$1,750.00"), "3");
        assert.equal(await column("−$315.50"), "4");
        assert.equal(await column("$3,950.00"), "5");
        await page.setViewportSize({ width: 952, height: 905 });
        await page.waitForTimeout(350);
        await page.screenshot({
          path: "data/integration/site-transactionsInline.png",
        });
        await page.setViewportSize({ width: 1273, height: 905 });
        await f.getByRole("button", { name: "Create", exact: true }).click();
        const form = page.frameLocator('iframe[data-document-tools="form"]');
        await form.getByText("Invoice from opportunity").waitFor();
        await form.getByRole("button", { name: "Close", exact: true }).click();
        const row = page
          .locator('[data-testid^="row-id-"]')
          .filter({ hasText: "Fieldwork Supply" })
          .filter({ hasText: "$315.5" })
          .first();
        await row.getByRole("checkbox").first().click();
        const csv = page.waitForEvent("download");
        await f
          .getByRole("button", { name: "Export 1 selected to CSV" })
          .click();
        const output = fs.readFileSync(await (await csv).path(), "utf8");
        assert(
          output.includes("Money out") &&
            output.includes("-315.5") &&
            !output.includes("INV-00014"),
        );
        await row.getByRole("checkbox").first().click();
        await row.locator("[data-bank-tone=red]").first().click();
        const panel = page.frameLocator('[data-document-tools="panel"]');
        await panel.getByText("Money out", { exact: true }).waitFor();
        await panel.getByText(/EXP-00020/).waitFor();
        await panel.getByRole("button", { name: "Duplicate expense" }).click();
        await form.getByText("Total $315.50").waitFor();
        await form.getByRole("button", { name: "Close", exact: true }).click();
        await page
          .locator('iframe[data-document-tools="form"]')
          .waitFor({ state: "detached" });
        await panel
          .getByRole("button", { name: "Details", exact: true })
          .click();
        await form.getByRole("button", { name: "Close", exact: true }).click();
        await page.keyboard.press("Escape");
        console.log("PASS transaction CSV and expense details");
      } else {
        const toggle = f.locator('[aria-controls="accounting-workflow"]');
        await toggle.click();
        await f.locator("#accounting-workflow").waitFor();
        await page.locator("iframe[data-expanded]").waitFor();
        if (slug === "chart-of-accounts")
          await page.screenshot({
            path: "data/integration/site-accountsInline.png",
          });
        await toggle.click();
        await f.locator("#accounting-workflow").waitFor({ state: "hidden" });
        await text("Filter").waitFor();
        if (slug === "chart-of-accounts") {
          await f
            .getByRole("button", { name: "New account", exact: true })
            .click();
          const form = page.frameLocator('iframe[data-document-tools="form"]');
          await form
            .getByRole("button", { name: "Close", exact: true })
            .click();
          await text("Checking").click();
          await page
            .frameLocator('[data-document-tools="panel"]')
            .getByRole("button", { name: "Edit account" })
            .click();
          await form
            .getByRole("button", { name: "Close", exact: true })
            .click();
          await page.keyboard.press("Escape");
          console.log("PASS new account and edit account dialogs");
        }
        assert.equal(new URL(page.url()).pathname, "/accounting/" + slug);
      }
      console.log(slug, "on-page actions");
    }
    if (slug === "bills" && process.env.SAMPLE_BOOK !== "0") {
      const menu = (name) => page.getByText(name, { exact: true }).last();
      await text("BILL-00016").waitFor();
      await text("BILL-00019").waitFor();
      await text("Options").click();
      await menu("Fields").click();
      await menu("Outstanding").waitFor();
      await page.keyboard.press("Escape");
      await page.keyboard.press("Escape");
      await text("Sort").click();
      await menu("Ascending").click();
      await menu("Descending").click();
      await menu("Memo").click();
      await page.waitForFunction(() => {
        // Twenty virtualizes and repositions rows. DOM order can stay unchanged.
        const y = (id) =>
          [...document.querySelectorAll("*")]
            .find(
              (node) =>
                node.childElementCount === 0 &&
                node.textContent === id &&
                node.getBoundingClientRect().height > 0,
            )
            ?.getBoundingClientRect().top;
        return y("BILL-00019") < y("BILL-00016");
      });
      await text("Filter").click();
      await menu("Document").click();
      await page.getByPlaceholder("Document", { exact: true }).fill("00019");
      await page.keyboard.press("Enter");
      await text("BILL-00016").waitFor({ state: "hidden" });
      await text("BILL-00019").waitFor();
      await text("Reset").click();
      await text("BILL-00016").waitFor();
      console.log("Bills sorted, filtered, then reset");
      await page.screenshot({ path: "data/integration/site-nativeBills.png" });
    }
  }
  assert.deepEqual(errors, []);
  console.log("Native lists and inline actions passed");
} catch (error) {
  await page.screenshot({ path: "data/integration/site-nativeError.png" });
  console.log(new URL(page.url()).pathname);
  throw error;
} finally {
  await browser.close();
}
