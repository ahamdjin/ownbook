import { registry, useWorkspaceSource } from "./workspace_source.mjs";
import { openWorkflow } from "./accounting_link.mjs";
// Use the launcher's one-time sign-in through stdin, as in check_settings_navigation.
import fs from "node:fs";
import assert from "node:assert/strict";
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({ viewport: { width: 1273, height: 905 } });
await useWorkspaceSource(page);
page.setDefaultTimeout(20000);
const failures = [];
page.on("pageerror", (e) => failures.push(e.message.slice(0, 100)));
const shots = process.env.SHOTS;
async function inspect(slug, count = 1) {
  const selector = `iframe[src^="${registry.bookOrigin}/twenty/"]`;
  const hostTheme = () =>
    page.evaluate(() =>
      document.documentElement.classList.contains("dark") ? "dark" : "light",
    );
  await page
    .locator(selector)
    .nth(count - 1)
    .waitFor();
  const frames = await page.locator(selector).elementHandles();
  const children = await Promise.all(frames.map((el) => el.contentFrame()));
  const initial = await hostTheme();
  for (const frame of children)
    await frame.locator("main,.document-tools").first().waitFor();
  // Simulate the host changing its class in this isolated test page only.
  // Do not write a theme preference to the workspace or change any layouts.
  for (const theme of [
    initial,
    initial === "dark" ? "light" : "dark",
    initial,
  ]) {
    if (theme !== (await hostTheme()))
      await page.evaluate((t) => {
        const root = document.documentElement;
        root.classList.toggle("light", t === "light");
        root.classList.toggle("dark", t === "dark");
      }, theme);
    await Promise.all(
      children.map(async (frame) => {
        await frame.locator("html." + theme).waitFor({ state: "attached" });
        const [parent, child] = await Promise.all(
          [page, frame].map((target) =>
            target.evaluate(() => {
              const css = getComputedStyle(document.documentElement);
              const keys = [
                "--t-background-primary",
                "--t-font-color-primary",
                "--t-border-color-medium",
              ];
              if (document.documentElement.classList.contains("light")) {
                keys.push("--t-background-secondary", "--t-background-tertiary", "--t-background-sidebar");
              }
              return keys.map((key) => css.getPropertyValue(key).trim());
            }),
          ),
        );
        assert.ok(parent.every(Boolean));
        assert.deepEqual(child, parent, slug + " " + theme);
        if (theme === "light") {
          for (const value of [parent[0], ...parent.slice(3)]) {
            assert.match(value, /^#[a-f0-9]{6}$/i);
            const rgb = value.slice(1).match(/../g).map(pair => parseInt(pair, 16));
            assert.ok(Math.min(...rgb) >= 248 && Math.max(...rgb) - Math.min(...rgb) <= 2,
              slug + " expected a white or near-white surface, got " + value);
          }
        }
        const layout = await frame.evaluate(() => {
          const el = document.documentElement;
          return [
            el.scrollWidth - el.clientWidth,
            el.scrollHeight - el.clientHeight,
            location.search.slice(0, 24),
          ];
        });
        if (slug.startsWith("overview")) {
          const clipped = await frame
            .locator(".overview-metric strong, .metric-name, .due-item b")
            .evaluateAll((elements) =>
              elements
                .filter((el) => el.scrollWidth > el.clientWidth + 1)
                .map((el) => el.className || el.tagName),
            );
          assert.deepEqual(clipped, [], slug + " clipped balance or label");
        }
        assert.ok(layout[0] <= 1, slug + " horizontal overflow " + layout);
        if (slug.startsWith("overview"))
          assert.ok(layout[1] <= 1, slug + " clipped widget " + layout);
      }),
    );
    if (shots)
      await page.screenshot({
        path:
          (process.env.NAV_SCREENSHOTS || "data/integration") +
          "/site-theme-" +
          slug +
          "-" +
          theme +
          ".png",
      });
  }
  console.log("PASS", slug, frames.length, "frames");
}
try {
  await page.goto(fs.readFileSync(0, "utf8").trim(), {
    waitUntil: "domcontentloaded",
  });
  await page
    .frameLocator('iframe[src*="widget=summary"]')
    .first()
    .getByText("Bank accounts", { exact: true })
    .waitFor({ timeout: 30000 });
  await inspect("overview", 4);
  const active = page.locator('a.navigation-drawer-item[aria-current="page"]');
  assert.deepEqual(
    await active.evaluateAll((els) => els.map((el) => el.pathname)),
    ["/accounting/overview"],
  );
  const summary = page.frameLocator('iframe[src*="widget=summary"]').first();
  assert.equal(await summary.locator(".overview-metric strong").count(), 4);
  const cash = page.frameLocator('iframe[src*="widget=cash"]').first();
  await cash.locator(".legend b").last().waitFor();
  assert.equal(await cash.locator(".legend b").count(), 2);
  console.log("PASS single active route and cash flow totals");
  await page.setViewportSize({ width: 865, height: 820 });
  await page.waitForFunction(
    () =>
      document.querySelector('iframe[src*="widget=summary"]')?.clientWidth <
      690,
  );
  await inspect("overview-narrow", 4);
  // Mimic the width left by an open inspector, without saving a grid resize.
  const widget = page.locator('iframe[src*="widget=summary"]').first();
  const prior = await widget.evaluate((el) => el.style.width);
  await widget.evaluate((el) => {
    el.style.width = "320px";
  });
  const overflow = await summary
    .locator("header, .metric-name, .overview-metric strong")
    .evaluateAll((els) =>
      Math.max(...els.map((el) => el.scrollWidth - el.clientWidth)),
    );
  assert.ok(
    overflow <= 1,
    "summary overflow with the inspector open: " + overflow,
  );
  await widget.evaluate((el, width) => {
    el.style.width = width;
  }, prior);
  await page.setViewportSize({ width: 1273, height: 905 });
  for (const [path, {slug, layout}] of Object.entries(registry.pages)) {
    if (!layout || path === "migration") continue;
    await openWorkflow(page, slug);
    await page
      .frameLocator('iframe[src*="/twenty/' + path + '"]')
      .first()
      .locator("main header,.document-tools")
      .waitFor();
    await inspect(slug);
    assert.deepEqual(
      await active.evaluateAll((els) => els.map((el) => el.pathname)),
      ["/accounting/" + slug],
    );
    if (slug === "bank-transactions" || slug === "reconcile") {
      const tools = page
        .frameLocator('iframe[data-document-tools="summary"]')
        .first();
      assert.equal(
        await tools
          .getByRole("button", { name: "Import statement", exact: true })
          .count(),
        1,
      );
    }
    if (slug === "invoices" || slug === "bills") {
      const frame = page
        .frameLocator('iframe[src*="/twenty/' + path + '"]')
        .first();
      const options = frame.getByRole("button", {
        name: "More transaction types",
      });
      await options.click();
      await frame
        .getByText(slug === "invoices" ? "Sales receipt" : "Expense", {
          exact: true,
        })
        .waitFor();
      await page.keyboard.press("Escape");
      await frame
        .getByText(slug === "invoices" ? "Sales receipt" : "Expense", {
          exact: true,
        })
        .waitFor({ state: "hidden" });
      console.log("PASS", slug, "dropdown");
      const create = slug === "invoices" ? "New invoice" : "New bill";
      await frame.getByRole("button", { name: create, exact: true }).click();
      const editor = 'iframe[data-document-tools="form"]';
      const form = page.frameLocator(editor);
      await form.locator("dialog[open]").first().waitFor();
      await form.getByRole("button", { name: "Close", exact: true }).first().click();
      await page.locator(editor).waitFor({ state: "detached" });
      console.log("PASS", slug, "open and cancel");
    }
  }
  await page.goto(new URL("/settings/" + registry.pages.migration.slug, page.url()).href);
  await page.frameLocator("#ledger-settings-frame").locator(".company-sources").waitFor();
  await inspect("settings/import-data");
  assert.deepEqual(failures, []);
} catch (e) {
  console.error(e.message.slice(0, 400));
  process.exitCode = 1;
} finally {
  await browser.close();
}
