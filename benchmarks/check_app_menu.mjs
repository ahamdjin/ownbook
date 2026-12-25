// Read-only navigation smoke test. Pass a local login URL on stdin.
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
import fs from "node:fs";
import assert from "node:assert/strict";
import { registry, useWorkspaceSource } from "./workspace_source.mjs";
import { accountingLink } from "./accounting_link.mjs";

const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage({
    viewport: { width: 1273, height: 905 },
  });
  await useWorkspaceSource(page);
  page.setDefaultTimeout(12000);
  await page
    .goto(fs.readFileSync(0, "utf8").trim(), { waitUntil: "domcontentloaded" })
    .catch(() => {});
  const nav = page.locator("#scroll-wrapper-scroll-wrapper-navigation-drawer");
  await nav.getByText("All apps", { exact: true }).waitFor();
  const origin = new URL(page.url()).origin;
  const tabs = [...registry.rootSlugs, ...Object.values(registry.folders)
    .flatMap(folder => folder.slugs ?? [])];
  for (const slug of tabs) {
    await (await accountingLink(page, slug)).click();
    await page.waitForURL((url) => url.pathname === "/accounting/" + slug);
    await nav
      .locator('a[data-book-active][href="/accounting/' + slug + '"]')
      .first()
      .waitFor();
    console.log("PASS", slug);
  }
  const hub = nav
    .locator("button.navigation-drawer-item[aria-expanded]")
    .filter({ hasText: "Customer Hub" });
  if ((await hub.getAttribute("aria-expanded")) === "false") await hub.click();
  for (const path of ["companies", "people", "opportunities"]) {
    const link = nav.locator('a[href^="/objects/' + path + '"]');
    await link.click();
    await page.waitForURL((url) => url.pathname === "/objects/" + path);
    assert.equal(await link.count(), 1);
    console.log("PASS", path);
  }
  await page.goto(origin + "/settings/import-data", {
    waitUntil: "domcontentloaded",
  });
  const frame = page.frameLocator("#ledger-settings-frame");
  for (const name of ["Import QuickBooks files", "Xero"])
    await frame.getByRole("button", { name, exact: true }).waitFor();
  console.log("PASS Settings imports");
} finally {
  await browser.close();
}
