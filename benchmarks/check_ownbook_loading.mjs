// Hold read requests open so even a fast machine exercises the waiting state.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chromium } from "../web/node_modules/playwright-core/index.mjs";

const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage();
  const login = execFileSync(
    ".venv/bin/python",
    ["-B", "-c", "from twenty.launch import sign_in_url;print(sign_in_url())"],
    { encoding: "utf8" },
  ).trim();
  await page.goto(login, { waitUntil: "domcontentloaded" }).catch(() => {});
  await page.locator(".navigation-drawer-item").first().waitFor();
  const badge = page.locator("#ownbook-blink");
  for (const path of ["accounting/bills", "accounting/overview", "accounting/inventory-counts", "settings/import-data"]) {
    const reduced = path.startsWith("settings/");
    await page.emulateMedia({ reducedMotion: reduced ? "reduce" : "no-preference" });
    const books = "http://127.0.0.1:8317/api/books";
    let release;
    const gate = new Promise(resolve => { release = resolve; });
    await page.route(books, async route => {
      await gate;
      await route.continue();
    });
    try {
      const request = page.waitForRequest(books, { timeout: 18000 });
      await page.goto("http://127.0.0.1:8325/" + path, { waitUntil: "commit" });
      await badge.waitFor({ state: "visible", timeout: 8000 });
      await request;
      await page.waitForTimeout(1550);
      assert(await badge.isVisible(), path + " hid the loader before data arrived");
      const moving = await badge.evaluate(el => el.getAnimations({ subtree: true })
        .some(a => a.playState === "running" && a.effect.getTiming().iterations === Infinity));
      assert.equal(moving, !reduced);
    } finally {
      release();
    }
    await badge.waitFor({ state: "detached", timeout: 10000 });
    assert.equal(new URL(page.url()).pathname, "/" + path, "unexpected redirect");
    if (path === "accounting/inventory-counts") {
      await page.frameLocator('iframe[src*="/twenty/transactions?view=inventory-counts"]')
        .getByText("Check warehouse counts", { exact: true }).waitFor();
    }
    await page.unroute(books);
    await page.waitForTimeout(300);
    assert.equal(await badge.count(), 0);
    console.log("PASS", path);
  }
} finally {
  await browser.close();
}
