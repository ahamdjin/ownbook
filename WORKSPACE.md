# Local bookkeeping workspace

[Open Accounting in Twenty](http://127.0.0.1:8325/accounting/overview) · Automated test results (`data/twenty-tests.log`)

Double-click [start.command](start.command) on this Mac to start the dedicated local Twenty services and ledger. See [Twenty setup and access](twenty/README.md) for the owner login, permissions, startup and shutdown. The [standalone ledger](http://127.0.0.1:8317) remains available. Keep the server terminal open. A first launch creates an empty My business book. Existing books reopen unchanged.

Each business has its own Twenty workspace and one book. People, Companies, accounting, saved views and invoice settings stay with that business. Use **Business overview → Customize** for per-book display choices in this browser. Use **Edit** for the Twenty dashboard layout. **Chart of accounts → Columns** remembers visible columns for each book.

On **Sales & expenses**, select a total to filter the list and select it again to clear it. Money in and Money out use the net change across bank accounts, including journals such as opening capital. Transfers between bank accounts net to zero. To collect and To pay show the remaining balances of documents dated in the selected period. They exclude payments already applied.

The invoice and bill bars split unpaid balances by due date and applied payments by whether the document is fully paid. Select a segment to filter the list. The date filter uses document dates. Select rows to export the visible selection as CSV. The arrow next to **New invoice** opens payment and sales receipt actions. The arrow beside **New bill** offers bill payments and expenses.

## CRM and accounting automations

Open a person, company or opportunity and select **Accounting**. For a person or company you can start an invoice, bill or expense. For an opportunity you can open its draft or invoice, or prepare a new invoice with the customer and price filled in. To link an invoice you already started, choose a CRM customer and select an available opportunity. This preserves your line items.

**Sales & expenses → Automations** opens this workspace’s Twenty workflows. New workspaces activate the three standard templates once after the initial ledger sync. This keeps imported history from generating tasks. Manage individual workflows in Twenty. Later syncs leave your choices alone.

- **Prepare invoice when a deal is won** sets **Request invoice draft** when an opportunity moves to Customer. You can also set that field manually. While the workspace and local ledger are running, the ledger checks every 20 seconds. It requires a name, a positive USD amount in whole cents and a named company or point of contact. If both are present the company is billed. Fix missing deal details in Twenty and refresh **Invoices → Drafts** after the next check.
- **Create a review task for a new invoice** creates a Twenty task with the invoice number when the invoice first appears in Transactions. Payments update the existing invoice status.
- **Create a review task for a new bill** creates a Twenty task with the bill number when the bill first appears in Transactions.

The request field stays checked after processing. One automatic draft is allowed per opportunity. Review the revenue account, billing information, taxes and due date before posting. None of these workflows sends mail, creates payment links or posts to the ledger.

## Try a complete workflow

1. Open **Invoices → New invoice**, select a customer, add line items and save a draft. Open the draft to post it. Use **Receive payment** on the invoice row to record a full or partial payment. Open the invoice number for the payment history, printed copy or an edit.
2. Open **Bills → New bill** to record a vendor bill. Choose **Pay bill** on its row to record what you paid. **Unpaid** includes overdue and partially paid documents. **Saved view** opens the current workspace’s read-only list. The main list uses the selected local book.
3. Open **Reports** to compare profit and cash. Paying an existing invoice changes cash and the amount owed. Revenue was recognized when the invoice was posted. Use **Check books** to verify the entire company, regardless of the selected report dates.
4. For a new business, choose **Switch or create workspace → New workspace** from the top-left workspace menu. Start empty or select a verified synthetic archive under **Starting data**. The working book has a dedicated Tryton PostgreSQL database and a local SQLite file. A new import creates a separate workspace and book. Use **Link book records** in the book selector to match imported names to existing People or Companies. Check the selected name before posting.

### Local invoice editor

Open Settings → Invoicing and use [Invoice branding](http://127.0.0.1:8325/settings/invoicing/branding) and [Invoice defaults](http://127.0.0.1:8325/settings/invoicing/defaults) to save a business name, address, email, phone, logo, brand color, layout, payment instructions, customer message, default terms and tax rate for the selected book. Classic, Modern and Compact are print layouts. New invoices retain the branding they were posted with. Older local invoices without a branding snapshot use the current settings. The editor is also available from Sales & expenses and opportunity conversion.

Editor preview (`output/playwright/invoice-editor.png`)

- **New invoice** opens a full-page editor. Use **Show preview** on smaller screens. Select a Twenty person or company, or **Add customer** to save a book-only customer. Use the book selector’s **Link book records** to associate that customer with an existing Twenty record. The invoice email, billing and shipping addresses belong to this invoice. They do not modify the directory.
- Leave **Invoice no.** blank for automatic numbering or enter a unique value. **Reference** is separate. Choosing terms calculates the due date. Editing that date selects custom terms.
- Use **Catalog** to add or edit a product or service, or add it directly from a line. The unit price is a numeric default in the selected currency. Confirm currency and rate on foreign documents. Quantities and rates accept four decimal places. Each extended amount rounds to cents. A fixed or percentage discount is allocated across lines before tax. Mark taxable lines and set one manual sales tax rate. The selected income accounts receive net revenue. Positive lines must remain worth at least one cent. There is no automatic tax lookup, tax filing or inventory tracking.
- **Message to customer** and **Payment instructions** appear on the printable invoice. Private memos and attached files stay in the book. Attach up to five local PDF, PNG or JPEG files of up to 5 MB each. Logos accept PNG or JPEG up to 1 MB. File bytes stay in the local book, shared by identical files. Removing an attachment from a revision preserves the older version. Book files are unencrypted. Use synthetic data.
- Saving a catalog item, new customer or settings change takes effect immediately, even if you cancel the invoice. A draft has no ledger impact. A posted invoice opens a receivable. **Print preview** opens the browser print or PDF view. Recurring copies receive fresh numbers without the original attachments. Review each occurrence before posting.

### Email, payments and reminders

Under Settings → Invoicing open [Invoice email](http://127.0.0.1:8325/settings/invoicing/email), [Online payments](http://127.0.0.1:8325/settings/invoicing/payments) or [Payment reminders](http://127.0.0.1:8325/settings/invoicing/reminders) in the selected book. Everything starts disconnected. Use a disposable account and synthetic invoices for testing. This prototype is a single-user loopback server without a login. Anyone with access to the local server can use connected services. Never expose it to a network.

1. **Gmail** — Turn on [two-step verification](https://myaccount.google.com/signinoptions/two-step-verification), then [generate an app password](https://myaccount.google.com/apppasswords). Enter the sender address and that 16-character app password in Settings. Some managed accounts restrict [app passwords](https://support.google.com/accounts/answer/185833). Connecting signs in to Gmail over TLS without sending a message.
2. **Stripe** — Open [Stripe API keys](https://dashboard.stripe.com/apikeys) in a sandbox. Create a restricted key with Payment Links, Prices and Products write permissions. Connection checks read access. Creating the first link exercises write access. The app accepts restricted test and live keys. Live links can collect real money. On an open USD invoice, select **Create test link** or **Create payment link**. A single completion is allowed for the current balance. Test links cannot be emailed. Keep links unchanged in Stripe. Check the Stripe dashboard, deactivate the link and use **Receive payment** to record a verified payment. No webhook or automatic posting runs. Deactivate all links before disconnecting. On a timeout check Stripe before retrying. If the request is too old, deactivate any matching link there before clearing the unconfirmed request.
3. **Reminders** — Connect Gmail, enable reminders and choose a local hour and up to five dates relative to the due date. Save the schedule. When sending a new invoice, check **Send reminders** to enroll it. Global changes apply to enrolled invoices. The server checks every minute after the selected hour on each scheduled day, including after waking that day. Earlier days are skipped. A paid, voided or replaced invoice is ineligible. The server sends at most one message per invoice per local day. Start or stop reminders from a sent invoice, or pause globally in Settings.
4. **Send** — Open the number of a posted invoice created in the current editor with a customer email. **Review & send** shows the recipient, subject, outstanding balance and optional live link. Only **Send email** submits the message to Gmail. PDF generation uses Node and installed Google Chrome to render the branded print page. The private memo and uploaded files are excluded. Check Gmail Sent for an uncertain attempt before confirming its status. Imported records, legacy invoices without a saved customer snapshot, drafts and bills are excluded.

Gmail and Stripe credentials are saved only in macOS Keychain for this book path. Disconnect removes the local credential. Revoke the credential at the provider if necessary. Keep the private `data/workspaces/.delivery` directory with its books when backing up. It contains schedules, delivery status, sender and payment URLs. Do not run multiple server instances on the same books. If the backup moves, reconnect credentials and check existing Stripe links before resuming.

### Document history

**Edit invoice** and **Edit bill** apply to local, unallocated documents without a correction, managed posting or reconciliation. The ledger offsets the original and posts its replacement in one transaction. Open **Previous version** to review the original. **Sales & expenses** shows both entries and the offset. Imported records retain their original evidence. **Print preview** opens a separate tab for the browser’s print or PDF command. There is no email delivery or bank transfer.

Run `.venv/bin/python -B benchmarks/check_documents.py` after building the web client. It exercises drafts, revisions, sorting, search, partial and full payments, history, print preview and reload on a disposable sample book.

## GnuCash comparison

The [GnuCash feature list](https://www.gnucash.org/features.phtml) and [user documentation](https://www.gnucash.org/docs.phtml) are the comparison points. This app implements selected workflows in the OwnBook application around Python Accounting. No GnuCash installation, embedded GnuCash engine or file compatibility is implied.

| Area | Available now | Boundary |
| --- | --- | --- |
| Companies and accounts | Create, switch and rename companies. Add accounts and rename them. | One receivable and payable control account each, a flat chart and USD base currency. No consolidation. |
| Sales and purchases | Multi-line invoices, bills, cash sales, expenses, editable drafts, reuse of eligible documents and printing. Track customers and vendors with separate jobs. | Imported contacts come from document evidence. No full address book reconstruction, credit notes or automatic sending of new invoices. |
| Taxes | One manual tax rate per USD sale or purchase. Invoices support taxable and exempt lines and pre-tax discounts. Sales tax posts as a liability and recoverable purchase tax as an asset. | Exclusive rates only, rounded once per document. The user determines the rate and recoverability. No filing, tax tables or jurisdiction lookup. |
| Payments | Customer receipts and supplier payments, partial and split allocation, unapplied balances and settlement after import. | OwnBook tracks individual applications. Tryton reconciles fully balanced groups of linked control lines. Recording a payment moves no funds. Customers can pay separately through live Stripe links. |
| Corrections | On eligible local entries, **Correct entry** adds an equal and opposite journal with a reason. Void uses the original date. Reverse uses the selected date. Reversing a payment reopens its documents. | Correct linked payments before the document. Reopen a reconciled statement before changing it. Imported entries, offsets, loan postings and trades remain protected. No erasure or general undo. |
| Register | Choose one account, search, filter dates or clearing status, view running balances, mark entries cleared and export CSV. Entries can span calendar years from 1900 through today. | Debits increase the displayed balance. Historical entries use adjusting-period journals. No arbitrary inline changes to posted entries, account hierarchy or period-close assistant. |
| Bank statements | Preview CSV, QIF, OFX or QFX, review possible matches, or explicitly select a counterparty account. Match an ending balance with zero difference. Reopen statements newest first, with a reason. | Single-account USD statements only. No live bank access. First balance starts at zero. Include the opening entry. A finalized statement locks the account through its date. |
| Recurrence | Daily, weekly, biweekly, monthly, quarterly, semiannual or annual. Due count, pause, resume and reschedule. | Post each occurrence after review. No unattended postings or formula-driven templates. |
| Reports | Profit and loss, balance sheet, cash flow, trial balance, general ledger, grouped custom detail and saved filters. Print and CSV export for custom detail. | A saved view belongs to this browser and company. Reports depend on available opening history. No custom report scripting. |
| Planning | Monthly budgets versus actual results. Customer or vendor jobs with linked entries. Fixed-rate loan calculator, debt proceeds and split principal and interest payments. | Copying a budget through December replaces later plans for that year. Loans use equal monthly periods, no fees, no extra principal or variable rates. First payment date controls the calendar, without day-count prorating. |
| Portfolio | Buy and sell securities and foreign units. Enter manual quotes and see book cost, realized gains and unrealized changes. | Weighted average cost, no shorts, automated price feeds, splits, brokerage imports or tax-lot selection. Quotes update valuation only. |
| Foreign documents | Enter two-decimal invoices or bills at a manual USD rate. Settle any portion from the document and record exchange differences in the ledger. | USD remains the base and payment bank currency. Untaxed and non-recurring foreign documents only. No foreign QuickBooks imports or full foreign-denominated account registers. |
| Check printing | Open a local vendor payment or named expense, then **Print check** to preview the amount, payee, words, date and memo. | A single preprinted-stock layout. No signature or routing data. Test alignment on plain paper. Physical printer alignment is unverified. |
| Migration | Verified journal CSV, dated QuickBooks Online captures and supported USD XeroTrust exports. Rebuild from a prepared archive and continue posting locally. | See [sandbox and offline results](MIGRATION-STATUS.md). No live OAuth in the UI, automatic sync, GnuCash file reader or complete QuickBooks migration. |

Use synthetic data only. This remains a single-user testing build. Files are plaintext. See the [Tryton integration and backup notes](tryton_engine/README.md). Payroll, inventory costing, tax filing, and accountant permissions remain outside this build. Twenty provides CRM features through a separate local service.

### Using the new screens

- Under **Account register**, select a bank and choose **Import statement**. A CSV needs Date, Description and signed Amount, or separate positive Debit and Credit columns. If both formats are present, the signed amount must equal credit minus debit. Preview and posting use the same checks for repeated headings, conflicting amounts and currency. ISO dates work directly. Select US or day-first order for dates using slashes. Files are processed locally with limits of 2 million characters and 2,000 entries. Use one bank account per file. Avoid split QIF entries, complex OFX documents and non-USD statements.
- Every preview row starts skipped. Select an existing entry to match without posting. Choose a different account to create a journal. A bank ID is the strongest duplicate indicator. Without it, matching relies on date, amount, description and occurrence order. Changed text and overlapping exports can require manual review. Matching does not finalize a statement. Voiding or reversing a posting keeps its statement link and original bank description. Reimporting the same bank row cannot post it again.
- In **Planning**, create a job under the customer or vendor, then select that contact on a sale, bill, expense or invoice. **Loans** previews payment dates and interest before recording proceeds. Only the next due payment is offered.
- In **Reports**, choose **Custom detail** for grouping, account, contact and entry filters. **Check books** covers the whole company, irrespective of report dates.
- On an invoice or bill, enter a currency code such as EUR and a manual USD rate. **Settle EUR** uses the rate on the settlement date. For example, an invoice of EUR 200 at 1.05 records USD 210. Collecting EUR 80 at 1.10 adds USD 88 to the bank, clears USD 84 of receivables, and records a USD 4 gain. EUR 120, equivalent to USD 126 at the original rate, remains open.

## Data integrity

- Tryton writes the ledger in PostgreSQL. A prepared transaction and a durable local commit ID coordinate each posting with the SQLite projection. Each post compares the actual debit and credit amounts to the request. A failed allocation or statement check rolls the transaction back. Write requests carry a company revision and request identifier.
- The app rechecks source evidence and reconstructs a separate working copy in staging before publication. Unsupported control accounts and failed checks prevent the working copy from appearing. Reopening the original historical viewer continues to show the original balances.
- **Check books** checks SQLite integrity, balanced journal entries, open documents against receivables and payables, prior statement balances, cleared items, offsets, foreign document balances, loan principal and holdings against ledger cost. Beancount independently recomputes the arithmetic in memory. These checks cannot verify completeness of the original business records or establish correct accounting policy.
- Working files live in the ignored directory data/workspaces (`data/workspaces`). The API accepts only the configured loopback host, checks origin on writes and serves local assets. Do not expose it over the network. Use a [matched accounting backup](tryton_engine/README.md) and preserve the Twenty data and original archives separately.

## Rebuild and test

Use the pinned checkouts, [book environment](BOOK.md) and [connector environment](CONNECTORS.md). From the project directory run

```sh
uv pip install --python .venv/bin/python -r app-requirements.txt
(cd web && npm ci && npm run build)
.venv/bin/python -B -m unittest -v
sh benchmarks/check-sources.sh
sh tryton_engine/start.sh
.venv/bin/python -B app.py
```

After building the web app, run `.venv/bin/python -B benchmarks/check_local_bank.py` with the locally cached Playwright CLI and browser. This check uses a temporary sample book on a private loopback port. It selects an expense account, matches an existing sale and reimports the statement to check duplicate prevention. It also verifies the resulting debit and credit and both statement links.

A local demo archive is available only if you explicitly pass the file at startup. Use a separate folder and port to isolate tests.

```sh
.venv/bin/python -B app.py --archive data/qbo-demo/csv-archive.sqlite --roles examples/accounts.json --folder data/test-books --port 8321
```

QBO snapshots use their verified account roles. For a dated synthetic capture see [QBO.md](QBO.md). Only a verified snapshot is eligible. Missing original evidence or broken allocation links block import.

## Verification record

On December 16, 2026, all 95 automated tests passed, including simulated SMTP, Stripe request formatting and duplicate reminder checks. Run `.venv/bin/python -B benchmarks/check_delivery.py` to check settings, enrollment, payment links and email with a real Chrome-rendered PDF and simulated providers. The document browser check settled a $125.50 invoice and a $125.50 bill in two payments each and verified the ledger after reload. The Twenty checks cover local-only lookups, exact USD amounts and atomic contact linking. The native views matched 22 transactions and 10 accounts. All nine embedded screens loaded. On a disposable book, a single Person received an invoice, a full payment and a supplier bill. The sample book’s transaction data and trial balance matched the pre-integration backup. Settings remained pinned at the bottom at 1512 × 910 and 1140 × 680. In a separate test book a linked opportunity became a draft with no ledger impact. Posting it increased the entry count from 22 to 23. The 18 extended workflow tests include prior-year postings, corrections, cross-file duplicates, atomic rollback, statement reopening, loan payoff, foreign settlement, investment cost and opening the previous workspace format. Browser checks used isolated test files. A sample bill payment reduced cash and bills due by $1,340. A $400.99 draft invoice followed by a $300 receipt left $100.99 unpaid. The statement matched and the scheduled expense survived reload. The 1,004-transaction QBO example opened with $3,359.98 outstanding. A new $1,500 receipt left $1,859.98. The automated migration test also verifies the original archive stays byte-identical after new customer and supplier payments.

Browser checks also covered creating a job, budgeting, correcting a taxed historical invoice, recording a loan and repayment, partial security sale, custom reports, importing the same file twice, foreign settlement and check print preview. The existing sample passed its separate 22-entry ledger check.

The design follows the [ERPNext payment allocation workflow](https://docs.frappe.io/erpnext/payment-entry) and [GnuCash statement reconciliation workflow](https://code.gnucash.org/website/docs/v2.4/C/gnucash-help/acct-reconcile.html). The project implements these patterns around the existing Python Accounting engine. No ERPNext or GnuCash source was copied into the app. No upstream checkout was edited.

## Accounting custom fields

Open **Invoices → Custom fields → New field**. The same manager is available from Bills, Sales & expenses, Chart of accounts, and invoice settings. Each book has its own definitions. Choose text, number, date, dropdown or yes/no. Mark a field required to enforce it at posting time. A draft can be incomplete. Disable a field to stop using it on new forms. Clear inactive values from open drafts and recurring templates or reactivate their definition before posting.

- Pick the forms that use a field. Enable **Show as a column in transaction lists** for optional invoice, bill and transaction columns. On Chart of accounts, choose the field under **Columns**. Search matches posted values. **Reports → Custom detail** supports grouping and filtering. Transaction values take precedence over an account value for the same field on that line.
- Internal is the default. **Show on printed transactions and PDFs** opts a field into new printed documents, including customer invoices and their email PDFs. Posted transactions retain the label, value and print choice they had when posted. Review these choices before posting a revision or a recurring entry. Internal values are visible in the local app, internal reports and bookkeeping CSVs. They have no impact on amounts or ledger postings.
- Choose a supported People, Companies or Opportunities field as the source. **Fill from Twenty** copies values into empty fields on a linked transaction. Supported source types are text, number, date, boolean, select and rating. An opportunity is linked through Invoice from opportunity. Verify values before posting. The copy stays local and never updates Twenty or changes automatically.
- New working books created from verified QuickBooks captures read top-level CustomField values on imported transactions, participating accounts and the customers and vendors linked to supported documents. Imported values begin as internal text with their QuickBooks definition IDs retained where supplied. The original files stay unchanged. Unused lists, line-level fields, missing API data and older working books are outside this mapping. Tests use simulated QuickBooks responses.
- Run `.venv/bin/python -B -m unittest tests.test_custom_fields` and `.venv/bin/python -B benchmarks/check_fields.py` after building the web app. The browser check uses the local demo Twenty directory and a disposable book. Set FIELD_ARTIFACTS to an absolute output folder to keep screenshots, a test CSV and a rendered invoice.

---

[OwnBook](https://ownbook1.vercel.app/) · [Workspaces](https://ownbook1.vercel.app/docs/getting-started/workspaces) · [Report a problem](https://ownbook1.vercel.app/#report)
