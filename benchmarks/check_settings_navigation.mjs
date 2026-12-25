import { registry, useWorkspaceSource } from "./workspace_source.mjs";
// Read-only. Run from the project root using the local launcher as in README.
import fs from "node:fs";
import assert from "node:assert/strict";
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
const pages = JSON.parse(fs.readFileSync("web/settings/pages.json", "utf8"));
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({ viewport: { width: 1273, height: 905 } });
await useWorkspaceSource(page);
const base = registry.defaultHost;
page.setDefaultTimeout(11000);
const shot = (name) =>
  page.screenshot({
    path:
      (process.env.NAV_SCREENSHOTS || "data/integration") +
      "/site-" +
      name +
      ".png",
  });
page.on("pageerror", (e) =>
  console.error("Page error", e.message.slice(0, 130)),
);
const f = page.frameLocator("#ledger-settings-frame");
const link = (slug) => page.locator('a[href="/settings/' + slug + '"]').first();
const visible = async (slug) => {
  await page.waitForURL((u) => u.pathname === "/settings/" + slug);
  const title = pages.find((p) => p.path === slug).label;
  if (slug === "import-data") {
    await f.locator(".company-sources").waitFor();
    assert.ok(await page.locator("#ledger-settings-frame").evaluate(e => e.sandbox.contains("allow-downloads")));
  } else {
    await f.getByText(title, { exact: true }).first().waitFor();
  }
  assert.equal(await page.locator("#ledger-settings-frame").count(), 1);
  assert.equal(await f.getByRole("dialog").count(), 0);
  const width = await f
    .locator("body")
    .evaluate((e) => e.scrollWidth - e.clientWidth);
  assert.ok(width <= 1, slug + " overflow " + width);
};
try {
  await page.goto(fs.readFileSync(0, "utf8").trim(), {
    waitUntil: "domcontentloaded",
  });
  await page
    .locator('iframe[src*="widget=summary"]')
    .first()
    .waitFor({ timeout: 25000 });
  await page.goto(base + "/settings/profile");
  await link("general").waitFor();
  for (const group of ["Data & layout", "Invoicing", "Connections"]) {
    await page.getByText(group, { exact: true }).first().waitFor();
  }
  await link("getting-started").click();
  await visible("getting-started");
  await f.getByRole("link", { name: /Open guided setup/ }).waitFor();
  await f.getByRole("link", { name: /Import data/ }).click();
  await visible("import-data");
  await link("business").click();
  await visible("business");
  await f.getByRole("link", { name: /Invoice branding/ }).click();
  await visible("invoicing/branding");
  console.log("PASS settings groups and contextual navigation");
  console.log(
    "Native settings",
    await page
      .locator('a[href^="/settings/"]')
      .evaluateAll((els) =>
        els.map((e) => e.getAttribute("href")).slice(0, 32),
      ),
  );
  for (const entry of pages) {
    await link(entry.path).click();
    await visible(entry.path);
    await shot("native-" + entry.path.replace("/", "-"));
    console.log("PASS", entry.path);
    if (entry.path === "custom-fields") {
      await f.getByText("New field", { exact: true }).click();
      await f.getByLabel("Field name").waitFor();
      await shot("native-edit");
      await f.getByText("Cancel", { exact: true }).click();
    }
  }
  await page.goBack();
  await visible("invoicing/reminders");
  await page.goForward();
  await visible("ai-providers");
  await link("experience").click();
  await page.locator("#ledger-settings-frame").waitFor({ state: "detached" });
  await page.goto(base + "/settings/accounting");
  await visible("custom-fields");
  await page.reload();
  await visible("custom-fields");
  await page.setViewportSize({ width: 810, height: 720 });
  await link("invoicing/branding").click();
  await visible("invoicing/branding");
  await shot("narrow-branding");
  await page.setViewportSize({ width: 1273, height: 905 });
  await link("ai-providers").click();
  await f.getByText("OpenRouter", { exact: true }).first().click();
  await page.locator("#ledger-provider-help").waitFor();
  await page
    .getByText(/models\)/i)
    .first()
    .click();
  await page.locator("input:visible").last().fill("openrouter");
  await page
    .getByText(/^openrouter \(/i)
    .first()
    .click();
  assert.equal(
    await page
      .locator('input[placeholder="https://api.example.com/v1"]')
      .inputValue(),
    "https://openrouter.ai/api/v1",
  );
  console.log("PASS native OpenRouter form");
  for (const [name, path] of [
    ["Invoice settings", "invoicing/branding"],
    ["Custom fields", "custom-fields"],
  ]) {
    await page.goto(base + "/accounting/invoices/manage");
    const invoices = page
      .frameLocator('iframe[src*="/twenty/invoices"]')
      .first();
    await invoices.getByRole("button", { name, exact: true }).first().click();
    await visible(path);
    console.log("PASS", name, "shortcut");
  }
  console.log(
    "PASS native settings exit, legacy URL, refresh, Back/Forward and narrower window",
  );
} catch (e) {
  await shot("native-error");
  console.error(
    new URL(page.url()).pathname,
    e.name,
    e.message.split("\n")[0].slice(0, 115),
  );
  process.exitCode = 1;
} finally {
  await browser.close();
}
