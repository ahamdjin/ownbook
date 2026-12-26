# QuickBooks Online migration

Open [Import data in Twenty](http://127.0.0.1:8325/accounting/import-data) from any accounting workspace. [Manual exports and combined imports](qbo_files/README.md) share the same verification step. One configured company (sandbox by default) supplies new downloads for the whole local installation. Verify its masked company ID before saving a backup. Changing the active book does not change the company being downloaded. Production authorization remains separate.

After verification, choose **Create workspace from import** for a new business. When the company already has a book, **Open workspace** takes you to its current books without applying the selected backup. **Create separate copy** starts from the selected backup in an independent workspace. Keep the original archive. See [workspace matching](twenty/README.md#one-workspace-per-business).

## Save a copy without creating a book

1. Open [Backups](http://127.0.0.1:8317/backups). Select a saved capture or, with a configured test connection, choose **New QuickBooks sandbox backup**. Review the coverage warnings. Keep the original company available while any gaps remain.
2. Choose **Download backup ZIP** and save the capture ID separately. The ZIP is unencrypted. Use encrypted storage.
3. Extract a copy and open `Start here.html` to browse records offline. The generated pages in `Browse/` link to source records. In `Browse/Custom fields/`, `definitions.json` lists discovered fields and `values.jsonl` links each indexed occurrence to its source file, record number and JSON pointer. QuickBooks can omit fields. This index covers only the data received.
4. To check the copy on another installation, choose **Restore a backup ZIP**, provide the original ZIP and saved ID, then **Verify and restore**. Restoration checks the original files in `capture/` against the manifest and ID. It ignores the reading pages. You can keep the archive without creating an accounting book.

## Employees, time and terms

Open **Import data → Recent imports → select a backup → Records, reports and detailed checks → Employees and time** for counts, missing links and review warnings. After a new import, open **Sales & expenses → Employees & time** for a searchable snapshot when records exist. The archive retains original records. The working list omits tax IDs, birth dates, home addresses and rates. Employee and contractor references stay separate even if their IDs match. Released employees retain historical hours. Explicit durations take precedence over start and end times. Breaks apply only to clock intervals. Missing links never generate estimated hours. Older books are unchanged.

Standard QuickBooks payment terms on eligible estimates and purchase orders set the due date relative to the new draft date. Zero days means due on receipt. A missing reference on the original form keeps the previous 30-day default. An unresolved reference, early-payment discount or date-driven term blocks automatic drafting. Check [adapter coverage](qbo_conversion/README.md) before using a new source type.

## Preserve a company before conversion

[Import data](http://127.0.0.1:8325/accounting/import-data) lets you review local archives and download a ZIP. Keep the 64-character capture ID shown under **Save your capture ID** separately from the ZIP. The ZIP contains private, unencrypted data and may include temporary file URLs. Store it securely. **Restore a backup ZIP** checks the inventory and every payload against the saved ID before adding it to the local archive. Restoring alone never posts entries or replaces a book.

**QuickBooks Online → Save backup** is available in the sandbox when the local accounting server has QBO_REALM_ID, QBO_CLIENT_ID, QBO_CLIENT_SECRET and QBO_REFRESH_TOKEN. Use only a synthetic Intuit sandbox company. These credentials belong in the local server environment. The application does not ask for them in the browser. A configured environment alone does not confirm a successful connection.

The new backup requests available history independently of report dates. Choose the report period and include all activity through the latest linked payment. If supported transactions predate the start, the full backup extends the Journal and General Ledger back to the earliest one and requests another trial balance for the day before it. Transactions after the end date stay in the archive. The interface and CLI use a separate sandbox token store per realm. Keep using one token store for each sandbox connection. Avoid changes to the company during capture.

- The catalog covers the connector's 36 entities plus six additional categories. The backup also requests Projects separately when it can confirm the company connection. The [company plan and available features](https://developer.intuit.com/app/developer/qbo/docs/api/accounting/all-entities/entitlements) are archived separately from user preferences. If access is denied, the receipt identifies the gap. Inactive currencies are requested alongside active ones. Inventory adjustments use a filtered report plus individual reads. Only identified change orders can be requested.
- The report inventory covers 28 connector report types plus TransactionListWithSplits, an opening trial balance and a filtered inventory adjustment report. Large transaction reports are divided into periods of at most 180 days. A saved response does not certify that Intuit returned every row.
- The ZIP includes raw JSON response bodies, the original XML feature response when available, per-category JSONL files, original file bytes when available, file metadata and links in documents.jsonl, a receipt and a hash inventory. File names inside the blob store are SHA-256 hashes. QuickBooks renders PDFs when requested. An exported PDF may differ from an earlier emailed copy.
- File downloads, optional reports and individual categories can fail independently. Inspect **Backup coverage** before switching. Unsupported records stay in the archive. The receipt describes eligible uses, not an assertion that a particular record was posted. Payroll, older deletions, audit logs, bank matching and settings that Intuit does not expose remain outside this workflow.
- **Verify for import** checks dated USD accrual documents and allocations against the Journal and General Ledger. The full backup requires a zero trial balance before captured history, then checks the chosen opening and closing balances per account. Historical invoices and bills post once on their original dates. Earlier earnings can reconcile to an explicitly identified retained earnings account when the source provides its fiscal start month and the amounts agree exactly. This comparison creates no journal entry. Unexplained opening balances, unsupported credit applications, missing identifiers or foreign currencies require review. A blocked conversion leaves the archive recoverable.
- **Create workspace from import** builds a separate book. Imported invoices and bills retain source lines when they agree with the total, with a posting summary otherwise. Open document details to access linked PDF or image files. Inactive contacts are labeled. Supported services and non-inventory products need a mapped income account and positive unit price. The book's sourceDirectory lists mapping IDs and exceptions. Scheduled actions are never activated by this import.

### Finding imported line fields

Search **Invoices**, **Bills** or **Sales & expenses** by a source line field name or value. Open the transaction and look under **QuickBooks line fields**. The number is the line's position in the original QuickBooks document. For example, line 3.2 is the second line in the third line's group. These read-only fields stay separate from editable document fields and are excluded from local print previews. QuickBooks PDFs are kept as received. The full source path and original value remain under **Custom fields** in the backup.

### Record links and recovery

Open **Record links** to find an invoice by number, see the payment linked to it or open an attachment record. Filter for **Unresolved links** to find references without a unique match. The count is per reference, including repeated appearances in reports. The recovered count is per record. A receipt with zero unresolved links says only that the recognized references matched.

During a fresh capture, the importer follows [typed QuickBooks links](https://static.developer.intuit.com/output_html/qbo/docs/workflows/manage-linked-transactions.html) and transaction IDs in recognizable report columns. When an ID is absent from a main list, it attempts an individual read for supported types with numeric IDs. It follows further references from recovered records once per type and ID. Unknown types, unavailable IDs, mismatched responses and duplicate targets stay unresolved. Restoring or browsing a ZIP makes no QuickBooks requests.

QuickBooks can return extra collections inside a requested list. The receipt keeps their original names and marks their coverage as partial. Open **Custom fields** to search their values, including leading zeros. A field on an extra list stays separate from a standard field with the same ID. If capture stops partway through a list, local recovery rebuilds the additional collections from saved pages.

The importer also checks typed references inside extra lists and conflicting versions. These records can point to a change order, inventory adjustment or other document, but cannot replace a primary record. **Accounts and categories** shows a referenced project name and ID when available. **Reference only** means the project itself was not retrieved.

### Projects

A fresh backup checks the connected company, then requests the [Projects list](https://developer.intuit.com/app/developer/gql/docs/api/qbexternal/queries/projectManagementProjects). It follows each page and checks [individual project IDs](https://developer.intuit.com/app/developer/gql/docs/api/qbexternal/queries/projectManagementProject) discovered before the list finished. Intuit controls [Projects access](https://static.developer.intuit.com/output_html/qbo/docs/learn/scopes.html) separately. If QuickBooks denies access, review **Projects** in **Backup coverage**. The other lists and documents can still be saved. If a field selection fails validation, the importer tries the basic fields and marks coverage as partial.

Open **Accounts and categories** and search for the project's name or ID. The ZIP contains the project index in `capture/project.jsonl` and original replies in `capture/raw/`. Each indexed project links to its source reply. Customer and parent project references are searchable under **Record links**. Projects stay in the archive and create no accounting entries. A saved list covers the pages QuickBooks returned. Hidden projects, details outside the requested fields and changes since the backup remain unverified.

If a backup stops while reading projects, recover it locally to inspect the pages already saved. Run a fresh backup before creating a working book.

### Linked records in the ZIP

Recovered records remain separate in `capture/linked_records.jsonl` and point to their raw responses. Eligible PDFs and custom fields are included in the ordinary document and field indexes. A recovered financial record missing from the main lists pauses conversion. Keep the ZIP, check access and run a fresh backup before switching. A recovered estimate alone does not add a journal entry.

In the offline copy, select a field or record link to open the corresponding entry. If your browser leaves it collapsed, expand the highlighted record. `Browse/Links/records.jsonl` lists the source, field path, target and resolution for each reference. The offline reader is generated from the originals on export. Previous ZIPs can be restored and exported again to add navigation for the records they already contain.

### Recent changes and deletion notices

After records, reports and files, the backup asks for [recent changes](https://static.developer.intuit.com/output_html/qbo/docs/learn/explore-the-quickbooks-online-api/change-data-capture.html) across 33 record types. The window starts just under 30 days before the check, independently of report dates. A deletion notice may contain only a type, ID and timestamp. It cannot recover a deleted invoice's previous contents. When a group reaches 1,000 results the importer retries smaller groups. If one type alone hits the limit, it tries shorter periods and marks the result incomplete. Source restrictions, interruptions and changes after a check can still leave gaps.

**Recent changes** shows discrepancies by type and source ID. Compare both versions from the receipt, keep the ZIP and run another backup while the company is quiet. A conflicting transaction, account, customer, vendor or product stops conversion. An unavailable change check appears as a coverage gap. Older archives have no check. It cannot guarantee a consistent snapshot or a full edit history.

The original responses stay in `capture/raw/`. The searchable `capture/recent_changes.jsonl` index points to those files. Changed fields have their own source paths in **Custom fields**. Identical entries already on the corresponding record stay listed once. The importer never posts or deletes entries based on the change feed.

### Customer and transaction counts

Open **Backup coverage** and check for a difference such as “2 of 3” under Customers. Keep the ZIP, check access to the missing data and run a new backup. The app keeps both captures. A partial required list prevents conversion.

For new backups, when a standard query omits its total or reports exactly one full page, the importer requests a [separate count](https://static.developer.intuit.com/output_html/qbo/docs/learn/explore-the-quickbooks-online-api/data-queries.html) using the same filter. When that count is unavailable, it records a warning and checks the next position for lists with IDs until it gets an empty page or an error. [Company currencies](https://static.developer.intuit.com/output_html/qbo/docs/workflows/manage-multiple-currencies.html) do not support a separate count. The ZIP includes the original successful count response. The receipt records the method and any returned total. A matching count alone cannot rule out changes during export.

If the same ID appears twice, only the first copy counts toward that list. When the copies differ, open **Conflicting record versions** in the backup or in the ZIP under **Other**. Each entry links to both original responses and identifies the row in each. Search **Custom fields** for values returned in the conflicting version. The first response may be older or newer. A fresh backup is needed to resolve the conflict.

If the reported total changes, the importer keeps reading pages with record IDs and flags the list for review. It stops on an empty page, a request failure, invalid pagination or two consecutive pages with no new records. A repeated page can still conceal records. The ZIP retains the original pages and any saved QuickBooks query faults, including retries.

Before conversion, the importer compares accounts, customers, vendors, supported transactions and saved item lists with the original query pages. It checks filters, offsets and contents before applying the date range. Older archives without query evidence retain their previous verification rules.

### Transaction check

After **Verify for import**, open **Transaction check**. It compares source transactions against the reopened book by ID, type and date. Use the filter to review exceptions and select a reference to open the exact original record. The ZIP's `receipt.json` includes a full list under `workspaceVerification.transactionIndex` when downloaded after verification. Other source categories have their own coverage table. A restored ZIP must pass verification locally before these results apply.

- **Posted** includes one entry per matched transaction. Opening inventory from matching reports is marked separately in the index.
- **Archive only** includes voids, transactions beyond the verified dates and linked inventory details without a matching value entry. Their original files remain available. A record dated after the cutoff can still affect an earlier open balance. If the earlier balance cannot be explained, the book stays unverified.
- **Credit applied** means a zero-cash payment used an existing credit. Its links change the amounts owed without creating a cash entry.

For [invoices](https://developer.intuit.com/app/developer/qbo/docs/api/accounting/most-commonly-used/invoice), [payments](https://developer.intuit.com/app/developer/qbo/docs/api/accounting/all-entities/Payment), bill payments and sales receipts, the full importer checks the source void marker, zero amounts, quantities, balances, links and report evidence. An unresolved conflict stops verification. The original pre-void amounts cannot be reconstructed from the voided record alone. Run `.venv/bin/python -B benchmarks/qbo_void_replay.py` to replay four public Intuit void examples against a synthetic ledger and restore the resulting ZIP offline.

### Inventory value and customer totals

After verification, **Inventory value** identifies opening inventory and adjustments included in the ledger. The report period can extend back to an earlier inventory start date on an item. Starting values require matching Journal and General Ledger entries for inventory and opening balance equity, plus matching trial balances. These entries are labeled as report evidence. For adjustments, the importer also checks the linked QuickBooks record, date, item assets and adjustment account. The filtered Transaction List and typed links supply adjustment IDs. The complete list remains unverified.

For supported invoices, sales receipts, credit memos and refund receipts, the original document total stays separate from cost of goods sold. The extra cost must match opposite entries in the mapped inventory asset and cost accounts. For example, a $100 receipt and a $40 inventory cost produce one $100 sale with both ledger movements. An unexplained difference stops verification. The downloaded receipt lists the values under `workspaceVerification.inventory`.

**Opening inventory** compares the Inventory Valuation Summary with the product list and the closing USD trial balance by asset account. If a quantity differs, a product is missing, the date or currency differs, or the report total fails, review the original reports. The book can still carry verified financial balances. No partial quantities are loaded. An earlier cutoff can differ from the current quantities supplied by QuickBooks.

For a matched capture, open **Sales & expenses → Opening inventory** in a newly imported workspace. This is a fixed snapshot. Posting an order does not change the opening quantities. The original ledger already contains the stock value. No duplicate stock valuation entry is posted. Downloaded backups include the result in `receipt.stockAtClose` and in `Start here.html`. Older working books remain unchanged.

### When QuickBooks limits access

Check **Backup coverage** for the category, Intuit error code and next step. The ZIP keeps any related source data separate from the unavailable original. Review `receipt.json` under `relatedRecords` for sales document tax amounts, sales tax payment rows from the journal and general ledger, and invoices referencing unavailable time activities. A payment can have several report rows. Do not sum these copies or use them as a filed tax return.

- **5030 on TaxPayment** means this region does not expose that resource. Reconcile sales tax payments against the original tax centre and keep copies of the payment confirmations.
- **5020 on TaxSummary** means access was denied. Check the company and administrator permissions, then try a fresh backup. Retain a separate copy of the tax report if available.
- **9347 on ChangeOrder** means the plan lacks the required Construction entitlement. Save any change orders separately if the business used them previously.
- **Projects** requires access to the company and [Intuit's project-management.project scope](https://static.developer.intuit.com/output_html/qbo/docs/learn/scopes.html). An accounting connection alone does not demonstrate this permission.
- **610** means Intuit could not find the linked record. Use **Record links → Unresolved links** to review the source invoice. Preserve any separate timesheets.
- **Recent changes** checks wrapped recurring templates using the recurring reference. The receipt lists explicitly unsupported types separately. They remain part of the requested count and never count as checked.

### Save manual exports with a backup

In [Import data](http://127.0.0.1:8325/accounting/import-data), select the QuickBooks backup and check its company and dates. Open **Review missing data → Add files** (or **Additional exports** when no categories are missing). Follow the advice for each category and the [Intuit export guide](https://quickbooks.intuit.com/learn-support/en-us/help-article/list-management/export-reports-lists-data-quickbooks-online/L1xleDrLp_US_en_US). Select up to 250 files totaling 128 MiB per batch. Use PDF, CSV, XLSX, XLS, TXT, JSON, JPEG or PNG. Check the contents yourself before attaching files. The app cannot establish which company produced a spreadsheet.

Choose **Save new backup**. Download the new ZIP and keep its new capture ID separately. Subsequent batches should start from this new copy. Use the original local capture for any online file retries before adding exports. To view a saved export, use its download link or extract a copy of the ZIP and open `Start here.html`. The original backup remains intact. Identical content in the same category is saved once.

Manual files are reference material. They do not close API gaps or create accounting entries. Verify the new capture independently before creating a book. Keep the unencrypted ZIP secure.

### Exchange rate history

New captures query the currencies discovered in company records, including home currency and inactive company currencies. The importer divides full pages into non-overlapping date ranges, keeping the original responses and recording selected periods in `source.json`. The service can return a page size as the total and can repeat or skip dates when given an offset. The archived history excludes unrelated currency pairs from the global catalogue. A changed or inconsistent response requires review. Foreign currency ledger conversion remains outside the verified USD flow.

### Individual records and coverage

New backups ask for the [Transaction List](https://developer.intuit.com/app/developer/qbo/docs/api/accounting/all-entities/transactionlist) with the InventoryQuantityAdjustment filter. This follows the [Intuit inventory workflow](https://static.developer.intuit.com/output_html/qbo/docs/workflows/manage-inventory/inventory-adjustment.html). Each returned period must identify its dates and each adjustment ID, or explicitly report no data. The app also checks typed references in documents, reports and attachments. Duplicate references share one read. The archive retains the report and the individual responses for later review. During conversion, derived adjustment and change order records must agree with the response for that ID.

**Backup coverage** shows the number of IDs found and how many details were saved. The inventory range includes earlier history used to establish opening balances. Earlier dates outside that range and later changes are unverified. Identified [change orders](https://developer.intuit.com/app/developer/qbo/docs/api/accounting/all-entities/changeorder) stay in the archive. Even if all referenced IDs were saved, a complete project list has not been established. An interrupted capture can recover already returned details for browsing and export.

### Interrupted backups and report gaps

After a shutdown, return to **Import data** and choose **Recover archive**. Recovery checks the saved data and works offline. A checkpoint exists only after the first response has been saved locally. A request still in flight at shutdown may need to be repeated.

- If record capture stopped early, download the partial archive. Completed query pages and accepted report periods remain searchable. The ZIP keeps the raw responses already saved, including incomplete replies. A response received just before shutdown may be available only in the original files. Start a new backup to build a working book. The ledger never combines incomplete records from two runs.
- If the file stage stopped, inspect the saved records and choose **Retry missing files** when connected to the same sandbox. The importer keeps the existing downloads, checks each missing document’s source version before and after download, and saves a separate backup. Changed records and records without a reliable version stay flagged. Generated PDFs can still reflect current branding. Retry is available only for backups captured locally with this version. Restored ZIPs alone do not authorize live requests.
- Check **Backup coverage** and run **Verify for import** on the new backup. Retrying files leaves the original book and archive intact. It does not repair missing ledger records.

Open **Backup coverage** to see affected dates or the starting record of a failed request. The importer retries interrupted reads, follows short pages when the source reports more rows, and checks for a complete PDF marker. Repeated rate limits pause further requests for this backup. If data is still missing, reconnect if needed and capture again. A new run starts a separate backup. It never splices records from different runs.

For a report size error or a read timeout, the Journal, General Ledger, transaction lists, Profit and Loss Detail and Inventory Valuation Detail can retry shorter periods. In the ZIP, each report’s `windows` in `receipt.json` lists accepted periods and original paths under `capture/`. Rejected parent responses, when received as report JSON, remain in the raw archive. They add no postings. Import verifies complete date coverage and checks the contents of accepted Journal and General Ledger parts against their originals. A missing day in either blocks conversion. Silent provider omissions may still be undetectable. Check totals against QuickBooks before switching.

After unzipping, open **Start here.html** and choose **Original report responses**. Each saved period links to its reading copy and the original JSON. The index also lists incomplete attempts and saved QuickBooks error replies. A successful HTTP status alone does not certify a complete report. The receipt records each match under `coverage[].reportEvidence`. A mismatch flags the copy for review. For backups with report windows, mismatched opening, historical or closing trial balances and saved aging reports block conversion. The original files remain downloadable.

If the General Ledger endpoint rejects a request or provides only summary columns, the importer can try GeneralLedgerDetail for the same period. The original responses stay in the ZIP. The selected response is tied to its date window by file path and verified before posting. The alternate route has only been tested offline.

### Recover individual files

In **Import data**, open **Attachments, PDFs and notes** for a QuickBooks backup. Choose a document type or search by filename, source ID or linked record. New backups request PDFs for invoices, estimates, sales receipts, refund receipts, purchase orders, credit memos and [customer payments](https://developer.intuit.com/app/developer/qbo/docs/api/accounting/all-entities/payment). Choose **Never requested** to find missing requests in older backups. The file count covers known eligible records in this archive. It cannot include records the source never returned. Select a record to inspect the saved source row. **Download** retrieves the archived bytes even when the book cannot display the format. **Read note** opens the original attachment note. Files and notes remain available without creating a working book.

Accounting records and report checks run before file downloads. The importer requests details for sparse attachment IDs and retrieves original attachments before generated PDFs. When a temporary file link fails, it requests a replacement once and verifies the size if supplied. An unavailable file remains listed for review. Check access in QuickBooks and make a new backup to retry. Older backups can flag unresolved IDs that were absent from the original download count. Notes without files are excluded from that count. The ZIP retains the original response bodies, a file inventory and any successfully saved binaries.

### Compare the restored book with QuickBooks

After **Verify for import**, open **Opening and closing balances** in the backup review. The same comparison is in **Start here.html** and `receipt.json` under `workspaceVerification.balanceProof` when you download a verified backup. The dates are the day before the requested period and the closing date. A missing source amount is different from a reported zero. The year-end column explains a verified presentation difference for retained earnings without adding a journal entry. A match covers the two trial balances and the imported postings. Separate coverage warnings still apply.

Before creating the actual workspace the app reopens its database and checks the transaction numbers, dates, accounts, debit and credit amounts, outstanding balances and direct payment allocations. Empty local accounts for missing roles are allowed. A discrepancy prevents publishing that workspace. Restoring a ZIP requires a new verification before conversion. The original capture can still be downloaded independently.

QuickBooks customer and vendor custom values are also stored on the imported contacts, including those with no transactions. For form fields, saved preferences can supply a name for an otherwise unnamed definition. Line-level values remain available via **Custom fields** in the archive. Existing books are unchanged.

The local regression test `.venv/bin/python -B -m unittest tests.test_qbo_balances` uses synthetic data, two independent storage folders and restarted HTTP servers. It verifies the original bytes through export and restore, then retries a receipt and a bill payment. It also changes a posting date in a disposable destination and verifies that publication fails. A live Intuit sandbox remains a separate check.

### Independent checks on open balances

New backups request customer and vendor aging reports at the selected cutoff. After **Verify for import**, open **Open balances**. The summary compares net balances for each source customer or vendor ID. It includes unused credits and unapplied payments. Detail compares open document IDs, party IDs, transaction types and open amounts when available. **IDs only** means the report lacked open amounts. **Unchecked** means the report could not establish an independent match. Check those balances in QuickBooks before relying on the book.

A difference blocks workspace creation. Check the source IDs and amounts on the review screen, then take a new backup after resolving the difference. The backup stays downloadable. The ZIP receipt includes any recorded aging conflict or the latest verified snapshot’s aging results. A restored ZIP must be checked again. Earlier backups retain their original verification scope.

### Bank deposits

In **Sales & expenses**, open an imported deposit to inspect the payments, sales receipts, direct amounts and deductions. Follow a payment to its invoices. Deposit links do not change invoice allocations. An unexplained net amount, an unmatched bank movement or a duplicate link blocks conversion. The ZIP lists the checked deposits under `workspaceVerification.deposits` after verification.

### Payments and credits

Verify for import now creates a temporary working book, closes and reopens it, and checks every imported document balance, journal count and account movement before offering workspace creation. Previously saved app backups without this check need verification again. Downloads after a successful check include the results in receipt.json under workspaceVerification. The summary is a convenience copy. Only captured payloads are covered by the capture ID, and restoring never grants verification based on the receipt.

A credit memo or vendor credit posts once on its original date. The app retains the payment ID, line amounts, date, customer or vendor and document IDs as a group. If several credits and invoices appear in one group, open the group to inspect each amount. The importer never guesses which credit covered which portion of an invoice. A zero-cash application changes open balances without posting a payment. The receipt identifies balances calculated from linked applications when QuickBooks omitted both remaining-credit fields. Check these against the source before relying on them.

In **Sales & expenses**, open a credit memo or vendor credit and select **Apply credit** to use its remaining amount against the same party's open documents. This changes only the local book. Mixed vendor payments covering several bills do not provide an exact cash split by asset category. Check the cash flow classification for those groups. Ambiguous links, payments against unsupported types, missing invoices and unexplained amounts stop verification. The original capture remains available.

### Estimates and purchase orders

After verifying an archive, check the counts for each form type. Create a new workspace from that snapshot. Open **Sales & expenses → Estimates & orders** when the backup contains these forms. Search by number, party or category. Select a form to inspect the saved lines, status, source links and available files. QuickBooks generates PDFs at download time. The original response bytes remain in the ZIP. Existing workspaces keep their original data.

These forms never post on import. A simple pending or accepted estimate with a mapped customer can start one invoice draft. A simple open purchase order with a mapped vendor can start one bill draft. Check for changes since capture first. An unlinked USD order for verified stock can start a bill against the mapped inventory asset account. Stock sales still need review. Use **Recheck draft eligibility** for earlier verified captures. This reruns the disposable workspace checks and refreshes the preview without updating an existing book.

Supported drafts include one simple percentage on the appropriate purchase or sales side and one trailing pre-tax estimate discount. Tax, discount and total must match in cents. Compound taxes, ambiguous rates, mixed taxable and exempt bill lines, linked forms and incomplete data require review. A supported untaxed foreign form can retain its explicit source exchange rate in a USD book. Confirm the rate for the new date. This does not enable foreign historical journal imports. Never assume a missing link means the job has yet to be billed.

Drafts start with today’s date and a 30-day due date. Check the actual price, tax, payment terms, dates and accounts before saving. Source categories, attachments and additional fields remain on the original. Only posting the local invoice or bill affects the ledger. Reopen the original to follow the draft or posted record. The source status remains unchanged.

### Company categories

Open **Accounts and categories** inside the selected backup. Filter by group or search for a name, code or ID. Select a name for the original row or **View first** to follow a saved reference. QuickBooks classes and locations remain read-only references on imported transactions. Product categories remain in the archive. See [the category guide](CATEGORIES.md) for exception handling and Xero.

### Command line

Use the same local database as the app when the archive should appear in Import data. The commands assume the server's sandbox configuration is also present in the shell environment. Use new output paths and keep the printed capture ID as CAPTURE_ID.

```sh
.venv/bin/python -B connectors.py --database data/workspaces/imports/archive.sqlite qbo-backup "$QBO_REALM_ID" --from 2025-01-01 --through 2026-12-17 --zip data/company.zip
.venv/bin/python -B connectors.py --database data/workspaces/imports/archive.sqlite qbo-pack "$CAPTURE_ID" data/another-copy.zip
.venv/bin/python -B connectors.py --database data/recovered.sqlite qbo-unpack "$CAPTURE_ID" data/company.zip
.venv/bin/python -B connectors.py --database data/recovered.sqlite restore "$CAPTURE_ID" data/recovered-files
```

To find interrupted runs and save one offline, use its run ID. The final command is optional and uses the recovered capture ID when only files are missing.

```sh
.venv/bin/python -B connectors.py --database data/workspaces/imports/archive.sqlite qbo-interrupted
.venv/bin/python -B connectors.py --database data/workspaces/imports/archive.sqlite qbo-recover "$RUN_ID" --zip data/interrupted.zip
.venv/bin/python -B connectors.py --database data/workspaces/imports/archive.sqlite qbo-retry-files "$QBO_REALM_ID" "$CAPTURE_ID" --zip data/retried.zip
```

The legacy dated command below is still available for the narrower period-only workflow. It does not make the expanded backup.

## Original period-only capture

OwnBook can create a local, read-only Python Accounting book from a report-backed QuickBooks Online capture. Each book represents movements in a selected period. Beancount independently checks the posted journal in memory. The source archive remains separate.

**Test status** — One authenticated USD sandbox company passed ledger reconciliation and ZIP recovery. [See the five remaining unavailable datasets and test scope](MIGRATION-STATUS.md). Other companies, permissions and report formats may differ. Use synthetic USD accrual data. The local databases contain plaintext records. Keep them private.

## Reproduce without credentials

Run from the project root after initializing the pinned submodules and installing [the connector dependencies](CONNECTORS.md) and [book runtime](BOOK.md). The demo intercepts every HTTP request, uses a temporary mock token and needs a fresh destination directory.

```sh
.venv/bin/python -B -m unittest -v
.venv/bin/python -B benchmarks/qbo_demo.py data/new-qbo-example --large
```

[Saved test result](benchmarks/results/qbo-migration.json) · Offline transaction viewer (`data/qbo-demo/review.html`) · [Migration tests](tests/test_qbo.py)

The larger example uses 1,001 invoices, one customer payment split across two invoices, one bill and one supplier payment. The $950 bill has two expense lines. Python Accounting splits the credit to mirror them, yielding 2,010 postings from 2,009 source rows. The two sides each total $12,110.00. Open invoices total $3,359.98 and the open bill is $150.00. Replay checks the same book without appending or replacing it.

## Capture and build

The default environment is the Intuit sandbox. Use the OAuth credentials for the selected test company through QBO_CLIENT_ID, QBO_CLIENT_SECRET and QBO_REFRESH_TOKEN. The example assumes QBO_REALM_ID holds its company ID. Use dates covering a complete set of linked documents. Run while no one is editing the test company.

```sh
.venv/bin/python -B connectors.py --database data/qbo/archive.sqlite qbo "$QBO_REALM_ID" \
  --from 2026-01-01 --through 2026-03-31 --book data/qbo/book.sqlite
```

The command makes read requests to the accounting service and uses the OAuth token endpoint. A rotated token may be written beside the archive. The capture ID goes to standard error, and the successful reconciliation summary goes to standard output as JSON. Omitting `--book` saves only the dated capture. Omitting both dates selects the older entity-only export. Older captures lack the independent reports and cannot be promoted automatically.

To replay a dated capture offline or recover its original connector files into a new directory, use its printed ID.

```sh
.venv/bin/python -B connectors.py --database data/qbo/archive.sqlite qbo-migrate CAPTURE_ID data/qbo/book.sqlite
.venv/bin/python -B connectors.py --database data/qbo/archive.sqlite restore CAPTURE_ID data/qbo/recovered
```

## Evidence and checks

1. The dated exporter uses the upstream connector's rotating OAuth helper. It fetches company metadata, active and inactive accounts, customers and vendors, and dated transaction entities in pages of 1,000. It requests the Journal and General Ledger reports for the same period and accounting basis. The archive stores decoded connector files, including the report envelopes. Decimal JSON fractions are preserved as text.
2. The importer verifies the capture inventory and every payload hash. It requires matching transaction IDs, dates, account IDs and debit and credit amounts across both reports. Journal detail supplies postings once. General Ledger detail supplies separate movement controls. Entity records supply identity, document references and links. The original capture ID and realm are retained in the normalized snapshot controls.
3. Payments use [Intuit's structured links](https://static.developer.intuit.com/output_html/qbo/docs/workflows/manage-linked-transactions.html). The importer checks both directions, party IDs, references, line amounts, unapplied customer payments and outstanding invoice and bill balances. It never assigns a payment from free text. The engine book includes source_documents and payment_allocations tables alongside journal entries. These preserve evidence for read-only reconciliation. They do not create editable native invoices or initiate payments.
4. Opening a QBO snapshot regenerates its mapping from the archived files and checks the stored journal. Publishing a book requires SQLite integrity checks, agreement with posted amounts, saved relationship checks and a Beancount check. A failed download leaves no completed capture. A failed mapping retains the source capture for review. An existing output is only reopened for verification. Use a fresh output for changed snapshots.
5. Recovery verifies the full inventory using the stored provider, revision, filenames, hashes and counts. Files are reconstructed in a temporary folder and published only after all payloads pass. This detects missing stored files. It cannot prove an upstream service supplied every record.

## Limits of the original period-only capture

- The selected period must include the linked payments and invoices or bills needed to explain current balances. Missing links, ambiguous report fields, unsupported posting types, voided records, foreign currency and mixed credit applications can stop conversion. A stopped conversion needs investigation. Do not fill gaps with assumed allocations.
- The importer requires stable transaction IDs in report type cells, account IDs, party evidence, debit and credit detail, matching dates, USD and accrual headers. It uses English transaction names. It does not automatically split oversized [Intuit reports](https://static.developer.intuit.com/output_html/qbo/docs/workflows/run-reports.html) into windows.
- This scope excludes attachments, payroll, historical deletions, prior-period opening balances and full financial statement or aging reconciliation. Current open amounts cover captured documents only. Keep the original books and backups. No production rollout or live-account verification has been performed.

---

[OwnBook](https://ownbook1.vercel.app/) · [QuickBooks imports](https://ownbook1.vercel.app/docs/migration/quickbooks) · [Report a problem](https://ownbook1.vercel.app/#report)
