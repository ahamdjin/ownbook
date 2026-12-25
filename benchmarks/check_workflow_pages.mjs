// Pipe a one-time local Twenty login URL on stdin. No writes to existing books.
import { registry, useWorkspaceSource } from "./workspace_source.mjs";
import { accountingLink } from "./accounting_link.mjs";
import fs from "node:fs";
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
import assert from "node:assert/strict";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({ viewport: { width: 1273, height: 905 } });
await useWorkspaceSource(page);
page.setDefaultTimeout(20000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const visit = async (slug) => {
  await (await accountingLink(page, slug)).click();
  await page.waitForURL((url) => url.pathname === "/accounting/" + slug);
};
const snap = async (slug) => {
  if (process.env.NAV_SCREENSHOTS)
    await page.screenshot({
      path: process.env.NAV_SCREENSHOTS + "/" + slug + ".png",
    });
};
const editor = page.frameLocator('iframe[data-document-tools="form"]');
let step = "login";
try {
  await page.goto(fs.readFileSync(0, "utf8").trim(), {
    waitUntil: "domcontentloaded",
  });
  await page.locator('[data-testid="workspace-dropdown"]').first().waitFor();
  step = "import-data";
  await page.goto(registry.defaultHost + "/settings/import-data", { waitUntil: "domcontentloaded" });
  const imports = page.frameLocator("#ledger-settings-frame");
  for (const name of [
    "Import QuickBooks files",
    "QuickBooks Online",
    "Xero",
    "Restore a backup ZIP",
    "Products and services",
  ])
    await imports.getByRole("button", { name, exact: true }).waitFor();
  await imports.getByText("Where is your data?", { exact: true }).waitFor();
  assert.equal(await imports.getByText(/Alpha ·/).count(), 0);
  await imports.getByText("Checking saved imports…").waitFor({ state: "hidden" });
  await snap(step);
  await imports.getByRole("button", { name: "Xero", exact: true }).click();
  await imports.getByText("Import Xero files", { exact: true }).waitFor();
  await snap("xero");
  await imports.getByRole("button", { name: "Import data", exact: true }).click();
  console.log("PASS Xero navigation");
  await page.goto(registry.defaultHost + "/accounting/overview", { waitUntil: "domcontentloaded" });
  await page.locator('[data-testid="workspace-dropdown"]').first().waitFor();
  // Visit mature tabs before opening the opt-in Alpha folder.
  const ordered = [...registry.workflows].sort((a, b) => Number(a.source) - Number(b.source));
  for (const {slug, label: button, kind} of ordered) {
    step = slug;
    await visit(slug);
    const frame = page.frameLocator(
      'iframe[data-document-tools="summary"][data-section="' + slug + '"]',
    );
    const action = frame
      .last()
      .getByRole("button", { name: button, exact: true });
    await action.waitFor();
    if (button === "Import data")
      await frame
        .last()
        .getByText(/^Alpha ·/)
        .waitFor();
    if (slug === "bill-payments") {
      await page.getByText("Alpha mode", { exact: true }).first().waitFor();
      await page
        .locator('a[href="/accounting/products-and-services"]')
        .first()
        .waitFor();
      assert.equal(await page.locator('a[href="/accounting/import-data"]:visible').count(), 0);
      for (const hidden of [
        "estimates",
        "purchase-orders",
        "opening-inventory",
        "inventory-counts",
        "estimates-and-orders",
      ]) {
        assert.equal(
          await page
            .locator('a[href="/accounting/' + hidden + '"]')
            .first()
            .isVisible(),
          false,
          hidden,
        );
      }
      await snap("core-sidebar");
      console.log("PASS Alpha collapsed on core pages");
    }
    await page.getByText("Options", { exact: true }).first().waitFor();
    await page
      .getByRole("button", { name: new RegExp("Type.*" + kind) })
      .first()
      .waitFor();
    await snap(slug);
    if (button !== "Import data") {
      await action.click();
      await editor.locator("dialog[open]").waitFor();
      await editor
        .getByRole("button", { name: "Close", exact: true })
        .first()
        .click();
      await page
        .locator('iframe[data-document-tools="form"]')
        .waitFor({ state: "detached" });
    } else if (process.env.SAMPLE_BOOK === "0") {
      const chip = page.locator('a[href^="/object/ledgerSourceForm/"]').first();
      await chip.waitFor();
      await chip.click();
      await editor.getByText(/QuickBooks · ID/).waitFor();
      await editor
        .getByRole("button", { name: "Close", exact: true })
        .first()
        .click();
      console.log("PASS source document", slug);
    }
    console.log("PASS", slug);
  }
  for (const [slug, title] of [
    ["products-and-services", "Products & services"],
    ["inventory-counts", "Inventory counts"],
  ]) {
    step = slug;
    await visit(slug);
    const pageFrame = page.frameLocator(
      'iframe[src*="transactions?view=' + slug + '"]',
    );
    await pageFrame
      .getByRole("heading", {
        name: title,
        exact: slug !== "products-and-services",
      })
      .waitFor();
    await snap(slug);
    if (slug === "inventory-counts")
      await pageFrame.getByText(/^Alpha ·/).waitFor();
    if (slug === "products-and-services") {
      await pageFrame
        .getByRole("button", { name: "New product or service", exact: true })
        .click();
      await pageFrame.getByLabel("Unit price", { exact: true }).waitFor();
      await pageFrame
        .getByRole("button", { name: "Cancel", exact: true })
        .click();
    }
    console.log("PASS", slug);
  }
  for (const slug of ["opening-inventory", "estimates-and-orders"]) {
    step = slug;
    await visit(slug);
    await page
      .frameLocator(
        'iframe[data-document-tools="summary"][data-section="' + slug + '"]',
      )
      .last()
      .getByText(/Alpha ·/)
      .waitFor();
    await snap(slug);
    console.log("PASS Alpha label", slug);
  }
  if (process.env.SAMPLE_BOOK !== "0") {
    step = "compact";
    await visit("invoices");
    await page.setViewportSize({ width: 746, height: 905 });
    await page.getByText("Cedar & Finch", { exact: true }).first().click();
    await editor.getByText(/Related records/).waitFor();
    await editor
      .getByRole("button", { name: /RCPT-00015/ })
      .first()
      .click();
    await editor
      .getByText(/Payment · RCPT-00015/)
      .first()
      .waitFor();
    await snap(step);
    console.log("PASS narrow invoice to payment");
  }
  // Check the round trip independently. A folder click can navigate to its first tab.
  await page.setViewportSize({ width: 1273, height: 905 });
  for (const {slug, kind} of ordered.filter(w => !w.source)) {
    step = "custom-fields-" + slug;
    await page.goto(registry.defaultHost + "/accounting/" + slug, {waitUntil: "domcontentloaded"});
    const frame = page.frameLocator(
      'iframe[data-document-tools="summary"][data-section="' + slug + '"]',
    );
    await frame.last().getByRole("button", {name: "Custom fields", exact: true}).click();
    await page.waitForURL(url => url.pathname === "/settings/custom-fields" &&
      url.searchParams.get("kind") === kind);
    const settings = page.frameLocator("#ledger-settings-frame");
    await settings.getByRole("button", {name: "New field", exact: true}).click();
    const selected = settings.locator(".cf-grid label").filter({
      has: settings.getByRole("checkbox", {checked: true}),
    });
    await selected.first().waitFor();
    assert.deepEqual(await selected.allTextContents(), [registry.fieldScopes[kind]]);
    console.log("PASS", step);
    // The next navigation discards this unsaved form.
  }
  assert.deepEqual(errors, []);
} catch (e) {
  console.error(step, e.message.slice(0, 360), errors);
  console.error((await page.locator("body").innerText()).slice(-580));
  await snap("failed-" + step);
  process.exitCode = 1;
} finally {
  await browser.close();
}
