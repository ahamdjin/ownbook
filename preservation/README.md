# Source preservation

This package captures migration evidence and prepares offline review. Start with [coverage.py](coverage.py), [pagination.py](pagination.py) and [by_id.py](by_id.py) for coverage, paging and recovery. Fields, links, balances, reports, projects and supplements preserve evidence the working ledger may not represent. [offline.py](offline.py) and [offline.css](offline.css) render the offline output.

The [review UI](../web/preservation/README.md) presents this evidence. Preserve raw identifiers and distinguish failed requests from empty results. Keep local sandbox credentials outside fixtures. Run `.venv/bin/python -B -m unittest discover -s preservation -t .` from the root.

[Manual uploads](manual.py) shares the originals-only receipt, safe download names, explicit date order and custom column handling between the two file importers. [Cross-provider tests](test_manual.py) exercise ZIP round trips, financial conversion guards, text fields, payment references and localized dates using isolated synthetic data.

### Manual intake

[Upload validation](intake.py) checks confirmation, backup selection and company identity before new originals enter a capture. A matching name does not override a conflicting ID. Appending reports keeps the saved date format and fiscal period. Only Xero UUIDs are case insensitive. [Calendar dates](../migration.py) use the same YYYY-MM-DD representation for both providers and for working-book report filters. Adding files cannot set a previously unspecified Xero date boundary.

[Original file handling](manual.py) validates names, bytes, replacement digests and combined limits for both providers. [The shared spreadsheet reader](reader.py) owns CSV and workbook decoding, original text, dates and amounts. QuickBooks-specific [formula recovery](../qbo_files/excel.py) and [report classification](../qbo_files/reader.py) stay with that provider. [Xero report classification](../xero_files/reports.py) consumes the same decoded values.

[Shared intake](intake.py) handles both providers from decoded tables through review. Provider readers classify reports and decide which batches may coexist. Intake applies corrections, checks original and mapped evidence, detects bank reports and overlaps, normalizes dates and registers the results. The original rows remain available in the archive.

New manual reviews record `csvChecks` in the capture. A CSV marked as UTF-8 must decode as UTF-8. Unmarked Windows-1252 files remain supported. A quoting error cannot silently turn a report into a single column when no separator produced valid multi-column rows. Blank records count toward the shared cell limit and keep their row positions. Earlier captures replay with their original delimiter and encoding rules.

[Reference fields](reference_fields.py) defines column aliases and match options. Version 6 verifies labeled company, currency, exchange rate and accounting basis above a report table. Blank CSVs and worksheets named for recognized reports need review. Unrelated attachments remain available. Version 5 records the exact heading row selected in a correction. If a later export has a different row there, or an older rule lacks heading evidence, OwnBook infers the headings again. This applies to both financial headings and supplemental record matches. Version 4 rechecks saved matches against the effective source fields and destination after corrections or file replacement. A changed match goes back to review even when the replacement reuses an ID. Removing a correction restores the original value. Earlier captures keep their original matching rules. Version 3 distinguishes a bill payment from a customer receipt even when their reference numbers match. It also checks the selected heading row and match columns before reusing a saved destination. Confirm existing links when changing these settings. See the [contribution guide](../CONTRIBUTING.md).

### Source report fields

[report_fields.py](report_fields.py) records column definitions in the manual v4 capture and reads values from verified originals on demand. The upload digest, sheet ordinal and decoded row number identify the source row within a company. Repeated headers use occurrence numbers. Inferred tables can supply extra private fields through matching document IDs. Keep accounting controls independent of supplementary values.

Run `.venv/bin/python -B -m unittest preservation.test_report_fields` from the project root to check scoped identity, multi-sheet recovery, links, working records and backup restores.

### Connections across reports

[Connections](connections.py) and [record matching](record_matching.py) share one directory for journals, bank statements and supporting rows. Starting with connection version 2, the importer checks the party, role, external identifiers and actual payment allocations together. Numeric journal numbers may be padded. Provider IDs retain leading zeros. Older captures keep their original replay rules.

[Review](mapping.py) resolves a corrected identifier again. Reusable matches require the same company, source values, destination, party and related documents. Overlapping exports pair occurrences so repeated lines in one file survive. Ambiguous rows stay in review.

[Reconciliation](reconciliation.py) transfers linked originals into the working book. Document formats outside the invoice preview list are download-only. [Directory](directory.py) verifies restored links, row identities, private fields and payment IDs against the archive. The book integrity check verifies file digests and sizes. Run both providers with `python -m unittest preservation.test_connections`.

### Manual financial controls

[Financial columns](financial_columns.py) holds the document amount and date aliases, posting flags and total checks for both providers. New captures use evidence version 2. The provider readers select fallback headings and exclude financial controls from inferred fields. [Evidence](evidence.py) checks the original cells before posting. A directory's Company Name belongs to the contact. Tenant names and IDs still identify the source. Explicitly prefixed custom fields remain private by default.

[Bank history](bank_history.py) treats bank statement credits as deposits and debits as withdrawals. Journal and trial net amounts use debit less credit. Contradictory amounts or unsupported nonzero refund summaries require review. Paid Date means a final settlement date on a document summary. Use payment rows for individual receipts.

Run the [paired checks](../migration_quality/README.md) before changing the contract. The tests exercise actual save, restore, reopen and balance checks on synthetic companies.

### Import review and corrections

New manual imports with a mapping section support review before creating a workspace. Existing immutable captures replay under their original parser. To use these controls with an older capture, start a new manual import with its original files.

- [mapping.py](mapping.py) prepares headings, validates decisions and rebuilds from verified files. Only private fields can be edited in recognized rows. A correction creates a separate capture. Optional local rules use company and provider scope, file layout and, for record choices, identical row values. The rule snapshot travels with the capture. Restoring a ZIP does not install global rules.
- [record_matching.py](record_matching.py) resolves document IDs, document numbers, party names, codes and other explicit references. A match requires a unique consistent target. Source details cannot create postings. Duplicate sheets are skipped only on an exact decoded match within a category. Conflicts in accounting reports still require review. Overlapping supplementary rows stay in the source inventory.
- [reconciliation.py](reconciliation.py) exports the original decoded rows with their outcomes. The review carries original hashes, report and column definitions, targets and separate corrections. Parsed means read by the named report parser. It does not certify a posting for each cell. PDF, PNG and JPEG documents associated with transactions are copied into existing working-book file storage when their bytes match the file type.
- [test_mapping.py](test_mapping.py) covers cross-company isolation, corrected source fields, duplicate handling, supplementary matches, product data, attachment recovery, uncertain headings and verification after restore.

### Manual import safeguards

[Import policy](import_limits.json) supplies the file count and decoded size to both file pickers, the API, supplement imports and original-file validation. The [request envelope](limits.py) accounts for base64 overhead. Spreadsheet cell and ZIP expansion limits remain independent.

[Statement checks](periods.py) compare dated journal activity against named accounts in supplied Profit and Loss or Balance Sheet reports. Use account names in the first column and monthly headings such as Dec 2026, or a dated report header and an Amount column. Checked values and periods appear in the review and its JSON download. Unmatched labels and unreadable periods are disclosed. Exact posting dates require independent posting detail. A closing balance alone cannot confirm timing. The initial period checks used importChecks version 1. Old immutable captures retain their original parser when reopened.

Run `.venv/bin/python -B -m unittest preservation.test_migration_checks` for the manual migration regressions including a changed expense month, Xero splits, available and applied credit, large original files and backup restoration.

### Working-book verification for manual files

New captures use `importChecks = 2`. Original uploads stay intact. Replaying existing archives uses their saved parser version. To apply the new checks to an earlier migration, start a new import from the saved originals and review the result before switching books.

- [Report and document checks](integrity.py) compare company names in recognizable report headings in either order, dated cutoffs, document status and payment evidence. Reports without identifying headings still need the user's company confirmation. January is the default fiscal start. Change it to match the company. Closing reports can use cumulative journal balances or a fiscal close into one identified retained earnings account. Only a complete matching trial balance passes. The original journal stays unchanged.
- [Bank history](bank_history.py) links a cleared flag to the bank account on a posting. An independent reconciliation report can establish statement history. Use the exact account name, transaction date and a unique reference or source ID. Use Journal ID for Xero and Transaction ID for QuickBooks. Optional Amount is signed and must match. Include the opening history from zero. Repeat the same statement date and closing balance for all cleared transactions on that statement. If Statement Date is absent, Date serves as the statement date too. Do not use that shortcut for monthly statements with multiple transaction dates.

```csv
Account,Date,Reference,Amount,Cleared,Statement Date,Statement Ending Balance
Checking,2026-01-02,DEP-01,100,Yes,2026-01-31,80
Checking,2026-01-12,EXP-01,-20,Yes,2026-01-31,80
```

A flag alone appears as Cleared. Matched statements appear as Reconciled. Ambiguous or conflicting matches need review. The working book is reopened to check links to source directory IDs, descriptions, revisions, prepayments, flags and statement balances.

Run `.venv/bin/python -B -m unittest preservation.test_manual_integrity` and `.venv/bin/python -B benchmarks/isolated_tryton.py -m unittest preservation.test_manual_integrity tryton_engine.test_commit` with the local test cluster installed. The tests use generated reports and disposable books.

## Manual audit version 1

New file captures record `manualAudit` separately from the existing parser version. Controls retain a fiscal projection only when source balances require a year-end close. The presentation moves previous-year profit into retained earnings using the account ID and fiscal start month. The journal, cash and period movements remain unchanged. Reopening checks both the raw journal and the projected trial.

[Directory and field checks](directory.py) validate source identities and working records. An unclassified Xero contact retains the neutral Contact role. Conflicting identities and unclear tax flags require review. Item tax labels are preserved with the taxable flag. A label does not configure a jurisdiction's tax rates. [Automated regression and recovery checks](../migration_quality/README.md) include both file providers.

## Manual audit version 2

New manual captures set `manualAudit = 2`. The importers cross-check the IDs, contacts, dates and document numbers supplied on payment and open-item rows. [Line evidence](line_evidence.py) checks quantity, unit price and discount before rounding to cents. Tax posted separately from coded lines needs an identifiable tax account. Unclear or contradictory evidence requires review. The importer never changes journal entries to force a match.

[Bank history](bank_history.py) orders statement snapshots by account and date. An open item may appear on several statements before it clears once. [Directory checks](directory.py) distinguish product names using SKUs or stable IDs and verify restored records. Catalog prices allow four decimals. A blank price uses the existing zero default for variable-rate products. Original files preserve blank cells. Xero line codes must match the supplied catalog when present. Reopening verifies original document IDs even on summary-only exports.

See [automated regression coverage](../migration_quality/README.md) for isolation, replay and scheduled checks.

## Catalog identity in version 10

[Shared product checks](connections.py) treat SKU, Item Code and Product Code as aliases. Product ID and Item ID are a separate identifier. Duplicated catalog IDs and conflicting aliases require review even when products share a name. Document references are checked against the available catalog after file deduplication. Xero invoice and bill lines can link by an exported product ID or code. QuickBooks products without SKUs use the supplied item ID when available, so two identical names can stay separate. QuickBooks open reports supply summary evidence. Earlier captures retain their original matching rules.

## Bank history in version 9

[Bank history](bank_history.py) checks clearing and reconciliation separately across journal lines, general ledger lines and the latest matching bank report. A cleared payment can still be outside the reconciled balance. A blank flag supplies no evidence. An explicit conflict requires review. Previous dated snapshots may still show the transaction as open. Older captures retain their original flag interpretation.

## Statement layout in version 8

[Statement comparisons](periods.py) require an account or total label for rows with dated values and a heading for populated value columns. Empty spacer columns and a blank heading over the account names are allowed. Ambiguous period labels such as `Feb 26` need an explicit date or month with a four-digit year. Version 7 and earlier captures keep their original comparison rules.

## Imported transaction tabs

From connection version 11, Xero manual reports retain Spend Money and Receive Money as source evidence. [Book snapshots](../operations.py) use the source and posting direction to classify qualifying expenses and sales receipts for both providers. The journal number, original entity and imported write restrictions remain intact. A generic deposit, transfer or cash movement alone does not establish a sale. Older Xero archives without these markers continue to show those journals in Transactions.

[Destination checks](test_import_destinations.py) compare both reopened books and the native list data against independent expectations for each source row and linked field. See [browser checks](../benchmarks/README.md#reopen-a-book-created-by-the-importer).

## Manual report rules in version 7

[The reader](reader.py) expands up to four ZIP levels under the same upload budget. The innermost report name and sheet guide classification. Outer folders can contain a mixture of reports. [Review](report_fields.py) assigns separate identities to nested rows and keeps the original identities of later files so saved corrections stay with the right records. [Restore](reconciliation.py) follows exact archive member names to retrieve invoice attachments.

[Evidence checks](evidence.py) reject cash-basis timestamps and conflicting duplicate values before selecting a single value per column. [Statement comparisons](periods.py) use the reporting window established by the import and dated journal or trial balance headings. A last posting alone does not prove the month has ended.

## Manual evidence version 1

Evidence version 1 introduced [shared evidence checks](evidence.py) for QuickBooks and Xero before building records. The reader respects quoted delimiters and plain Excel zero masks. Missing headings on expected reports need correction or mapping. Extra reports remain available in the original capture. Company, currency, record status, amounts, payment targets, tax and reporting periods must agree with the supplied evidence. Cleared and reconciled are distinct bank states.

Earlier captures carry `evidenceVersion = 1`. New manual captures use `evidenceVersion = 2` and `connectionVersion = 15`. Version 15 recognizes ISO print timestamps and time zone offsets around a basis label. Saved versions retain their previous timestamp rules. Version 14 recognizes complete print dates and times on either side of a cash basis label, including run date labels and split CSV cells. Version 13 also recognizes a page counter between a cash basis label and a print date, across one or more cells. Older receipts keep their original rules. Version 12 checks printed accounting basis labels even when a page counter appears beside the timestamp. Versions through 11 replay their original footer rules. When a book reopens, [directory checks](directory.py) compare the working records, payment links and balances against source evidence. Existing captures are never rewritten by these checks. To apply the new checks to an older import, start a separate capture with the original files.

[Test coverage](test_evidence.py) includes isolated defects and combined failures across reports for both providers.

---

[OwnBook](https://ownbook1.vercel.app/) · [Imported records](https://ownbook1.vercel.app/docs/migration/records) · [Report a problem](https://ownbook1.vercel.app/#report)
