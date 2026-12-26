# Manual imports for QuickBooks and Xero

[index.tsx](index.tsx) owns file selection and company confirmation. [FileReview.tsx](FileReview.tsx) renders the saved receipt. [OriginalFiles.tsx](OriginalFiles.tsx) lists original uploads by category for both manual and connected imports. New provider-specific guidance belongs with [QuickBooks](../quickbooks/README.md) or [Xero](../xero/README.md).

[index.tsx](index.tsx) uses the existing page actions, picker and text field. Select or drop one or more exports, then confirm the company and reporting period. Edit files keeps the entered details. Adding files to a saved backup uses its identity and dates and saves a separate capture. FileReview provides the original downloads. The parent [Import data](../index.tsx) controls selection, verification, backup download and workspace creation.

The shared `FileSteps` indicator marks Files, Company (Organisation for Xero) and Review. `ExportFiles` keeps selections and identity fields mounted across the first two steps and focuses the heading on changes. The parent renders the final step from the saved import. Keep the report guide and file input labels distinct so the upload control is easy to locate.

[PaymentMatches.tsx](PaymentMatches.tsx) shows up to 20 unmatched payments at a time. Allocate amounts across open documents for the same party. Submit a separate CSV through the same upload action. The server checks all amounts, party links and balances again. [Backend and test guide](../../../../qbo_files/README.md).

Corrections select a saved upload by its digest. Changing the selection clears confirmation. A manual import rebuilds the journal from the retained and corrected files. A combined import keeps API records and rechecks the reports against them. Both preserve the old capture. The payment match screen also offers a CSV header template for batch allocations.

The file picker is shared with [Xero](../xero/README.md). Provider-specific instructions and identity fields depend on the selected provider. QuickBooks reviews show optional Open Invoices and Unpaid Bills checks. Missing checks must stay distinct from a matching report with zero open transactions.

Once a verified source is selected, FileReview names the actual control reports. A manual import can match the Journal against the Trial Balance, General Ledger or both. A connected backup lists the supplied reports it checked. Customer and vendor uploads may enrich contacts and are excluded from the matched financial reports.

**File source** uses the shared Twenty Picker inside the existing upload step. It appears for connected backups with matching saved uploads. Selecting one shows the original names and clears confirmation. A set cannot be mixed with a replacement or with fresh uploads. The request carries the selected capture digest. The server [checks the scope and reads the originals](../../../../saved_uploads.py).

The four-file path uses the existing upload, company and review steps. Missing reports can be added to the saved ZIP. The review distinguishes settled amounts confirmed by closing reports from explicit payment allocations and explains zero-value rows. [Settlement rules](../../../../qbo_files/settlements.py) remain server-side.

## Manual review for both providers

[Coverage.tsx](Coverage.tsx) groups the original uploads and creates a local JSON report from the selected capture. This includes hashes, recognized reports, missing controls, custom field counts and verified totals when available. Download the separate backup ZIP and ID for restoration. The report alone cannot restore a company.

**Save originals only** stores a separate capture, bypasses spreadsheet parsing and never offers workspace creation. This works for non-USD originals, unreadable reports and other file types. Unknown extensions download with .bin appended. The original name is in the coverage report. Limits remain 250 nonempty files and 128 MiB per capture.

Use a single date convention per working book. Numeric dates default to month first. Choose day first for exports such as 31/12/2026. ISO dates are unchanged. The choice persists when adding reports. For new imports, use Custom Field: Project as an example header for a text field on QuickBooks journal entries, accounts, customers or vendors and Xero invoice or bill summaries. Xero journal payments may use Applied To with the exact document number and contact. Conflicting targets require correction.

### Manual coverage review

[assessCoverage.ts](assessCoverage.ts) evaluates the saved report inventory for both providers. Report presence means detected rows only. QuickBooks accepts either balance control. Keep empty reports visible even if another control satisfies the requirement. Optional exports depend on what the business uses. Originals-only backups skip parsing.

[Coverage.tsx](Coverage.tsx) displays the same checklist and actions saved in the coverage JSON. Accounting status comes from the verified capture. Category warnings and archive-only files remain visible after verification. The checklist cannot prove the export included every source record.

From the project root, build with `(cd web && npm run build)` and run `PYTHONPATH=. .venv/bin/python -B benchmarks/check_manual_coverage.py` with Chrome installed. This exercises both providers with incomplete and balanced synthetic files, downloads each report and checks it against the review screen.

### Extra columns in manual imports

New manual captures for both providers use manualFields version 4. Earlier captures retain their original parser. Import the original files again to build a new field index.

Open **Browse report fields** in the review. Every readable nonempty table in a parsed upload gets source fields, including duplicate and untitled columns. Header guesses on unfamiliar reports are for navigation. Search a column or the entire sheet. JSON downloads include all decoded rows, including headings and preambles, regardless of filters. Retain the original file for spreadsheet formatting and formulas. Keep identifiers as text to preserve leading zeros.

The [manual parser](../../../../preservation/manual.py) creates private working fields on supported records. Xero tracking pairs use the category as the label and the option as its value. A slot number is not a category ID. Keep all [itemized rows](../../../../xero_files/README.md) for each document together. Repeated detail lines keep their own values.

Unfamiliar reports can supplement existing documents by source ID. All populated references on a row must resolve to the same record. Check unmatched counts and source IDs before importing again. Reports without a reliable link stay searchable. They never generate postings. Originals-only saves and unreadable files have no field index.

The [book field importer](../../../../custom_fields.py) scopes field keys to the source company. Changing a company code, renaming an unnumbered column or renaming an unfamiliar report can change its key. API records retain supplied QuickBooks definition IDs. Imported fields stay off PDFs by default.

### Correct and reconcile

[Corrections.tsx](Corrections.tsx) uses the existing book controls for both providers. In Browse report fields, choose a heading row and map unfamiliar columns to record identifiers or standard accounting headings. Filter unmatched rows, correct private values and choose a destination. Opt into reuse only for a matching company and source layout. Reconcile import lists attachment decisions and downloads the complete decoded row inventory. Check the new version and verify its totals before creating a workspace. The downloaded JSON is for review. Retain the original backup ZIP and capture ID for recovery.

The shared file picker comes before export instructions for both providers. The review summary counts unmatched report rows separately from unlinked attachments. Its shortcuts open the existing report browser and reconciliation tools. Run `benchmarks/check_manual_coverage.py` after rebuilding the web bundle to check both providers with complete and incomplete exports.

[Check summaries](../format.ts) distinguish matched account totals from dated postings in the review and download. [Coverage](Coverage.tsx) reports statement comparisons, Xero full batches and applied credits. The file picker and supplement form use [shared upload limits](../../../preservation/limits.ts).

The shared company step uses the existing Picker for the first month of the financial year. January is the default. A Xero Trial Balance date can also be supplied to check the closing period. See the [shared verification rules](../../../../preservation/README.md#working-book-verification-for-manual-files) for the bank reconciliation template and the evidence required before marking a statement reconciled.

---

[OwnBook](https://ownbook1.vercel.app/) · [Import help](https://ownbook1.vercel.app/docs/migration/troubleshooting) · [Report a problem](https://ownbook1.vercel.app/#report)
