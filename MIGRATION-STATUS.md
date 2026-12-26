# Migration verification · 19 December 2026

Paths under `data/` and `output/` identify local evidence from historical runs. These files are excluded from Git to protect company and session data. Use the [test guide](migration_quality/README.md) for new checks.

## QuickBooks files-only migration

**Full-year US sandbox passed with the connector disconnected.** The Twenty browser test (`data/migration-audit/connection-dec19-full-final.log`) uploaded the original QuickBooks ZIP, Account List, Open Invoices and Unpaid Bills. The journal balanced at $80,890.15 per side. All four original uploads were recovered byte for byte. The restored book matched the original and accepted an invoice receipt and a bill payment. Repeating both requests left exactly 128 entries.

Independent comparison (`data/migration-audit/connection-dec19-full-parity.log`) opened the API archive only after closing the manual database. All 126 grouped transactions, 325 monetary posting lines, 72 document records and 46 account movements agreed. The document comparison used transaction date, type, reference, fully qualified contact, amount and remaining balance. It does not compare internal IDs, application dates or line descriptions. Ten nonmonetary rows matched across both reports and remain in the source files.

Staged upload (`data/migration-audit/connection-dec19-full-staged.log`) produced the same capture ID as one upload. The app refused mismatched company headings and closing dates. Browser recovery (`data/migration-audit/connection-dec19-full-stepwise.log`) exercised adding the three missing reports in sequence. Combined backup (`data/migration-audit/connection-dec19-full-combined.log`) also passed.

**What can be recovered** · The open reports proved the remaining balances on 20 invoices ($5,281.52) and five bills ($1,602.67). For 50 records the importer used the closing reports to reconcile settled amounts by contact. It exposes related records only for a uniquely determined split. The files lack some individual application links, tax return details and stock quantities. The employee list, balance sheet and profit and loss spreadsheets remain in the original ZIP. This test covered one USD accrual sandbox with history starting from zero.

Standard tests (`data/migration-audit/connection-dec19-full-suite.log`) passed 345 checks and skipped two PostgreSQL tests. Isolated PostgreSQL (`data/migration-audit/connection-dec19-full-tryton.log`) passed all 35 checks including both skips. Type check and build (`data/migration-audit/connection-dec19-full-build.log`) and 15 navigation checks (`data/migration-audit/connection-dec19-full-nav.log`) passed.

## QuickBooks sandbox in Twenty

Ardia provided original QuickBooks Online exports for the same US sandbox as the fresh API run. The tests used the live Twenty interface with disposable accounting storage. No production company was accessed. Both existing workspace files had unchanged SHA-256 hashes across the accounting service reload and navigation checks.

| Source and 2026 cutoff | Verified result |
| --- | --- |
| Fresh API, December 31 (`data/migration-audit/connection-dec19-live.log`) | 317 files, including 60 of 60 requested documents. The API saved 40 entity categories, 30 reports and recent changes. Both trial balances passed. The fresh restore matched the reopened book on 126 entries, 72 documents and 46 account balances. |
| Original Excel exports and API, December 31 (`data/migration-audit/connection-dec19-vendor.log`) | The browser saved the bulk ZIP and three separate workbooks, downloaded and restored the files-only backup, then reused the saved uploads without resending them. All four originals matched byte for byte. Journal, General Ledger, Trial Balance, Account List, Open Invoices and Unpaid Bills agreed with the connected book. The 325 monetary lines balanced at $80,890.15 per side. Twenty open invoices totaled $5,281.52 and five unpaid bills totaled $1,602.67. Two new payments with retries produced exactly 128 entries. |
| Original files alone, August 17 (`data/migration-audit/connection-dec19-short.log`) | Separate January 1–August 17 export before the first payment, plus the Account List. The General Ledger and closing Trial Balance matched the journal. Four entries, 12 lines, $5,701.75 per side, $401.75 due from customers and $300 due to vendors. A clean restore matched 3 documents and 9 balances. Two payments and retries brought the book to 6 entries. No independent opening trial report was supplied for this route. |

Intuit flagged five coverage gaps. The region excludes TaxPayment, TaxSummary access was denied, Project requires additional access, ChangeOrder lacks a full list and LinkedRecords includes unresolved time references. Journal effects can still be present when the related source record is unavailable. The sandbox returned no attachments, so this run cannot prove live attachment recovery.

Standard suite (`data/migration-audit/connection-dec19-suite.log`) ran 341 tests, with 339 passes and two PostgreSQL skips. All 29 isolated checks (`data/migration-audit/connection-dec19-tryton.log`) passed including both skips. All 15 navigation checks (`data/migration-audit/connection-dec19-nav.log`) passed. Xero remains offline.

## Earlier recovery on 18 December

**Local service recovered on 18 December at 14:28 PKT** · [Import data in Twenty](http://127.0.0.1:8325/accounting/import-data) and the import catalog both returned HTTP 200. Earlier migration tests left PostgreSQL databases after their temporary SQLite directories closed. This filled the dedicated volume and caused HTTP 503 responses. After approval, 36 empty databases named Isolated migration test were backed up and individually restored on a temporary PostgreSQL server. Each passed the checksum, identity, empty transaction, schema table count and account count checks before removal. No other existing database was removed. Private backup inventory (`data/migration-audit/empty-tests-20261218/verified-backups.json`) · Removal log (`data/migration-audit/empty-tests-20261218/removed.jsonl`)

The volume has approximately 1.1 GiB free after recovery. Disk settings were unchanged. Both working SQLite files matched their pre-cleanup hashes. Read-only audits matched Tryton on the 22-entry sample book and the 128-entry sandbox book. There were no outstanding prepared transactions. The accounting API now checks for at least 512 MiB on the host and database volume before verifying an import or creating a book. This safety margin does not estimate the space needed for a large import. [Storage check](tryton_engine/README.md#available-storage)

All 15 navigation checks (`data/migration-audit/connection-recovery-final.log`) passed against the running Twenty app after recovery. They covered the saved import screen, ZIP and ID links, imported records, and the invoice-to-payment flow on a narrow display.

The [test server](benchmarks/README.md#disposable-tryton-storage) now isolates PostgreSQL data and pending markers for the migration browser tests. The standard suite ran 338 tests, with 336 passing and two requiring PostgreSQL. All 37 selected Tryton tests passed in isolation, including both skipped tests. The suites overlap.

**Storage failure and retry** · After the outage the real Twenty interface used a disposable accounting registry and a private Tryton server. It reused six reconstructed CSVs with a saved Intuit sandbox ZIP, simulated a full accounting volume on the first verification, showed a warning and allowed the backup to be downloaded before retry. No extra workspace was created on failure. On retry, the six reports matched. Independent restoration of that pre-retry ZIP agreed with the reopened book on 126 entries, 72 documents and 46 account balances. The posted debit and credit totals each equaled $80,890.15. A receipt and a bill payment with duplicate retries left 128 entries. The same low-space and retry scenario also passed through Twenty for generated QuickBooks uploads, Xero file uploads and the offline Xero SDK simulation. Each pre-retry download was independently restored before checking payments. This proves recovery from a refused verification while the UI and archive service are available. It does not simulate loss of the archive disk.

The generated QuickBooks test-company set also passed on direct accounting screens with each company type. The test matched company ID, environment and period. Both uses were local and offline. No production credentials or live data were used.

The [isolated browser test](benchmarks/check_qbo_workflow.py) passed at 14:19 PKT with synthetic QuickBooks responses. The accounting screens captured and restored a backup, reopened a five-entry Tryton book, applied a $1,500 receipt and a $150 bill payment, then reopened it with seven entries. Both paid balances were zero and the other invoice still had $1,849.99 due. The downloaded originals, custom fields and payment links matched. The temporary cluster shut down and its directory was removed. This run bypassed the unavailable Twenty shell and did not use a live provider.

**Settings → Import data** is the main migration screen. [Manual and combined workflow](qbo_files/README.md) · [API guide](API.md#quickbooks-preservation-api). Import data is a core workflow. Coverage depends on the available source records and permissions. All tests used synthetic companies or Intuit sandbox data.

## What the current tests prove

The [acceptance runner](benchmarks/README.md#untouched-test-company-files) now supports unchanged QuickBooks exports both alone and with a saved API backup. Genuine Xero exports remain unverified. Account balances alone cannot prove recovery of payroll, attachments, custom fields or other records.

| Evidence | Result |
| --- | --- |
| Live QuickBooks API | The first attempt failed during DNS resolution. A second attempt returned an incomplete archive and correctly failed verification. After switching to a session scoped to one backup, a new sandbox capture saved 317 files including all 60 requested documents. The book reopened in Tryton. The downloaded ZIP restored into a clean database and matched 126 entries, 325 lines, $80,890.15 each side, $5,281.52 receivable and $1,602.67 payable. No production company was accessed. |
| QuickBooks upload | Generated XLSX ZIP and two CSVs. All three downloaded unchanged. Independent restore matched 6 entries, 13 lines, $24,200 per side, $3,850 unpaid invoices and $950 unpaid bills. |
| QuickBooks combined | The saved Intuit sandbox ZIP plus six CSVs reconstructed from the API. Twenty displayed all six matches. The browser retrieved every CSV unchanged. A clean restore agreed with the reopened book on 126 entry IDs and dates, 72 document totals and balances, and 46 account balances. A receipt and a bill payment with retries left 128 entries. |
| Xero upload | Five generated CSVs downloaded unchanged. The journal, trial balance and restore agreed on 4 entries, 8 lines, $405 per side, $100 receivable and $55 payable. Two payments and retries left 6 entries. A one-cent discrepancy blocked verification. |
| Xero connection | Twenty used XeroTrust and pyxero with simulated HTTP responses. The test selected the intended tenant from two, requested 23 categories, checked journal offsets and invoice pages, matched a supplemental Trial Balance and retrieved the original CSV unchanged. Restore matched 4 entries, 3 documents and 6 account balances. Two payments with retries left 6 entries. Live authorisation remains untested. The [Journal API](https://developer.xero.com/documentation/api/accounting/journals/) requires separate access. |
| Browser | Fifteen local navigation checks passed, including Xero, native records and saved import links. The creation tests used the Twenty interface with an isolated accounting registry. No separate full CRM deployment was provisioned. |

### Combining saved files in Twenty

The browser saved the reconstructed QuickBooks reports and a separate offline Xero Trial Balance before opening each provider’s connected backup. **Add files to backup → File source** reused each saved upload with no file contents sent a second time. All original bytes were recovered from the combined captures. [Server tests](tests/test_saved_uploads.py) rejected a different provider, company ID, company name, environment, QuickBooks period, Xero tenant and altered original. An identical replay kept the same capture ID.

Changing just one invoice number in the sandbox journal kept all money, account and date totals equal. Twenty blocked creation. After file replacement, all six control reports passed and the book restored independently. The [posting checks](qbo_files/identities.py) compare available identifiers on each equal-value line and permit verified parent-qualified customer names. Blank identifiers cannot establish document identity.

A separate attempt to use the reconstructed reports alone exposed a placeholder date on continuation rows. The parser now accepts that marker only after a dated, unfinished transaction. The sandbox contains credit, tax and inventory activity that still requires additional evidence. The six-report result verifies the combined path only.

### What the report checks cover

The [six-report test](benchmarks/README.md#sandbox-comparison-with-six-reports) includes 335 journal rows, 335 ledger rows, 89 accounts, 46 trial-balance rows, 20 open invoices and 5 unpaid bills. Ten rows on each detailed report had no monetary effect. The comparison matched 325 postings and checked the zero-value rows against API evidence. These files came from the same backup. This exercises parsing and reconciliation, but it is not independent evidence from a second external export.

The [negative tests](qbo_files/test_controls.py) rejected omitted, duplicated, redated and changed ledger postings even when net amounts were unchanged. They also rejected an unconfirmed zero row and a nonzero opening. A Trial Balance alone cannot reveal all offsetting errors. A retry test now reuses the identical input bytes because regenerating an Excel workbook can change its embedded timestamp.

The generated manual QuickBooks restore compared 6 entry IDs and dates, 4 document balances and 8 account balances. The generated Xero restore compared 4 entries, 3 documents and 6 account balances. All four scenarios used isolated local registries. No native vendor download or live Xero session was available for this check.

The [Xero failure tests](xero_files/test_files.py) simulate an empty HTTP body, missing collection, repeated invoice page, stalled journal offset, lost connection and rate limits. Incomplete captures remain available for inspection. They cannot create a verified book. A repeated or excessive rate limit marks the current and remaining categories unavailable.

## Tools and reuse

- Keep the existing pinned [dlt-quickbooks](https://github.com/jpig18/dlt-quickbooks) OAuth integration and [XeroTrust](https://github.com/cjw296/xerotrust) export readers. The upstream Apache 2.0 and MIT notices remain in place. Use the existing spreadsheet readers, archive format and Tryton checks across both paths.
- [Airbyte’s QuickBooks source](https://github.com/airbytehq/airbyte/blob/master/docs/integrations/sources/quickbooks.md) is an extraction alternative. A second connector would still require document checks, reconciliation, restore and duplicate protection. The [official Xero SDK](https://github.com/XeroAPI/xero-python) is another client option if future endpoint coverage warrants it.
- [Intuit’s Dataswitcher guide](https://quickbooks.intuit.com/learn-support/en-uk/help-article/migrate-services/comprehensive-guide-dataswitcher/L22WWA0As_GB_en_GB) is a workflow reference. No proprietary source was imported. No extra code permissions were needed for this change.

The latest live run still flagged TaxPayment, TaxSummary, Project, ChangeOrder and LinkedRecords. The saved-import list now identifies missing core reports before verification. Inspect [the coverage limits](#gaps-to-review-before-relying-on-a-backup) before switching. Sandbox checks ran in disposable storage. The saved primary workspace has not been replaced.

## Earlier verification on 18 December

| Path | Earlier evidence |
| --- | --- |
| API | A fresh 2026 USD accrual sandbox capture saved 40 entity categories, 30 reports, a recent changes dataset and all 60 requested PDFs. All 317 archived files matched their hashes. A clean restore verified 325 journal lines across 126 entries. Debits and credits each equaled $80,890.15. Trial balances matched. Twenty open invoices totaled $5,281.52 and five unpaid bills totaled $1,602.67. |
| Manual | Generated XLSX inside a ZIP plus CSV reports, an account list, contacts and a service item produced six transactions and 13 journal lines. The Twenty browser test matched a payment on screen, verified a temporary book, enabled workspace creation and retrieved the uploaded ZIP byte for byte. The local API test created and reopened the book, settled an invoice and a bill and retried both. Eight entries remained. |
| Combined | An Intuit sandbox Trial Balance rendered as CSV agreed with that same restored API capture. The combined book reopened in Tryton with 126 entries, then 128 after two local payments and their retries. A separate simulated API fixture caught a one-cent discrepancy, retained previous supplemental files and filled a missing contact email without changing the original backup. |
| Production | Routing and environment safeguards were tested against a simulated provider only. The local app requires a preauthorized connection. No real company was accessed. |

## Earlier local test results

The fresh QuickBooks Online run went through source selection, capture, verification, book creation and reload in Twenty. A separate ZIP restore produced the same 126 entries and outstanding balances. Both passed the Tryton checks after the fix for a navigation error immediately following book creation.

- The standard suite passed 323 of 325 tests and skipped two requiring Tryton PostgreSQL. All 24 tests in the separate Tryton run passed, including both skipped tests for interruption recovery and parallel import previews. The two runs overlap.
- The frontend build and type check passed. Fifteen browser checks passed against the running local app, including the saved backup review, matching ZIP and ID links, native records and navigation.
- The [combined browser test](benchmarks/check_quickbooks_files.mjs) passed file correction, payment allocation, download, simulated API, restore, saved import search and catalog checks. The [book test](benchmarks/check_import_book.py) separately exercised creation, reload and local settlements.

## Reopening a book and using it

These [browser checks](benchmarks/README.md) submitted the creation dialog in Twenty against an isolated local accounting registry. Each book was reopened after page reload and checked against Tryton. The original book remained unchanged. These runs did not provision a separate Twenty CRM installation, sync contacts to a live workspace, send email or move funds.

| Source | Entries before → after | Unpaid invoices at import | Unpaid bills at import | Independent check |
| --- | ---: | ---: | ---: | --- |
| Restored Intuit sandbox ZIP | 126 → 128 | $5,281.52 | $1,602.67 | API trial balances matched |
| Generated QuickBooks uploads | 6 → 8 | $3,850.00 | $950.00 | Uploaded Trial Balance agreed with the journal |
| Generated Xero CSVs | 4 → 6 | $100.00 | $55.00 | Separate closing Trial Balance matched |
| Offline Xero client and CSV | 4 → 6 | $100.00 | $55.00 | Local SDK responses matched a supplemental Trial Balance |
| Offline Xero demo ZIP | 4 → 6 | $100.00 | $55.00 | Journal only, no independent trial balance |

For each row the test recorded a receipt and a bill payment locally and retried both. Exactly two new moves posted. The two selected documents had zero remaining balance. The offline ZIP test used a previously prepared OwnBook backup. The connection test used simulated Xero responses. Live Xero and untouched Xero downloads remain unverified.

The browser also rejected the wrong recovery ID, discarded an invalid ID file and restored with the saved ID file. A simulated combined import blocked workspace creation on a one-cent Trial Balance error. Replacing the uploaded report allowed verification of the original five transactions. A separate API check retained the linked supplement and reproduced the same capture ID as a clean import with the correct report.

## Gaps to review before relying on a backup

- Intuit rejected TaxPayment in the sandbox region and denied TaxSummary access. Project access requires an eligible plan and scope. Only referenced change orders can be checked. Three of 1,906 references were unresolved, including time activities. Check the missing records against QuickBooks and save supporting exports separately.
- The company currency count was unconfirmed. Rate history covers currencies found in the records. Recent changes lack tax payments.
- A verified journal does not establish complete payroll, deleted records, every attachment or complete migration of every custom field. Only supplied files can be preserved in a manual import. Unsupported content may stay archive-only. Test a genuine user-interface export before claiming support for a new layout.
- No test payments were sent to Intuit. The latest checks ran in isolated local storage. They did not replace the previous QA workspace.

## Earlier check · 17 December 2026


The authenticated Intuit sandbox test passed the accounting checks for one US test company. Five datasets remain unavailable. Three saved datasets carry additional coverage notes. Keep access to the original company. Matching ledger balances cannot establish that the API returned every record or attachment.

## Open the local test book

Open [Twenty](http://127.0.0.1:8325/accounting/import-data). Use **Switch or create workspace → QuickBooks sandbox QA**. The workspace includes two local test payments. The QA workspace remains bound to the first import. The latest verified backup is in **Import data** in the primary workspace and preserves the original balances. No payments were sent to Intuit.

| Check | Observed result |
| --- | --- |
| Source | Intuit sandbox, USD accrual, 1 January through 31 December 2026 |
| Journal and general ledger | 325 monetary lines, 126 entries, debits and credits each $80,890.15 |
| Opening and closing trial balances | Matched the source reports |
| Open invoices at import | 20 totaling $5,281.52, matched customer aging detail and summary |
| Unpaid bills at import | 5 totaling $1,602.67, matched vendor aging detail and summary |
| Archive | 60 requested PDFs saved. All 325 stored files in the refreshed ZIP matched their SHA-256 hashes after download. The ZIP restored and verified in a clean database. |
| Local changes | Received $362.07 and recorded a $205.00 bill payment. Open amounts became $4,919.45 and $1,397.67. |
| Restart | Tryton matched 128 posted entries and 89 accounts. Twenty showed 31 invoices and 15 bills across all statuses. Two repeat syncs made zero changes. |

124 postings matched source transactions, including the four opening inventory adjustments. Two sales tax payments relied on matching journal and ledger evidence. One additional credit application had no separate cash posting. Four estimates and three purchase orders remain source records. The working book includes 14 service items. The first QA book retains its original mapping. New imports can use the four inventory products as an opening snapshot. Payroll, full deletion history and general attachment coverage have not been established.

### Repeat imports and company separation

- Through the temporary HTTP service, ten synthetic QuickBooks companies with the same name and distinct realm IDs produced ten separate books. Each verified source pointed to its own book after restart. This test used no live authorizations or additional Twenty servers.
- The local Twenty workspace menu opened Import data and matched a newer saved sandbox backup to QuickBooks sandbox QA. The copy action stayed disabled until confirmed. The test cancelled without changing either existing workspace.
- In a separate, temporary browser test a verified synthetic import created a book and a confirmed second copy. Both had five transactions. The original empty book was unchanged. The offline Xero test matched a changed export of the same tenant to the existing book.
- A disposable Tryton replay of the saved sandbox ZIP verified the original 126 journals and both aging balances. Converting a purchase order to a draft bill preserved those postings after reload.

### Optional conversion checks

With all imports of the optional package blocked, the stored sandbox ZIP restored into a fresh Tryton book. The reopened API returned 126 entries, four estimates and three purchase orders. Debits and credits each totaled $80,890.15. Open customer and vendor totals remained $5,281.52 and $1,602.67. Order 1002 was retained for review because its draft requires the optional inventory match. This was a local replay with the [optional package](qbo_conversion/README.md#optional-dependency) disabled.

### Workforce and payment terms

The Twenty archive review (`data/integration/workforce-in-twenty.png`) showed two employees, no returned time rows and two unavailable time links. A fresh disposable Tryton book restored from the saved sandbox ZIP displayed both employees (`data/integration/workforce-staff.png`) and kept the original 126 entries. This was a local replay. Contractor time, breaks and draft terms were checked using synthetic inputs. These checks do not establish live payroll or time-entry coverage. See the [conversion map](qbo_conversion/README.md).

### Opening stock and order conversion

Twenty preview (`data/integration/stock-in-twenty.png`) · Opening stock in a disposable book (`data/integration/stock-table.png`) · Bill draft (`data/integration/stock-bill.png`)

Rechecked the saved Intuit sandbox capture locally. Four products, 83 units and $596.25 matched the valuation summary, item list and closing inventory asset balance. The new book reopened with the original 126 entries and unchanged aging totals. Two linked purchase orders and four linked estimates remained review-only. Purchase order 1002 produced a $125 draft and reopened in the browser. In a disposable Tryton book, posting debited Inventory Asset and credited Accounts Payable. Retrying the same request retained 127 entries and the original opening quantities. No new writes to Intuit or the existing QA book.

The tax, discount and currency tests used synthetic forms. A $4,500 estimate with 10% discount and 8% tax produced a $4,374 invoice. A CAD 25 order at 0.75 produced an $18.75 USD bill. See [conversion adapters](qbo_conversion/README.md).

### Second sandbox check

The first backup had eight blocked datasets. A second backup through Twenty recovered the four inventory records and recurring templates. Intuit repeated an exchange rate page, so a separate date-based read was made against the same sandbox. Those 25 responses were replayed through the updated capture code into a separate copy. The old captures remain unchanged. The three journal exports matched byte for byte. Twenty verified the new copy and a clean restore passed the Tryton checks.

Private sandbox ZIP (`data/verified-intuit-sandbox/sandbox-backup.zip`) · Capture ID (`data/verified-intuit-sandbox/capture-id.txt`) · Record links in Twenty (`data/integration/coverage-final.png`)

The ZIP is unencrypted and contains test-company records. Save the ID separately if moving the backup.

| Saved with a note | What was verified |
| --- | --- |
| Exchange rates | 6,662 unique dates for USD, the only currency found in this company, between 23 August 2005 and 17 December 2026. Thirteen disjoint date windows. Unrelated rates from Intuit's global catalogue were excluded. |
| Company currencies | The list returned no rows and multicurrency was disabled. The API did not confirm an independent total. |
| Recent changes | 248 unique notices including two deletions. 32 of 33 requested categories were checked with zero conflicts. The region restriction on TaxPayment also applied to the change feed. |

### Five unavailable datasets

| Dataset | Evidence and next step |
| --- | --- |
| TaxPayment | Intuit 5030, unavailable in this region. The bank and tax liability postings for payment IDs 123 and 124 matched. Keep separate payment confirmations. |
| TaxSummary | Intuit 5020 denied access for all three periods. The receipt indexes 37 sales documents with tax details, including 16 with nonzero tax. Obtain the original tax report separately. |
| Project | HTTP 403. Confirm the [Projects scope](https://static.developer.intuit.com/output_html/qbo/docs/learn/scopes.html) and access for the company. The plan reported Project Tracking on. No project list was returned. |
| ChangeOrder | The initial change request returned Intuit 9347 for a plan restriction. The repeat change check was empty. No referenced IDs were found. This cannot establish the complete historical list. |
| LinkedRecords | Invoice 1034 references time activities 53 and 54. Individual reads returned Intuit 610 and an ID query returned no rows. Invoice 1013 references [statement charge](https://static.developer.intuit.com/output_html/qbo/docs/workflows/manage-linked-transactions.html) 29, which lacks an accessible detail record. Both invoices and their lines were preserved. |

Of 1,906 references, 1,762 matched stored records and 141 were [US line tax codes](https://static.developer.intuit.com/output_html/qbo/docs/workflows/calculate-sales-tax/automated-sales-tax-for-us-locales.html). The three unresolved references above are visible under **Record links** in Twenty and in `Browse/Links/index.html`. The backup receipt includes `relatedRecords` to locate the surviving tax and invoice details. They are excluded from additional posting.

### Supplemental export check

The Import data screen (`data/integration/exports-in-twenty.png`) shows the five gaps and a file picker for each one. In an isolated browser session, two synthetic CSV files for tax summary and projects were added to a copy of the sandbox ZIP. After reload the project download matched byte for byte. A duplicate upload added nothing. A second clean database restored the downloaded ZIP with all 328 files (325 originals, two additions and their index). The journal matched the original, including 126 entries and $80,890.15 per side. Customer and vendor balances matched. All five gaps remained visible. Neither workspace received synthetic files.

## Twenty automations

The three accounting workflows are active in the sample and sandbox QA workspaces. In a separate connected test workspace a won opportunity produced one invoice draft. A new invoice and a new bill each created one review task. Retrying did not duplicate them. The imported history produced zero tasks. These workflows leave posting, sending and payment collection to the user.

The initial CRM sync hit Twenty's API rate limit. After switching to its batch API, the remaining 106 records synced. The restart and repeat checks above include this recovery.

## Xero offline demo

1. Open [Import data](http://127.0.0.1:8325/accounting/import-data) and expand **Restore a backup ZIP**.
2. Choose the synthetic Xero ZIP (`output/xero-offline/xero-demo.zip`), paste the contents of capture-id.txt (`output/xero-offline/capture-id.txt`) and click **Verify and restore**.
3. Select **Verify for import**. To try a separate local book, select **Create workspace from import** and give it a new name.

The browser test restored that ZIP, created a four-entry USD book, collected the remaining $100 invoice balance and paid the remaining $55 bill. Both reopened as paid. Invalid balances, a different base currency, a journal sequence gap, an unbalanced entry and a mismatched payment link were rejected in offline tests.

This test used synthetic XeroTrust data. This ZIP alone has no independent trial balance. A separate offline test matched a supplemental trial balance and rejected a one-cent difference. Live authentication, production exports, attachments and complete credit or refund histories remain unverified. Compare balances against the source before relying on an imported book.

## Local regression checks

- `.venv/bin/python -B -m unittest` ran 281 tests with 280 passes and one skip.
- `OWNBOOK_ENGINE=tryton .venv/bin/python -B -m unittest qbo_conversion.test_conversion tests.test_source_forms tryton_engine.test_commit` passed all 12 tests including the skipped recovery test.
- `OWNBOOK_ENGINE=tryton .venv/bin/python -B -m unittest preservation.test_supplements tryton_engine.test_commit` passed all six tests including the skipped check.
- `OWNBOOK_ENGINE=tryton .venv/bin/python -B -m unittest preservation.test_sandbox_coverage tests.test_qbo_sandbox_formats tests.test_qbo_balances tryton_engine.test_commit` passed all 15 tests, including the skipped commit recovery check.
- `cd web && npm run build` passed TypeScript checks and bundling. Browser checks used the existing screens. The Xero run used an isolated local test server.

---

[OwnBook](https://ownbook1.vercel.app/) · [Check import balances](https://ownbook1.vercel.app/docs/migration/verification) · [Report a problem](https://ownbook1.vercel.app/#report)
