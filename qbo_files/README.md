# QuickBooks Online file imports

Open [Import data](http://127.0.0.1:8325/accounting/import-data) in OwnBook settings and choose **Import QuickBooks files**. Use synthetic US, USD, accrual data for local testing. Each upload creates a local backup. Duplicate content reuses the same capture. Preserve the ZIP and its separate capture ID on encrypted storage.

## Which exports to use

QuickBooks Online’s **Export data** ZIP contains the Journal, General Ledger and Trial Balance. Also export **Account List** from Standard reports. For an independent check of balances due, add **Open Invoices** and **Unpaid Bills** as of the same closing date. Keep the originals intact. The ZIP alone can preserve the source even when a working book needs more records.

The [Excel reader](excel.py) recovers Intuit amounts where the saved result is zero and the formula contains a literal or a simple sum or difference of earlier cells in the same column. It never executes spreadsheet code. [Journal checks](normalize.py) compare unlabelled subtotals against both sides of the preceding group. A discrepancy prevents posting.

The [full-year sandbox test](../MIGRATION-STATUS.md) used the ZIP and three Excel reports, all unchanged. Keep the closing dates consistent. Include Account List detail types, original amounts on Unpaid Bills, and grand totals on both open reports. For this route include both General Ledger and Trial Balance. Start at the first transaction. If QuickBooks rolls income into retained earnings between years, check the full history before switching.

## Make a working book from files

1. Select or drop the exported files. Open **How to export from QuickBooks** for report guidance. You can return to a saved upload through **Recent imports**.
2. Include an **Account List** with account names and types, and **Journal** with date, transaction type, reference, party, account, debit and credit. Include the transaction ID and due date when available. Use the same account names across reports.
3. Include an accrual **General Ledger** covering all activity from zero opening balances or a closing **Trial Balance** that agrees with the full journal. Fiscal year rollovers can make a trial balance differ. Use the API when the history or opening balances need reconstruction.
4. Add customer, vendor and product/service lists if available. Choose **Continue**, confirm the company type, numeric ID, business name and full reporting period, then **Save and review files**. Exported files cannot independently authenticate the company ID. Review unrecognized files under **Archive only**. These are recoverable original uploads. Their contents do not become postings.
5. Check the open balances and the report settlement notice. If you need explicit payment matches, match payments in the review screen or choose **Match by CSV instead** and upload a CSV with columns `Payment No,Applied To,Amount Applied` and one row per allocation. The screen records explicit selections as a separate CSV keyed by transaction IDs. Ambiguous contacts, conflicting totals and overpayments block verification. When credits are involved, use the complete open reports without a competing allocation CSV. An invoice can be partially paid. An unapplied payment needs review.
6. Choose **Verify for import**. Check totals and outstanding invoices and bills against the source. Create a workspace only when those checks agree. Existing workspaces are identified by company ID and environment. An explicit separate copy is required to create a second workspace for the same company.

A batch takes up to 250 files, with 128 MiB of uploads across one file import. ZIP, XLS, XLSX and CSV tables are supported within the reader limits. Split customer, vendor, product and account lists across files with distinct records. Keep the complete Journal, General Ledger and Trial Balance in one report each. Payment allocations can span files. On a saved manual import or an API backup with uploaded reports, open **Add missing files** or **Add files to backup**. Choose **Add to the backup** for a missing report. To correct an upload, select **Replace** and the original filename, then supply its replacement. A workbook or ZIP replacement must include at least the same report categories and sheet counts. Check the new totals, upload list and any supporting files before switching. The prior version remains available. If the same bytes are offered under conflicting names, the importer asks you to select one copy. A rejected upload is not a backup. Keep the source files. Excel files need saved values. Unknown layouts, credits and unsupported transaction types may require API capture or manual review.

## Combine with an API backup

Open a saved API backup from **Recent imports** or **View all** and choose **Add files to backup**. Existing API journals supply all postings. Matching Journal, Account List, Trial Balance and General Ledger reports add independent checks. Exact, unique customer or vendor names can supply missing email and billing address fields. Other uploads are preserved. This does not reconstruct inaccessible API objects.

### If you already uploaded files

Open the connected backup, choose **Add files to backup** and select the earlier upload under **File source**. The picker appears when there are new files for the same QuickBooks ID, company name, environment and date range. Confirm the company and period, then save and verify. Both original backups stay available. The list includes partial manual imports so a missing report in an earlier upload need not stop the connected path. A mismatch in an uploaded control report still blocks verification. A manual company ID is a user declaration.

[Saved uploads](../saved_uploads.py) checks the source and destination again on the server and reads only the original files. It sends them through the same validation as a new upload. Reusing the same set produces the same combined capture as resending the identical bytes.

## Where changes belong

- [postings.py](postings.py) checks tax payments, inventory starting value, cost pairs, sales discounts and zero-value rows. It uses the existing inventory sale verifier. The report establishes dollar values only.
- [settlements.py](settlements.py) reconciles each contact with the signed receivables or payables control account. The report date is a cutoff, never a guessed payment date. Several payments and several charges can balance without proving pairwise allocations. These remain grouped by contact.
- [test_closing.py](test_closing.py) covers altered amounts, swapped balances between customers, missing evidence, tax account checks and prevention of fabricated links.

- [reader.py](reader.py) owns QuickBooks report recognition and header aliases. The [shared reader](../preservation/reader.py) handles CSV, archive bounds, workbook values, sheet checks and XML validation.
- [normalize.py](normalize.py) maps rows to QuickBooks entities, reconciles movements and validates allocations.
- [identities.py](identities.py) compares transaction IDs, types, references and names when available on individual postings. It matches each posting once within a group with identical date, account, debit and credit. A parent-qualified name must come from the linked QuickBooks party. Blank report fields supply no proof of identity.
- [checks.py](checks.py) applies Pandera schema checks and Polars integer-cent totals to manual and API journals.
- [__init__.py](__init__.py) preserves originals with hashes, restores earlier sets, re-parses before conversion, checks combined imports and serves individual downloads.
- [test_files.py](test_files.py) covers the local HTTP API, file and combined imports, replay, matching, duplicates and payment retries.

From the project root run `.venv/bin/python -B benchmarks/isolated_tryton.py -m unittest qbo_files.test_files tryton_engine.test_commit`. To exercise the installed Twenty UI against disposable books run `OWNBOOK_ENGINE=tryton .venv/bin/python -B benchmarks/check_quickbooks_files.py`.

## Cross-check individual balances

Use [Intuit’s export steps](https://quickbooks.intuit.com/learn-support/en-us/help-article/list-management/export-reports-lists-data-quickbooks-online/L1xleDrLp_US_en_US) and keep the ZIP. Add **Open Invoices** and **Unpaid Bills** if available, using the same closing date and all customers and vendors. Keep the document number, party, date, due date and Open Balance columns. The file or heading must identify the report. Check each report in the saved receipt.

[open_items.py](open_items.py) checks each open document, including missing and duplicate rows. An unnumbered bill must match by vendor and date. The original bill amount can distinguish same-day bills in a full closing report. Amount alone never resolves a tie. The report can supply missing due dates in file mode. Connected records stay unchanged. These checks never post additional transactions. They do not replace full payment allocations, the Journal or a closing control report. Older archives keep their original parser behavior.

## Check journal postings

Every supplied General Ledger is checked against the journal by date, account, side, exact amount in cents and number of occurrences. A missing debit and credit can leave the closing balance unchanged. A General Ledger can reveal that problem even when the Trial Balance agrees. For a close-only Trial Balance, the comparison is by account. These checks do not establish the identity behind two transactions with identical dates, accounts and amounts.

Connected imports use the saved Intuit report responses as evidence for zero-value lines. An uploaded zero row needs an equivalent original row for the report, date and transaction type. An available transaction ID must also agree. Each matching source row can be used only once. Blank amounts do not authorise a posting. Ambiguous manual entries must be reviewed. The [regression cases](test_controls.py) also cover names beginning with Total, repeated rows and opening balances.

For stronger date checks, include the General Ledger. The Trial Balance checks account totals but cannot prove posting dates. Add Profit and Loss or Balance Sheet exports with the account name first and month columns for [period comparisons](../preservation/periods.py). Check the coverage report for rows outside the comparison.

### Manual history

For [bank history and fiscal-year controls](../preservation/README.md#working-book-verification-for-manual-files), use the same reporting period in each closing report. Preserve transaction IDs. A purchase can link to the named supplier and keep the memo even when only a later posting carries it. A supplier advance posted to an asset or a customer advance posted to a liability keeps its original bank and balance-sheet accounts. Include an explicit prepayment type.

An invoice or bill with repeated source ID, date, contact and reference can contain a complete edit sequence. OwnBook requires matching opposite postings before the replacement. Only the final version contributes an open document. Reversed versions stay in the journal. Conflicting or incomplete evidence requires review.

---

[OwnBook](https://ownbook1.vercel.app/) · [QuickBooks imports](https://ownbook1.vercel.app/docs/migration/quickbooks) · [Report a problem](https://ownbook1.vercel.app/#report)
