# Xero imports

Open **Settings → Import data → Xero** in OwnBook. Upload exports without credentials or choose an organisation already connected by the local administrator. An OwnBook backup ZIP and capture ID go under **Restore a backup ZIP**. Keep the originals and separately store the ID. The test evidence is in [Migration status](../MIGRATION-STATUS.md).

## Prepare one organisation

Use one USD accrual organisation and its full history. Confirm its name and a stable ID. Files cannot authenticate the organisation. Confirm the same closing date across the exports. Each import accepts up to 250 files and 128 MiB in total. Prefer original CSV, XLSX or ZIP files. These are the layouts the parser understands. A particular Xero export may need different report options or a separate summary.

| Report | Required information |
| --- | --- |
| [Chart of accounts](https://central.xero.com/0/article/Export-or-print-your-chart-of-accounts?userregion=true) | Code, Name, Type. Keep codes as text. Use unique account names and codes. |
| [Journal](https://central.xero.com/0/article/Journal-report) | Full history from the first posting. Numeric Journal ID on each line, Date, Source, Account Code, Debit, Credit. Document and payment journals also need Contact and the related document number in Reference or InvoiceNumber. |
| Trial Balance | One closing period, account code or matching account name, Debit and Credit. The filename or heading should include Trial Balance. |
| Invoices.csv and Bills.csv | Approved documents with ContactName, InvoiceNumber, InvoiceDate, DueDate, Total, AmountDue (or InvoiceAmountDue). Repeat contact and number on each item row. Separate sales from bills. Use US or ISO dates. For splits include a target per control line or add an allocation CSV. |
| Contacts.csv | Optional ContactName and EmailAddress. |

[reports.py](reports.py) recognises the layouts, balances each journal and checks individual closing balances. [The shared decoder](../preservation/reader.py) enforces upload, archive and workbook limits. [The capture layer](__init__.py) indexes original bytes by hash and rebuilds the derived data at verification. The existing [Xero translator](../xero_migration.py) checks document links before creating a working book. Unsupported content may remain in the archive. An invalid or unsafe upload can be rejected before it is saved. Inspect the receipt and keep all originals. File imports do not recreate payroll, attachments as native records, multicurrency or edited transaction histories.

### Invoice and bill lines

[Document lines](document_lines.py) groups new manual imports by document type, contact and document number. Keep each document in one file. Separate batches may contain different documents. Use LineAmount and, for tax-exclusive amounts, TaxAmount. A repeated document must have amounts on all lines or unique LineItemID values on all lines. If amounts are absent, only the journal amounts are shown. Conflicting totals, dates, duplicate IDs and overlapping batches require correction.

TrackingName1 and TrackingOption1 (and additional numbered pairs) stay on their own rows alongside extra fields. These fields are internal, searchable source evidence. Their values never change postings. Earlier saved captures retain their original parser. Run `.venv/bin/python -B -m unittest xero_files.test_document_lines` from the project root for the restore and conflict checks.

## Connected imports

[connection.py](connection.py) uses the pinned XeroTrust export definitions. Set OWNBOOK_XERO_TENANT to one authorised tenant ID and OWNBOOK_XERO_AUTH to an existing private XeroTrust authentication file on the local server. Use a regular file owned by the server user with permissions 0600. The UI never requests the file path, token or secret. Do not commit it. A configured connection is checked when the user confirms a backup. [Xero restricts journal access](https://developer.xero.com/documentation/api/accounting/journals/). A connection can exist without access to the required journal.

A failed category keeps the backup available for review and blocks creation. Reconnect and capture again after access is restored. Add a matching Trial Balance to a saved connected capture for independent comparison. Other supplemental uploads are retained as evidence only. An incomplete connected export cannot be repaired by overriding it with a different journal. Start a separate full file import if necessary.

Each collection request uses a 60-second timeout. A rate limit allows one retry per request if Xero specifies a wait of up to 60 seconds. A longer, invalid or repeated limit stops the capture and marks remaining categories unavailable. Repeated pages, journal numbers that stop advancing and malformed responses block verification. An empty list is a valid result.

[xero_transport.py](../tests/xero_transport.py) supplies temporary test credentials and local HTTP responses to the installed pyxero client. It is only used by tests and the [browser runner](../benchmarks/README.md#end-to-end-migration-checks). No connection is installed in the running app.

[Tests](test_files.py) cover offline reports, missing files, a corrected set, duplicates, original bytes, portable restore, a mismatched closing balance and simulated provider failures. Live Xero access and native Xero exports remain unverified.

### Reuse an earlier upload

Open the connected backup and choose **Add files to backup**. **File source** lists earlier manual uploads for the same organisation ID and name when they contain new files. A local code that differs from the Xero tenant ID will not match. Check that the dates agree before confirming. The [shared reader](../saved_uploads.py) verifies both capture identities, restores the original bytes and uses the existing upload checks. An uploaded Trial Balance is checked against the connected journal. Other supplemental files remain available as originals.

### Allocations and credits

[Allocation matching](allocations.py) uses the journal number, customer or supplier, account side, target and amount. For a payment covering multiple invoices or bills, put each document number on its own receivable or payable line. Alternatively add a CSV with these columns, including Date for later credit applications.

```csv
Journal ID,Applied To,Amount Applied,Date
4,INV1,10.00,2026-01-02
4,INV2,15.00,2026-01-02
```

Keep credit notes, prepayments and overpayments with their customer invoices or supplier bills. Include Type, ContactName, InvoiceNumber, InvoiceDate, Total and AmountDue. A credit may also use CreditNoteNumber, CreditNoteDate and RemainingCredit. Use the same sign for the total and its remaining amount. The source journal must identify the credit and the receivable or payable posting. A credit applied to multiple documents needs the allocation file. The credit reduces a balance through the existing credit groups without adding a second cash posting. Ambiguous targets, conflicting totals and missing source documents require review.

Export in batches of up to 500 documents. Keep every line of one document in the same file. A full batch prompts an additional check, even when the supplied journal balances.

### Manual history

See [bank history and fiscal-year controls](../preservation/README.md#working-book-verification-for-manual-files). Enter the Trial Balance date when the export lacks a heading. Spend Money and Receive Money carry the contact and posting descriptions. Include AmountPaid and AmountCredited when available. OwnBook compares each with the linked payments and credits.

For an edited invoice or bill, export the full original, reversal and replacement sequence with journal IDs. Only exact opposite postings on the original date can cancel a version. The journal preserves the history while the live document carries its current balance. Unapplied bank prepayments posted directly to an asset or liability keep the contact, reference and account. These do not create a second receivable or payable. Partly applied advances outside the control accounts need separate transfer evidence and stop for review.

---

[OwnBook](https://ownbook1.vercel.app/) · [Xero imports](https://ownbook1.vercel.app/docs/migration/xero) · [Report a problem](https://ownbook1.vercel.app/#report)
