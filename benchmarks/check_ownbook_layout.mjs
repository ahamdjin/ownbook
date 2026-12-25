import { registry, useWorkspaceSource } from "./workspace_source.mjs";
// Read-only, isolated browser context. No theme preferences or records are saved.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
const all = [
  ...Object.values(registry.pages).filter(p => p.layout).map(p => p.slug),
  ...Object.keys(registry.importedViews),
  ...registry.workflows.map(w => w.slug),
];
const base = registry.defaultHost;
const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage();
  await useWorkspaceSource(page);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const login = execFileSync(
    ".venv/bin/python",
    ["-B", "-c", "from twenty.launch import sign_in_url;print(sign_in_url())"],
    { encoding: "utf8" },
  ).trim();
  await page.goto(login, { waitUntil: "domcontentloaded" }).catch(() => {});
  await page.locator(".navigation-drawer-item").first().waitFor();
  for (const slug of process.argv.length > 2 ? process.argv.slice(2) : all) {
    assert(all.includes(slug));
    const importing = slug === registry.pages.migration.slug;
    await page.goto(base + (importing ? "/settings/" : "/accounting/") + slug, {
      waitUntil: "domcontentloaded",
    });
    const frame = page.frameLocator(
      importing
        ? "#ledger-settings-frame"
        : 'iframe[data-document-tools="summary"]',
    );
    const content = frame.locator(importing ? ".company-sources" : ".doc-metrics");
    await content.waitFor();
    if (!importing) {
      const title = await page.evaluate(() => window.ownBookPageName());
      assert(title && !title.startsWith("Ledger"), slug);
      assert.equal(await page.title(), title + " · OwnBook");
      assert.equal(await page.locator(".s9pz9l0").first().innerText(), title);
      assert.equal(await page.locator('img[src^="/images/placeholders/"]:visible').count(), 0);
    }
    if (slug === "bills" || slug === "invoices") {
      await page.locator(".header-cell").getByText(
        slug === "bills" ? "Vendor" : "Customer", { exact: true },
      ).first().waitFor();
      const trigger = frame.getByRole("button", {name: "More transaction types"});
      await trigger.click();
      const menu = frame.getByRole("menu", {name: "More transaction types"});
      await menu.waitFor();
      assert(await menu.evaluate((el) =>
        parseFloat(getComputedStyle(el).paddingLeft) >= 4 &&
        el.getBoundingClientRect().bottom <= innerHeight + 1
      ), slug + " menu padding or clipping");
      await page.keyboard.press("Escape");
      await menu.waitFor({state:"hidden"});
    }
    for (const width of [1280, 796]) {
      await page.setViewportSize({ width, height: 900 });
      for (const theme of ["dark", "light"]) {
        await page.evaluate((t) => {
          for (const name of ["dark", "light"])
            document.documentElement.classList.toggle(name, name === t);
        }, theme);
        await frame.locator("html." + theme).waitFor({ state: "attached" });
        await content.evaluate(async (el) => {
          await document.fonts.ready;
          await new Promise((resolve) =>
            requestAnimationFrame(() => requestAnimationFrame(resolve)),
          );
        });
        const bounds = await content.evaluate((el) => ({
          overflow: document.documentElement.scrollWidth - innerWidth,
          clipped: el.getBoundingClientRect().bottom - innerHeight,
          count: el.children.length,
          invalid: /NaN|undefined|Infinity/.test(el.innerText),
        }));
        assert(bounds.overflow <= 1, slug + " overflow");
        if (!importing) {
          assert.equal(bounds.count, 4, slug);
          assert(
            !bounds.invalid && bounds.clipped <= 2,
            slug + " invalid or clipped KPI",
          );
        }
      }
    }
    console.log("PASS", slug);
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
