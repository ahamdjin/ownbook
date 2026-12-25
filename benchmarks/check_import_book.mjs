import fs from "node:fs";
import { createHash } from "node:crypto";
import { chromium } from "../web/node_modules/playwright-core/index.mjs";
import assert from "node:assert/strict";
const cfg = JSON.parse(fs.readFileSync(0, "utf8"));
const browser = await chromium.launch({
  channel: "chrome",
  headless: true,
  args: cfg.direct ? [] : ["--host-resolver-rules=MAP 127.0.0.1:8317 127.0.0.1:" + cfg.port],
});
const page = await browser.newPage();
page.setDefaultTimeout(30000);
const frame = cfg.direct ? page : page
  .frameLocator(
    '#ledger-settings-frame',
  )
  .first();
const click = (name) =>
  frame.getByRole("button", { name, exact: true }).click();
const host = "127.0.0.1:" + (cfg.direct ? cfg.port : 8317);
const local = "http://127.0.0.1:" + cfg.port + "/api/books";
const get = async (suffix) =>
  (
    await page.request.get(local + suffix, {
      headers: { Host: host },
    })
  ).json();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
try {
  if (cfg.direct) {
    console.log("Isolated accounting screens only. Twenty shell excluded.");
    await page.goto("http://" + host + "/twenty/migration");
  } else {
    await page.goto(cfg.login, { waitUntil: "domcontentloaded" });
    await page.locator('[data-testid="workspace-dropdown"]').first().waitFor();
    await page.goto(new URL("/settings/import-data", page.url()).href, { waitUntil: "domcontentloaded" });
    await frame.getByRole("region", { name: "Import a company" }).waitFor();
  }
  assert.equal((await get("")).books[0].name, "Isolated migration test");
  let previousUpload;
  if (cfg.reuse) {
    await click(cfg.xero ? "Xero" : "Import QuickBooks files");
    await frame
      .locator('input[type="file"][multiple]')
      .setInputFiles(cfg.reports);
    await click("Continue");
    await frame
      .getByLabel(cfg.xero ? "Organisation name" : "Company name", {
        exact: true,
      })
      .fill(cfg.reuse.company);
    await frame
      .getByLabel(
        cfg.xero ? "Organisation ID or local code" : "QuickBooks company ID",
        { exact: true },
      )
      .fill(cfg.reuse.realm);
    if (!cfg.xero) {
      await frame.getByLabel("First date").fill(cfg.reuse.from);
      await frame.getByLabel("Last date").fill(cfg.reuse.through);
      await frame.getByRole("combobox", { name: "Company type" }).click();
      await frame.getByRole("option", { name: "Intuit sandbox" }).click();
    }
    await frame
      .getByRole("checkbox", {
        name: cfg.xero ? /These exports/ : /These files/,
      })
      .check();
    const response = page.waitForResponse((r) =>
      r
        .url()
        .endsWith(
          cfg.xero ? "/imports/xero-files" : "/imports/quickbooks-files",
        ),
    );
    await click("Save and review files");
    previousUpload = await (await response).json();
    assert.equal(
      previousUpload.fileReview.originals.length,
      cfg.reports.length,
    );
    await frame
      .getByRole("link", { name: "Download backup ZIP" })
      .first()
      .waitFor();
    if (cfg.vendorReports) {
      const fileDownload = page.waitForEvent("download");
      await frame.getByRole("link", { name: "Download backup ZIP" }).first().click();
      await (await fileDownload).saveAs(cfg.out + "/manual.zip");
      fs.writeFileSync(cfg.out + "/manual.id", previousUpload.capture);
      if (previousUpload.fileReview.blocked) {
        console.log("File-only archive, posting blocked", previousUpload.fileReview.blocked);
        assert.equal(await frame.getByRole("button", { name: "Create workspace from import" }).count(), 0);
      }
      assert.equal((await get("")).books.length, 1);
    }
    await click("Import data");
    console.log("PASS files saved before choosing a connected backup");
  }
  if (cfg.sandbox) {
    const c = await get("/imports/connection");
    assert.ok(c.ready && c.environment === "sandbox");
    await click("QuickBooks Online");
    await frame.getByLabel("From", { exact: true }).fill("2026-01-01");
    await frame.getByLabel("Through", { exact: true }).fill("2026-12-31");
    console.log("Reading authorized sandbox via Twenty");
    await click("Save backup");
  } else if (cfg.connectedDemo) {
    await click("Xero");
    const confirm = frame.getByRole("checkbox", {
      name: /back up the organisation with ID demo/,
    });
    const save = frame.getByRole("button", {
      name: "Save Xero backup",
      exact: true,
    });
    await confirm.waitFor();
    assert.ok(await save.isDisabled());
    await confirm.check();
    await save.click();
  } else if (cfg.xero) {
    await click("Xero");
    await frame.getByLabel("Xero exports").setInputFiles(cfg.files);
    await click("Continue");
    await frame.getByLabel("Organisation name").fill(cfg.details.company);
    if (!cfg.expected) await frame.getByLabel("Trial balance date (optional)").fill("2026-01-31");
    await frame
      .getByLabel("Organisation ID or local code")
      .fill(cfg.details.companyId);
    await frame.getByRole("checkbox", { name: /These exports/ }).check();
    await click("Save and review files");
  } else if (cfg.files) {
    await click("Import QuickBooks files");
    await frame
      .locator('input[type="file"][multiple]')
      .setInputFiles(cfg.staged ? cfg.files.slice(0, 1) : cfg.files);
    await click("Continue");
    for (const [label, key] of [
      ["Company name", "company"],
      ["QuickBooks company ID", "companyId"],
      ["First date", "from"],
      ["Last date", "through"],
    ])
      await frame.getByLabel(label, { exact: true }).fill(cfg.details[key]);
    if (cfg.details.companyType === "sandbox") {
      await frame.getByRole("combobox", { name: "Company type" }).click();
      await frame.getByRole("option", { name: "Intuit sandbox" }).click();
    }
    await frame.getByRole("checkbox", { name: /These files/ }).check();
    await click("Save and review files");
  } else {
    await click("Restore a backup ZIP");
    await frame
      .getByLabel("Backup ZIP", { exact: true })
      .setInputFiles(cfg.archive);
    await frame.getByLabel("Capture ID", { exact: true }).fill(cfg.digest);
    await click("Verify and restore");
  }
  const fail = frame.getByRole("alert").first();
  const waitForResult = async (name) => {
    await frame
      .getByRole("button", { name, exact: true })
      .or(fail)
      .first()
      .waitFor({ timeout: cfg.connectedDemo ? 30000 : 900000 });
    if (await fail.isVisible())
      throw Error((await fail.innerText()).slice(0, 200));
  };
  if (cfg.staged) {
    for (const [i, name] of ["Account List", "Open Invoices", "Unpaid Bills"].entries()) {
      const add = frame.getByRole("button", {name: "Add missing files", exact: true});
      await add.waitFor();
      await frame.getByText(new RegExp(name)).first().waitFor();
      assert.equal((await get("")).books.length, 1);
      assert.equal(await frame.getByRole("button", {name: "Verify for import", exact: true}).count(), 0);
      await add.click();
      await frame.locator('input[type="file"][multiple]').setInputFiles(cfg.files[i + 1]);
      await frame.getByRole("checkbox", {name: /These files/}).check();
      const result = page.waitForResponse((r) => r.url().endsWith("/imports/quickbooks-files"));
      await click("Save and review files");
      const saved = await (await result).json();
      assert.equal(saved.fileReview.originals.length, i + 2);
      console.log("PASS staged recovery with", name);
    }
  }
  await waitForResult("Verify for import");
  if (cfg.wrongReference) {
    await click("Add files to backup");
    await frame
      .locator('input[type="file"][multiple]')
      .setInputFiles(cfg.wrongReference);
    await frame.getByRole("checkbox", { name: /These files/ }).check();
    await click("Save and review files");
    await waitForResult("Verify for import");
    const rejected = page.waitForResponse((r) =>
      r.url().includes("/imports/verify/"),
    );
    await click("Verify for import");
    assert.equal((await rejected).status(), 400);
    await fail.waitFor();
    assert.match(await fail.innerText(), /document number/);
    assert.equal(
      await frame
        .getByRole("button", { name: "Create workspace from import" })
        .count(),
      0,
    );
    assert.equal((await get("")).books.length, 1);
    console.log(
      "PASS wrong reference blocked despite identical amounts, dates and accounts",
    );
  }
  if (cfg.reports) {
    await click("Add files to backup");
    if (cfg.wrongReference) {
      await frame.getByRole("combobox", { name: /How should/ }).click();
      await frame.getByRole("option", { name: /Replace Journal.csv/ }).click();
    }
    if (cfg.reuse) {
      await frame.getByRole("combobox", { name: "File source" }).click();
      await frame
        .getByRole("option", {
          name: new RegExp(previousUpload.capture.slice(0, 8)),
        })
        .click();
      assert.equal(
        await frame.locator('input[type="file"][multiple]').count(),
        0,
      );
      assert.ok(
        await frame
          .getByRole("button", { name: "Save and review files" })
          .isDisabled(),
      );
    } else {
      await frame
        .locator('input[type="file"][multiple]')
        .setInputFiles(cfg.reports);
    }
    await frame
      .getByRole("checkbox", {
        name: cfg.connectedDemo ? /These exports/ : /These files/,
      })
      .check();
    const sent = page.waitForRequest((r) =>
      r
        .url()
        .endsWith(
          cfg.xero ? "/imports/xero-files" : "/imports/quickbooks-files",
        ),
    );
    await click("Save and review files");
    const body = (await sent).postDataJSON();
    if (cfg.reuse) {
      assert.equal(body.savedUpload, previousUpload.capture);
      assert.deepEqual(body.files, []);
      console.log("PASS file set reused with no re-upload");
    }
    await waitForResult("Verify for import");
  }
  const [capture] = await get("/imports/catalog");
  const preview = await get("/imports/review/" + capture.id);
  const { coverage, documentErrors, verifiedFiles } = preview.receipt;
  if (cfg.files && !cfg.xero && preview.receipt.fileReview.closingBalances) {
    await frame.getByText("Balances from closing reports", { exact: true }).waitFor();
    assert.equal(preview.receipt.fileReview.manual, true);
    console.log("PASS visible closing report explanation", preview.receipt.fileReview.closingBalances);
  }
  if (cfg.connectedDemo) {
    assert.deepEqual(preview.receipt.fileReview.checks, ["TrialBalance"]);
    assert.ok(coverage.every((c) => c.state === "saved"));
  } else if (cfg.reports) {
    assert.ok(preview.receipt.fileReview.checks.includes("OpenInvoices"));
    assert.ok(preview.receipt.fileReview.checks.includes("UnpaidBills"));
    if (cfg.vendorReports) {
      const checks = preview.receipt.fileReview.checks;
      for (const name of ["Account", "Journal", "TrialBalance", "GeneralLedger"])
        assert.ok(checks.includes(name), "Missing " + name);
      console.log("PASS real QuickBooks report checks", checks.join(", "));
    }
    if (cfg.reports.length === 6 && !cfg.vendorReports)
      assert.deepEqual([...preview.receipt.fileReview.checks].sort(), [
        "Account",
        "GeneralLedger",
        "Journal",
        "OpenInvoices",
        "TrialBalance",
        "UnpaidBills",
      ]);
  }
  console.log(
    "Archive",
    verifiedFiles,
    "files,",
    documentErrors.length,
    "missing documents",
    coverage.filter((c) => c.state !== "saved").map((c) => c.name),
  );
  if (cfg.lowSpace) {
    const refused = page.waitForResponse((r) => r.url().includes("/imports/verify/"));
    await click("Verify for import");
    assert.equal((await refused).status(), 400);
    await fail.waitFor();
    assert.match(await fail.innerText(), /Low space on the accounting database/);
    assert.equal((await get("")).books.length, 1);
    assert.equal((await get("/imports/catalog"))[0].id, capture.id);
    const saved = frame.getByRole("link", { name: "Download backup ZIP" });
    const download = page.waitForEvent("download");
    await saved.first().click();
    await (await download).saveAs(cfg.out + "/download.zip");
    assert.equal(
      await frame.getByRole("button", { name: "Create workspace from import" }).count(),
      0,
    );
    console.log("PASS low-space alert, backup downloaded before retry, no extra book");
  }
  const result = page.waitForResponse(
    (r) => r.url().includes("/imports/verify/"),
    { timeout: 180000 },
  );
  await click("Verify for import");
  const proof = await (await result).json();
  assert.equal(proof.workingBookVerified, true, proof.error);
  assert.ok(proof.debits_usd && proof.journals > 0);
  assert.equal(proof.debits_usd, proof.credits_usd);
  if (cfg.files && !cfg.xero) {
    assert.equal(proof.realm, cfg.details.companyId);
    assert.equal(proof.environment, cfg.details.companyType ?? "production");
    assert.deepEqual(proof.period, [cfg.details.from, cfg.details.through]);
    console.log("PASS file import matched company ID, environment and period");
  }
  if (cfg.expected) {
    for (const [field, value] of Object.entries(cfg.expected)) {
      assert.equal(proof[field], value, "Source control mismatch for " + field);
    }
  } else if (cfg.xero) {
    assert.equal(proof.trialVerified, true);
    assert.equal(proof.journals, cfg.destinations ? 6 : 4);
    assert.equal(proof.debits_usd, cfg.destinations ? "460.00" : "405.00");
  } else if (cfg.files) {
    assert.equal(proof.journals, 6);
    assert.equal(proof.open_invoices_usd, "3850.00");
    assert.equal(proof.open_bills_usd, "950.00");
  }
  console.log(
    "Verified",
    JSON.stringify(
      Object.fromEntries(
        [
          "journals",
          "source_lines",
          "debits_usd",
          "credits_usd",
          "open_invoices_usd",
          "open_bills_usd",
          "trialVerified",
        ].map((k) => [k, proof[k]]),
      ),
    ),
  );
  const uploads = [...(cfg.files ?? []), ...(cfg.reports ?? [])];
  if (uploads.length) {
    const inventory = preview.receipt.fileReview.originals;
    for (const path of uploads) {
      const bytes = fs.readFileSync(path);
      const digest = createHash("sha256").update(bytes).digest("hex");
      assert.ok(
        inventory.some(
          (row) => row.sha256 === digest && row.bytes === bytes.length,
        ),
      );
      const raw = await page.request.get(
        local + "/imports/originals/" + capture.id + "/" + digest,
        { headers: { Host: host } },
      );
      assert.ok(
        raw.ok() && bytes.equals(await raw.body()),
        "Upload did not round-trip",
      );
    }
    console.log(
      "PASS every uploaded file downloaded byte-for-byte",
      uploads.length,
    );
  }
  const backup = await page.request.get(
    local + "/imports/download/" + capture.id,
    { headers: { Host: host } },
  );
  assert.ok(backup.ok());
  // A low-space test restores the exact backup downloaded while verification
  // was blocked, even though verification has now succeeded on retry.
  if (!cfg.lowSpace) fs.writeFileSync(cfg.out + "/download.zip", await backup.body());
  fs.writeFileSync(
    cfg.out + "/check.json",
    JSON.stringify({
      capture: preview.receipt.capture,
      xero: capture.provider === "Xero",
      proof,
    }),
  );
  await waitForResult("Create workspace from import");
  await frame.getByLabel("Balances at import").waitFor();
  if (cfg.files || cfg.reports) {
    const checks = await frame.getByLabel("Matched reports").innerText();
    if (cfg.connectedDemo) {
      assert.match(checks, /Matched with connected records.*Trial Balance/);
    } else if (cfg.reports) {
      assert.match(checks, /Open Invoices.*Unpaid Bills/);
      if (cfg.reports.length === 6 || cfg.vendorReports)
        assert.match(
          checks,
          /General Ledger.*Trial Balance.*Journal.*Account List/,
        );
    } else {
      assert.match(
        checks,
        /Journal checked against.*(General Ledger|Trial Balance)/,
      );
    }
    console.log("PASS visible report checks", checks);
  }
  if (cfg.files && !cfg.expected && !cfg.connectedDemo) {
    const balances = await frame.getByLabel("Balances at import").innerText();
    assert.match(balances, cfg.xero
      ? /Unpaid invoices\s+\$100\.00\s+Unpaid bills\s+\$55\.00\b/
      : /Unpaid invoices\s+\$3,850\.00\s+Unpaid bills\s+\$950\.00\b/);
  }
  await click("Create workspace from import");
  const dialog = frame.getByRole("dialog");
  await dialog.getByLabel("Workspace name").fill("Imported QA");
  const saved = page.waitForResponse(
    (r) => r.url().endsWith("/api/books") && r.request().method() === "POST",
    { timeout: 180000 },
  );
  await dialog
    .getByRole("button", { name: "Create workspace", exact: true })
    .click();
  const newBook = await (await saved).json();
  assert.ok(newBook.id, newBook.error);
  await dialog.waitFor({ state: "detached" });
  await frame.getByText("Imported QA", { exact: true }).first().waitFor();
  await page.reload({ waitUntil: "domcontentloaded" });
  await frame.getByText("Imported QA", { exact: true }).first().waitFor();
  await frame.getByText("Where is your data?", { exact: true }).waitFor();
  const reopened = await get("/" + newBook.id);
  assert.equal(reopened.company.name, "Imported QA");
  assert.equal(reopened.acts.length, proof.journals);
  const checked = (await get("/imports/catalog")).find(
    (c) => c.id === capture.id,
  );
  const due = {};
  for (const kind of ["Invoice", "Bill"]) {
    due[kind] = reopened.acts
      .filter((a) => a.kind === kind)
      .reduce((total, a) => total + a.balance, 0);
  }
  assert.deepEqual(checked.outstandingCents, due);
  console.log(
    "PASS reopened document balances (cents)",
    due,
    cfg.xero ? "closing trial verified" : "separate API opening and closing trial balances supplied",
    checked.trialVerified,
  );
  if (cfg.sandbox) assert.equal(checked.trialVerified, true);
  assert.equal(checked.workspaces.filter((x) => x.exact).length, 1);
  await frame
    .getByRole("region", { name: "Saved imports" })
    .getByRole("button")
    .filter({ hasText: "In workspace" })
    .first()
    .click();
  await frame.getByText("Current workspace", { exact: true }).waitFor();
  if (cfg.destinations) {
    const tabs = cfg.xero
      ? { invoices: ["INV1"], bills: ["B1"], transactions: ["SP-09", "SR-06"] }
      : { invoices: ["INV-1042", "INV-1043"], bills: ["B-138"], transactions: ["EXP-42", "PMT-77"] };
    for (const [tab, refs] of Object.entries(tabs)) {
      await page.goto("http://" + host + "/twenty/" + tab);
      for (const ref of refs) {
        const row = page.getByRole("row").filter({ hasText: ref });
        await row.first().waitFor({ timeout: 8000 });
        assert.equal(await row.count(), 1, ref);
        console.log("PASS", tab, (await row.innerText()).replace(/\s+/g, " "));
      }
    }
  }
  assert.deepEqual(errors, []);
  console.log(
    cfg.direct ? "PASS created separate local book in isolated accounting UI and matched imported source" :
    "PASS created separate local book via Twenty and matched imported source",
  );
} finally {
  await browser.close();
}
