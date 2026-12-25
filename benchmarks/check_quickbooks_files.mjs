import fs from "node:fs";
import { chromium } from "../web/node_modules/playwright-core/index.mjs";

import assert from "node:assert/strict";
const cfg = JSON.parse(fs.readFileSync(0, "utf8"));
const browser = await chromium.launch({
  channel: "chrome",
  headless: true,
  args: ["--host-resolver-rules=MAP 127.0.0.1:8317 127.0.0.1:" + cfg.port],
});
const page = await browser.newPage({ viewport: { width: 1360, height: 950 } });
page.setDefaultTimeout(22000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const frame = page
  .frameLocator(
    '#ledger-settings-frame',
  )
  .first();
try {
  await page.goto(cfg.login, { waitUntil: "domcontentloaded" });
  await page.locator('[data-testid="workspace-dropdown"]').first().waitFor();
  await page.goto(new URL("/settings/import-data", page.url()).href, {waitUntil:"domcontentloaded"});
  const snap = async (name) => {
    if (process.env.NAV_SCREENSHOTS)
      await page.screenshot({
        path: process.env.NAV_SCREENSHOTS + "/" + name + ".png",
      });
  };
  const click = async (name) =>
    frame.getByRole("button", { name, exact: true }).click();
  const currentStep = (step) =>
    frame.locator('[aria-current="step"]').filter({ hasText: step }).waitFor();
  const migrations = frame.getByRole("region", {name: "Import a company"});
  await migrations.getByRole("button", {name:"QuickBooks Online"}).waitFor();
  assert.equal(await migrations.getByRole("button").count(), 3);
  await frame.getByRole("region", {name: "Import into Files test"})
    .getByRole("button", {name:"Products and services"}).waitFor();
  await click("Restore a backup ZIP");
  await click("Import QuickBooks files");
  await currentStep("1. Files");
  await frame.getByText("QuickBooks export ZIP", { exact: true }).waitFor();
  await snap("guide");
  const local = await page.request.get(
    "http://127.0.0.1:" + cfg.port + "/api/books",
    { headers: { Host: "127.0.0.1:8317" } },
  );
  assert.equal((await local.json()).books[0].name, "Files test");
  const upload = async (files) =>
    frame.locator('input[type="file"][multiple]').setInputFiles(files);
  await upload([cfg.files[0]]);
  await snap("upload");
  await click("Continue");
  await currentStep("2. Company");
  const field = (name) => frame.getByLabel(name, { exact: true });
  await field("Company name").fill("Northline Consulting");
  await field("QuickBooks company ID").fill("987654");
  await field("First date").fill("2026-01-01");
  await field("Last date").fill("2026-12-31");
  await frame.getByText(/1 file selected/).click();
  await frame.getByText("QuickBooks.zip", {exact:true}).waitFor();
  await snap("company");
  await click("Edit files");
  await currentStep("1. Files");
  await click("Continue");
  await currentStep("2. Company");
  assert.equal(await field("Company name").inputValue(), "Northline Consulting");
  assert.equal(await field("Last date").inputValue(), "2026-12-31");
  await frame.getByRole("checkbox", { name: /These files/ }).check();
  await frame.getByRole("button", { name: "Save and review files" }).click();
  await frame.getByText(/Add a full-period General Ledger/).waitFor();
  await currentStep("3. Review");
  await snap("missing");
  console.log("PASS separate destinations, ZIP recovery link, three steps and edit without data loss");
  await click("Add missing files");
  await upload([
    {
      name: "Trial Balance.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("Account,Debit,Credit\nChecking,1,\n"),
    },
  ]);
  await frame.getByRole("checkbox", { name: /These files/ }).check();
  await click("Save and review files");
  await frame
    .getByText(/disagrees with the journal/)
    .first()
    .waitFor();
  await click("Add missing files");
  await frame.getByRole("combobox", { name: /How should/ }).click();
  await frame.getByRole("option", { name: /Replace Trial Balance/ }).click();
  await upload([cfg.files[1]]);
  await frame.getByRole("checkbox", { name: /These files/ }).check();
  await click("Save and review files");
  const matches = frame.getByRole("region", { name: "Match payments" });
  await matches.getByText("Match by CSV instead").click();
  const csv = page.waitForEvent("download");
  await matches.getByText("Download CSV template").click();
  assert.equal(
    fs.readFileSync(await (await csv).path(), "utf8").trim(),
    "Payment No,Applied To,Amount Applied",
  );
  await matches.getByLabel(/Invoice INV-1042/).fill("3000");
  await snap("match");
  await matches.getByRole("button", { name: "Save payment matches" }).click();
  await matches.waitFor({ state: "detached" });
  await frame.getByRole("button", { name: "Verify for import" }).click();
  await frame
    .getByRole("button", { name: "Create workspace from import" })
    .waitFor({ timeout: 60000 });
  await frame.getByText(/Review \d+ uploaded reports and files/).click();
  await frame.getByText(/Download original files \(\d+\)/).click();
  const original = frame.getByRole("link", { name: "QuickBooks.zip" });
  const url = await original.getAttribute("href");
  assert.match(url, /^\/api\/books\/imports\/originals\//);
  const downloaded = await page.request.get(
    "http://127.0.0.1:" + cfg.port + url,
    { headers: { Host: "127.0.0.1:8317" } },
  );
  assert.deepEqual(await downloaded.body(), fs.readFileSync(cfg.files[0]));
  await click("Import data");
  await click("QuickBooks Online");
  const source = frame;
  await snap("connection");
  await source.getByLabel("From", { exact: true }).fill(cfg.start);
  await source.getByLabel("Through", { exact: true }).fill(cfg.end);
  await source
    .getByRole("button", { name: "Save backup", exact: true })
    .click();
  await frame
    .getByRole("button", { name: "Verify for import", exact: true })
    .click();
  await frame
    .getByRole("button", { name: "Create workspace from import" })
    .waitFor({ timeout: 60000 });
  await frame.getByText("5 transactions", { exact: true }).first().waitFor();
  console.log("PASS simulated API backup and verification through Twenty");
  await frame.getByText("Save your capture ID", { exact: true }).click();
  const digest = (await frame.locator(".recovery-id code").innerText()).trim();
  assert.match(digest, /^[a-f0-9]{64}$/);
  const idDownload = page.waitForEvent("download");
  await frame.getByRole("link", { name: "Download ID file" }).click();
  const idPath = await (await idDownload).path();
  assert.equal(fs.readFileSync(idPath, "utf8"), digest);
  const download = page.waitForEvent("download");
  await frame.getByRole("link", { name: "Download backup ZIP" }).click();
  const path = await (await download).path();
  await click("Import data");
  await click("Restore a backup ZIP");
  await field("Backup ZIP").setInputFiles({
    name: "backup.zip",
    mimeType: "application/zip",
    buffer: fs.readFileSync(path),
  });
  await field("Capture ID").fill("0".repeat(64));
  await click("Verify and restore");
  await frame.getByRole("alert").first().waitFor();
  const chooseId = async (buffer) => {
    const dialog = page.waitForEvent("filechooser");
    await click("Choose ID file");
    await (await dialog).setFiles({ name: "capture.txt", mimeType: "text/plain", buffer });
  };
  await chooseId(Buffer.alloc(350));
  await frame.getByText(/Choose the saved ID text file/).waitFor();
  assert.equal(await field("Capture ID").inputValue(), "");
  assert.equal(await frame.getByRole("button", { name: "Verify and restore" }).isDisabled(), true);
  await chooseId(fs.readFileSync(idPath));
  await frame.getByText(/Choose the saved ID text file/).waitFor({ state: "hidden" });
  await frame.locator("input:enabled").and(field("Capture ID")).waitFor();
  assert.equal(await field("Capture ID").inputValue(), digest);
  assert.equal(await frame.getByRole("alert").count(), 0);
  await snap("restore-id");
  await click("Verify and restore");
  await frame.getByText(/Backup verified and saved/).waitFor();
  await frame.getByText("5 transactions", { exact: true }).first().waitFor();
  console.log(
    "PASS backup download, mismatched ID rejection and successful restore",
  );
  const addTrial = async (amount, correcting) => {
    await click("Add files to backup");
    if (correcting) {
      await frame.getByRole("combobox", { name: /How should/ }).click();
      await frame.getByRole("option", { name: /Replace Trial Balance/ }).click();
    }
    await upload([{
      name: "Trial Balance.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(
        `Account,Debit,Credit\nChecking,${amount},\nAR,3349.99,\nDesign,,6850\nAP,,150\nMaterials,900,\nFreight,50,\n`,
      ),
    }]);
    await frame.getByRole("checkbox", { name: /These files/ }).check();
    await click("Save and review files");
    await click("Verify for import");
  };
  await addTrial("2700.02", false);
  await frame.getByRole("alert").first().waitFor();
  assert.equal(await frame.getByRole("button", { name: "Create workspace from import" }).count(), 0);
  await addTrial("2700.01", true);
  await frame.getByRole("button", { name: "Create workspace from import" }).waitFor({ timeout: 60000 });
  await frame.getByText("5 transactions", { exact: true }).first().waitFor();
  console.log("PASS combined API and files, blocked discrepancy and corrected report");
  await click("Import data");
  await page.setViewportSize({ width: 800, height: 860 });
  const recent = frame.getByRole("region", { name: "Saved imports" });
  await recent.getByRole("button", { name: /View all/ }).click();
  await frame.getByLabel("Search imports").fill("Northline");
  const status = frame.getByLabel("Import status", {exact:true});
  await status.click();
  // The manual fixture contains a Trial Balance, so the verified result is totals-only.
  await frame.getByRole("option", {name:"Totals matched",exact:true}).click();
  const states = await recent.locator(".import-state").allTextContents();
  assert.ok(states.length && states.every((value) => value === "Totals matched"));
  await snap("narrow");
  assert.ok(
    await frame
      .locator("body")
      .evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
  );
  await recent
    .getByRole("button")
    .filter({ hasText: "Northline Consulting" })
    .filter({ hasText: "QuickBooks files" })
    .filter({ hasText: "Totals matched" })
    .first()
    .click();
  await frame.getByText("6 transactions", { exact: true }).first().waitFor();
  await frame
    .getByText("Records, reports and detailed checks", { exact: true })
    .click();
  await frame.getByLabel("Search this file", { exact: true }).waitFor();
  console.log(
    "PASS narrow layout, import search, resume and record inspection",
  );
  await click("Create workspace from import");
  const dialog = frame.getByRole("dialog");
  assert.equal(
    await dialog.getByLabel("Workspace name").inputValue(),
    "Northline Consulting",
  );
  await dialog
    .getByRole("button", { name: "Create workspace", exact: true })
    .waitFor();
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await click("Import data");
  assert.equal(await frame.getByLabel("Search imports").inputValue(), "Northline");
  assert.match(await status.innerText(), /Totals matched/);
  await click("Clear filters");
  assert.equal(await frame.getByLabel("Search imports").inputValue(), "");
  assert.match(await status.innerText(), /All statuses/);
  console.log("PASS saved imports retain and clear search and status");
  await click("Products and services");
  await field("Catalog CSV").setInputFiles({
    name: "services.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      "Name,Rate,Income account\nDesign service,89,Service revenue\n",
    ),
  });
  await frame.getByText("Match columns · 1 row", { exact: true }).waitFor();
  await click("Import 1 item");
  await frame.getByText("1 catalog item imported.", { exact: true }).waitFor();
  console.log(
    "PASS correct workspace handoff and catalog CSV preview and save",
  );
  assert.deepEqual(errors, []);
  console.log("PASS Twenty file upload, review and verified workspace action");
} catch (e) {
  console.log(e.message.slice(0, 220), errors);
  console.log(
    (
      await frame
        .locator("body")
        .innerText({ timeout: 1200 })
        .catch(() => "No frame")
    ).slice(0, 730),
  );
  process.exitCode = 1;
} finally {
  if (process.env.NAV_SCREENSHOTS)
    await page.screenshot({
      path: process.env.NAV_SCREENSHOTS + "/import.png",
    });
  await browser.close();
}
