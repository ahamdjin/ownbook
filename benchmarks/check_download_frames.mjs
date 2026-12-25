// Browser regression for native, streaming downloads. Every URL is intercepted.
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const page = await browser.newPage();
  const registry = JSON.parse(readFileSync(new URL("../twenty/workspace.json", import.meta.url), "utf8"));
  const ledger = registry.bookOrigin + "/twenty/";
  const host = registry.defaultHost + "/accounting/import-data";
  await page.route("**/*", (r) =>
    r.fulfill({
      contentType: "text/html",
      body:
        r.request().url() === host
          ? '<div id="root"></div>'
          : '<a href="/file" download="copy.txt">Download</a>',
    }),
  );
  await page.goto(host);
  await page.evaluate(config => { window.ownBookWorkspace = config; }, registry);
  await page.addScriptTag({
    content: readFileSync(
      new URL("../twenty/accounting-routes.js", import.meta.url),
      "utf8",
    ),
  });
  const defaults = "allow-scripts allow-forms allow-popups allow-same-origin";
  await page.evaluate(
    ({ url, defaults }) => {
      const f = document.createElement("iframe");
      f.sandbox = defaults;
      f.src = url;
      document.getElementById("root").append(f);
    },
    { url: ledger + "migration", defaults },
  );
  const frame = page.locator("iframe");
  const link = page.frameLocator("iframe").getByText("Download");
  const test = async (allowed) => {
    await link.waitFor({ timeout: 3000 });
    assert.equal(
      await frame.getAttribute("sandbox"),
      defaults + (allowed ? " allow-downloads" : ""),
    );
    const event = page
      .waitForEvent("download", { timeout: allowed ? 3000 : 700 })
      .catch((e) => {
        if (!allowed && e.name === "TimeoutError") return null;
        throw e;
      });
    await link.click();
    const result = await event;
    if (allowed) assert.equal(result.suggestedFilename(), "copy.txt");
    else assert.equal(result, null);
  };
  await test(true);
  for (const [url, allowed] of [
    [ledger + "overview?widget=summary", false],
    [ledger + "bills", true],
    [ledger.replace("8317", "8318") + "migration", false],
    [ledger + "migration-other", false],
    [ledger + "invoices", true],
    [ledger + "transactions", true],
  ]) {
    const loaded = page.waitForEvent("framenavigated", {
      predicate: (f) => f.url() === url,
      timeout: 3000,
    });
    await frame.evaluate((f, url) => (f.src = url), url);
    await loaded;
    await test(allowed);
  }
  console.log("PASS native download isolation with local and unrelated frames");
} finally {
  await browser.close();
}
