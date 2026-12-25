import { chromium } from "../web/node_modules/playwright-core/index.mjs";
import assert from "node:assert/strict";
import fs from "node:fs";
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const cases = JSON.parse(fs.readFileSync(0, "utf8"));
  for (const incomplete of [true, false])
    for (const x of [false, true]) {
      const p = await browser.newPage();
      p.setDefaultTimeout(7000);
      p.on("pageerror", (e) => console.log(e.message));
      const click = async (name) =>
        p.getByRole("button", { name, exact: true }).click();
      try {
        await p.goto(
          "http://127.0.0.1:" + process.argv[2] + "/twenty/migration",
        );
        await click(x ? "Xero" : "Import QuickBooks files");
        const data = structuredClone(cases[Number(x)]);
        if (incomplete)
          data.files = data.files.filter((f) => f.name === "Trial Balance.csv");
        if (!incomplete) {
          if (x) {
            const invoice = data.files.find((f) => f.name === "Invoices.csv");
            invoice.data = Buffer.from(
              Buffer.from(invoice.data, "base64")
                .toString()
                .replace(
                  "AmountDue",
                  "AmountDue,TrackingName1,TrackingOption1,LineAmount",
                )
                .replace(
                  "125,100",
                  "125,100,Region,West,75\nMaple,INV1,01/02/2026,01/15/2026,125,100,Region,East,50",
                ),
            ).toString("base64");
          } else {
            data.files.push({
              name: "Vendors.csv",
              data: Buffer.from(
                "Vendor,Email,Project Reference\nABC,a@example.com,0005\n",
              ).toString("base64"),
            });
          }
        }
        data.files.push({
          name: "Regional detail.csv",
          data: Buffer.from(
            "Territory,Dispatch,Dispatch,Empty\nEast,0007,0008,\nWest,0033,0034,\n",
          ).toString("base64"),
        });
        data.files.push({
          name: "receipt.pdf",
          data: Buffer.from("%PDF-1.7").toString("base64"),
        });
        if (x)
          data.files.push({
            name: "Contacts.csv",
            data: Buffer.from("ContactName,EmailAddress\n").toString("base64"),
          });
        await p.locator("input[type=file][multiple]").setInputFiles(
          data.files.map((f) => ({
            name: f.name,
            mimeType: "application/octet-stream",
            buffer: Buffer.from(f.data, "base64"),
          })),
        );
        await click("Continue");
        await p
          .getByLabel(x ? "Organisation name" : "Company name", { exact: true })
          .fill(data.company);
        await p
          .getByLabel(
            x ? "Organisation ID or local code" : "QuickBooks company ID",
            { exact: true },
          )
          .fill("7890");
        if (!x) {
          await p.getByLabel("First date").fill("2026-01-01");
          await p.getByLabel("Last date").fill("2026-12-31");
        }
        await p
          .getByRole("checkbox", { name: /These files|These exports/ })
          .check();
        await click("Save and review files");
        if (incomplete) {
          await p.getByRole("button", { name: "Add missing files" }).waitFor();
        } else {
          await click("Verify for import");
          await p
            .getByRole("button", { name: "Create workspace from import" })
            .waitFor({ timeout: 45000 });
          await p
            .getByText("Account totals matched", { exact: true })
            .first()
            .waitFor();
        }
        const region = p.getByRole("region", { name: "File coverage" });
        await region.waitFor();
        const dl = p.waitForEvent("download");
        await click("Download coverage report");
        const review = JSON.parse(fs.readFileSync(await (await dl).path()));
        assert.equal(review.fileReview.originals.length, data.files.length);
        const originals = p.locator("details").filter({
          has: p.locator(":scope > summary").filter({ hasText: "Download original files" }),
        });
        await originals.locator("summary").click();
        assert.equal(await originals.getByRole("link").count(), data.files.length);
        for (const file of data.files) {
          const href = await originals.getByRole("link", { name: file.name, exact: true }).getAttribute("href");
          const response = await p.request.get(new URL(href, p.url()).href);
          assert.equal(response.status(), 200);
          assert.deepEqual(await response.body(), Buffer.from(file.data, "base64"));
        }
        await originals.locator("summary").click();
        if (!incomplete) {
          if (x) {
            assert.deepEqual(review.fileReview.documentCounts[0], {
              report: "Invoices",
              rows: 2,
              documents: 1,
            });
            assert.ok(
              (await region.innerText()).includes(
                "Invoices · 1 document from 2 rows",
              ),
            );
          }
          const field = x ? "Region" : "Project Reference";
          assert.ok(
            review.fileReview.customFields.some((item) => item.name === field),
          );
          await p.getByText("Custom fields detected", { exact: false }).click();
          await p
            .getByText(field + " · ", { exact: false })
            .first()
            .waitFor();
        }
        assert.ok(review.coverage.reportOnly.includes("Regional detail.csv"));
        if (!incomplete) {
          await click("Match attachments");
          await p
            .getByRole("button", { name: "Review link" })
            .first()
            .waitFor();
          await p
            .locator("summary")
            .filter({ hasText: "Reconcile import" })
            .click();
          await click("Review unmatched rows");
          await p.getByRole("checkbox", { name: "Unmatched only", checked: true }).waitFor();
          assert.ok(await p.getByRole("checkbox", { name: "Unmatched only" }).isChecked());
          await p.getByRole("checkbox", { name: "Unmatched only" }).uncheck();
        } else
          await p
            .locator("summary")
            .filter({ hasText: "Browse report fields" })
            .click();
        const rows = p.getByRole("region", { name: "Source report rows" });
        await rows.getByText("0007").waitFor();
        await p.getByLabel("Search report values").fill("0033");
        await p.getByText("1 matching row", { exact: false }).waitFor();
        assert.ok(!(await rows.innerText()).includes("0007"));
        const download = p.waitForEvent("download");
        await p.getByText("Download all rows (JSON)").click();
        const table = JSON.parse(
          fs.readFileSync(await (await download).path()),
        );
        assert.equal(table.records.length, 3);
        assert.equal(table.records[1].values[1], "0007");
        assert.notEqual(table.fields[1].id, table.fields[2].id);
        assert.equal(table.fields[3].populated, 0);
        assert.equal(review.coverage.archived.includes("receipt.pdf"), true);
        assert.equal(review.coverage.missing.includes("Journal"), incomplete);
        assert.equal(review.accounting === null, incomplete);
        assert.equal(
          review.state,
          incomplete ? "Needs review" : "Account totals matched",
        );
        for (const action of review.coverage.actions)
          assert.ok((await region.innerText()).includes(action));
        if (x) {
          if (!incomplete) {
            assert.ok(review.coverage.categoryIssues.length > 0);
            await region
              .getByText("Categories to review", { exact: false })
              .click();
            for (const item of review.coverage.categoryIssues)
              assert.ok(
                (await region.innerText()).includes(item.label || item.name),
              );
          }
          assert.deepEqual(review.coverage.empty, ["Contacts.csv"]);
          assert.ok(review.additionalExportsToCheck.includes("Contacts"));
          assert.ok(!review.coverage.absent.includes("Contacts"));
        } else
          assert.ok(
            !review.missingReports.includes("General Ledger or Trial Balance"),
          );
        await p
          .locator("summary")
          .filter({ hasText: "Reconcile import" })
          .click();
        const downloaded = p.waitForEvent("download");
        await p
          .getByText("Download reconciliation and source rows (JSON)")
          .click();
        const reconciliation = JSON.parse(
          fs.readFileSync(await (await downloaded).path()),
        );
        assert.equal(
          reconciliation.sourceRows.length,
          review.fileReview.reconciliation.rows,
        );
        if (!incomplete) {
          await click("Review row 3");
          const editor = p.getByRole("region", { name: "Correct import" });
          await editor.getByLabel("2. Dispatch").fill("0055");
          await editor.getByLabel("Link to").click();
          await p
            .getByRole("option", { name: /^Invoice · / })
            .first()
            .click();
          const revision = p.waitForResponse((r) =>
            r.url().endsWith("/imports/revise"),
          );
          await editor
            .getByRole("button", { name: "Save new version" })
            .click();
          const answer = await (await revision).json();
          assert.equal(answer.fileReview.reconciliation.Linked, 1);
          assert.equal(
            Object.values(answer.fileReview.changes)[0].values[
              table.fields[1].id
            ],
            "0055",
          );
          await p
            .getByText("Correction saved in a new backup.", { exact: false })
            .waitFor();
        }
        console.log(
          review.provider,
          review.state,
          review.fileReview.originals.length,
          "originals",
        );
      } catch (e) {
        console.log((await p.locator("body").innerText()).slice(0, 1000));
        throw e;
      }
      await p.close();
    }
} finally {
  await browser.close();
}
