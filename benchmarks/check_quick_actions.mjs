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
  await p.goto(origin + "/accounting/invoices", {
    waitUntil: "domcontentloaded",
  });
  await p.locator('[id^="record-table-transactions-"]').first().waitFor();
  await btn("Quick actions").click();
  await p.getByText("New invoice", { exact: true }).first().waitFor();
  await p
    .locator('[role="menu"]')
    .first()
    .evaluate((el) =>
      Promise.all(
        el
          .getAnimations({ subtree: true })
          .map((a) => a.finished.catch(() => {})),
      ),
    );
  for (const label of ["OwnBook docs", "Report a problem"]) {
    await p.getByRole("menu").first().getByText(label, { exact: true }).waitFor();
  }
  await shot("quick");
  await p.keyboard.press("Escape");
  await btn("Command Menu").click();
  const panel = p.locator("#scroll-wrapper-scroll-wrapper-side-panel");
  await panel.getByText("Export View", { exact: true }).waitFor();
  const body = await panel.innerText();
  console.log(body.slice(0, 500));
  assert.ok(body.includes("Transactions") && !body.includes("Ledger entries"));
  await shot("commands");
  await btn("Expand Workspace").click();
  await panel.getByText("Copy link to page", { exact: true }).waitFor();
  await btn("Close side panel").click();
  await panel.waitFor({ state: "detached" });
  await p.keyboard.press("Meta+k");
  await p
    .getByText("Search for records, pages, settings or actions.")
    .waitFor();
  await p.keyboard.type("Companies");
  await panel.getByText("Companies", { exact: false }).first().waitFor();
  await shot("find");
  await btn("Close side panel").click();
  await panel.waitFor({ state: "detached" });
  await p.locator(".ownbook-search-row button").first().click();
  await p
    .getByText("Search for records, pages, settings or actions.")
    .waitFor();
  await btn("Close side panel").click();
  await panel.waitFor({ state: "detached" });
  console.log("PASS Search and command menu");
  await p.goto(origin + "/accounting/overview", {
    waitUntil: "domcontentloaded",
  });
  for (const title of [
    "New invoice",
    "Receive payment",
    "New sales receipt",
    "New bill",
    "New expense",
    "Pay bills",
    "Import data",
  ]) {
    await btn("Quick actions").click();
    await p.getByRole("menu").getByText(title, { exact: true }).click();
    if (title === "Import data") {
      await p
        .frameLocator("#ledger-settings-frame")
        .getByText("Where is your data?")
        .waitFor();
    } else {
      const form = p.frameLocator('iframe[data-document-tools="form"]');
      await form
        .getByRole("button", { name: "Close", exact: true })
        .first()
        .waitFor();
      assert.ok(
        (await form.locator("body").innerText()).startsWith(
          {
            "New bill": "Bill",
            "New expense": "Expense",
            "New sales receipt": "Sales receipt",
          }[title] || title,
        ),
      );
      await form
        .getByRole("button", { name: "Close", exact: true })
        .first()
        .click();
      await p
        .locator('iframe[data-document-tools="form"]')
        .waitFor({ state: "detached" });
    }
    console.log("PASS", title);
  }
} catch (e) {
  await shot("quick-fail");
  throw e;
} finally {
  await browser.close();
}
