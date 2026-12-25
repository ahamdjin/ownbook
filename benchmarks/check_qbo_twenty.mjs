// Only the isolated app launched by check_qbo_twenty.py receives ledger requests.
import fs from "node:fs";
import assert from "node:assert/strict";
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
const config = JSON.parse(fs.readFileSync(0, "utf8"));
const browser = await chromium.launch({
  channel: "chrome",
  headless: true,
  args: ["--host-resolver-rules=MAP 127.0.0.1:8317 127.0.0.1:" + config.port],
});
const page = await browser.newPage({ viewport: { width: 1370, height: 960 } });
page.setDefaultTimeout(45000);
page.on("console", (msg) => {
  if (
    /download/i.test(msg.text()) &&
    /sandbox|blocked|disallowed/i.test(msg.text())
  )
    console.error(
      "Browser blocked download",
      /sandbox/i.test(msg.text()) ? "sandbox" : "other",
    );
});
const summary = page.frameLocator('iframe[src*="widget=summary"]').first();
const opened = (name) =>
  summary.locator(".book-selector").filter({ hasText: name });
const shot = (name) =>
  page.screenshot({ path: config.output + "/" + name + ".png" });
const action = (f, name) => f.getByRole("button", { name, exact: true });
const primary = "http://127.0.0.1:8325";
let step = "initial sign in";
function stage(s) {
  step = s;
  console.log(s);
}
async function tab(slug, section) {
  await page
    .locator('a[href="/accounting/' + slug + '"]')
    .first()
    .click();
  const f = page.frameLocator('iframe[src*="/twenty/' + section + '"]').first();
  await f.getByRole("heading", { level: 1 }).first().waitFor();
  const frame = page.locator('iframe[src*="/twenty/' + section + '"]').first();
  assert.ok(
    await frame.evaluate((f) => f.sandbox.contains("allow-downloads")),
    "Native downloads blocked on " + section,
  );
  return f;
}
async function run() {
  await page.goto(config.login, { waitUntil: "domcontentloaded" });
  await opened("Migration lab").waitFor();
  assert.equal(new URL(page.url()).origin, primary);
  stage("Confirmed isolated ledger");
  if (config.phase === "export") {
    const f = await tab("import-data", "migration");
    await action(f, "Migration lab").waitFor();
    const ready = page.waitForEvent("download");
    await f.getByRole("link", { name: "Download backup ZIP" }).click();
    const file = await ready;
    assert.equal(
      file.suggestedFilename(),
      "QuickBooks-" + config.capture + ".zip",
    );
    await file.saveAs(config.output + "/primary.zip");
    stage("Downloaded archive from the primary Twenty interface");
    return;
  }
  if (config.phase === "provision") {
    const f = await tab("import-data", "migration");
    await action(f, "Migration lab").waitFor();
    await f.getByText("Restore a backup ZIP", { exact: true }).click();
    await f
      .getByLabel("Backup ZIP", { exact: true })
      .setInputFiles(config.archive);
    await f.getByLabel("Capture ID", { exact: true }).fill(config.capture);
    await action(f, "Verify and restore").click();
    await action(f, "Verify for import").click();
    await action(f, "Create workspace from import").waitFor();
    await f
      .getByText("Open balances · Matched · 2026-03-31", { exact: true })
      .waitFor();
    stage("Verified restored archive and matched document reports");
    await shot("archive");
    await action(f, "Create workspace from import").click();
    const dialog = f.getByRole("dialog");
    await dialog.getByLabel("Workspace name").fill(config.name);
    await dialog.getByText(/History fixture · 5 transactions/).waitFor();
    stage("Provisioning Twenty");
    await action(dialog, "Create workspace").click();
    const outcome = await Promise.race([
      opened(config.name)
        .waitFor({ timeout: 740000 })
        .then(() => "ok"),
      f
        .getByText(/Workspace setup failed|Unable to process this request/)
        .first()
        .waitFor({ timeout: 740000 })
        .then(() => "failed"),
    ]);
    assert.equal(outcome, "ok");
  } else {
    stage("Switching to imported business");
    await page.locator('[data-testid="workspace-dropdown"]').first().click();
    await page.getByText("Switch or create workspace", { exact: true }).click();
    const picker = page
      .frameLocator('iframe[src*="widget=workspaces"]')
      .first();
    await picker
      .locator("button.row")
      .filter({ hasText: config.name })
      .first()
      .click();
    await opened(config.name).waitFor({ timeout: 140000 });
  }
  const origin = new URL(page.url()).origin;
  assert.notEqual(origin, primary);
  stage("Opened imported Twenty workspace");
  const widget = page.locator('iframe[src*="widget=summary"]').first();
  assert.equal(
    await widget.evaluate((f) => f.sandbox.contains("allow-downloads")),
    false,
  );
  await shot(config.phase + "-overview");
  const inv = await tab("invoices", "invoices");
  await action(inv, config.name).waitFor();
  await action(inv, "I1").waitFor();
  await action(inv, "I2").waitFor();
  assert.equal(await inv.getByText("INV-00022").count(), 0);
  await shot(config.phase + "-invoices");
  stage("Imported invoices displayed");
  if (config.phase !== "provision") {
    assert.equal(origin, config.before.origin);
    const dialog = inv.getByRole("dialog");
    const search = inv.getByLabel("Search", { exact: true });
    await search.fill("A-001");
    await action(inv, "I2").waitFor({ state: "hidden" });
    await action(inv, "I1").click();
    const fields = dialog.getByRole("region", {
      name: "QuickBooks line fields",
    });
    await fields.getByText("Line 1 · Line code", { exact: true }).waitFor();
    await fields.getByText("A-001", { exact: true }).waitFor();
    stage("Found invoice by original line field");
    if (config.phase === "reopen") {
      await shot("line-fields");
      async function download(name, file) {
        const waiting = page.waitForEvent("download", { timeout: 15000 });
        await dialog.getByRole("link", { name, exact: true }).click();
        await (await waiting).saveAs(config.output + "/" + file);
      }
      await download("scan.png", "attachment.png");
      await download("Download QuickBooks PDF", "invoice1.pdf");
      await dialog.getByRole("button", { name: /Applied · 12 ·/ }).click();
      await dialog
        .getByText(/Payment · P1|Payment · 12|Receipt · P1/)
        .first()
        .waitFor();
      await download("Download QuickBooks PDF", "payment.pdf");
      stage("Retrieved attachment and PDFs from linked documents");
    }
    await action(dialog, "Close").click();
    await search.fill("");
    await action(inv, "I2").waitFor();
    for (const [section, id, number, label, amount] of [
      ["invoices", "10", "I1", "Receive payment", "1500.00"],
      ["bills", "13", "B1", "Pay bill", "150.00"],
    ]) {
      const f = section === "invoices" ? inv : await tab("bills", "bills");
      await action(f, config.name).waitFor();
      assert.equal(new URL(page.url()).origin, config.before.origin);
      const row = action(f, number).locator("xpath=ancestor::tr");
      if (config.phase === "settle" && config.before.openCents[id]) {
        stage("Checking remaining balance on " + number);
        await action(row, label).click();
        const d = f.getByRole("dialog");
        assert.equal(await d.getByLabel("Payment amount").inputValue(), amount);
        await d.getByText("Checking", { exact: true }).first().waitFor();
        await action(d, "Record payment").click();
        await d.waitFor({ state: "hidden" });
        await page.reload();
        await action(f, config.name).waitFor();
      }
      if (section === "bills")
        await f.getByRole("tab", { name: "Paid", exact: true }).click();
      await row.getByText("Paid", { exact: true }).waitFor();
      await shot(config.phase + "-paid-" + section);
      stage("Verified " + number + " paid");
    }
    if (config.phase === "reopen") {
      const f = await tab("import-data", "migration");
      await action(f, config.name).waitFor();
      await f.getByText("Current book", { exact: true }).waitFor();
      await f.getByText("Restore a backup ZIP", { exact: true }).click();
      await f
        .getByLabel("Backup ZIP", { exact: true })
        .setInputFiles(config.archive);
      await f.getByLabel("Capture ID", { exact: true }).fill(config.capture);
      await action(f, "Verify and restore").click();
      await f
        .getByText(
          "Backup verified and saved. Your current book is unchanged.",
          { exact: true },
        )
        .waitFor();
      await f.getByText("Current book", { exact: true }).waitFor();
      const waiting = page.waitForEvent("download", { timeout: 15000 });
      await f.getByRole("link", { name: "Download backup ZIP" }).click();
      await (await waiting).saveAs(config.output + "/verified.zip");
      stage("Restored same archive again and exported");
    }
  }
}
try {
  await run();
} catch (e) {
  console.error(
    "Browser failure during",
    step,
    e.name,
    e.message.split("\n")[0].split("?")[0].slice(0, 150),
  );
  if (new URL(page.url()).pathname.startsWith("/accounting/"))
    await shot("failure-" + config.phase);
  process.exitCode = 1;
} finally {
  await browser.close();
}
