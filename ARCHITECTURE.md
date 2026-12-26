# OwnBook data ownership and posting

A book UUID selects one company, its local file and, for a new app workspace, the corresponding Tryton database and native workspace. Resolve it with [workspace.Registry](workspace.py) and [the book API](app.py). Source archives, posted movements, document state and the CRM each answer a different question. Keep their keys together when backing up a book. A single database dump cannot reconstruct the entire product.

```mermaid
flowchart TD
  QB[QuickBooks files] --> Intake[Provider adapters and shared preservation]
  X[Xero files] --> Intake
  Intake --> Archive[Original artifacts and verified snapshot]
  Archive --> Staging[Recheck evidence and stage working book]
  Staging --> Seed[initialize and seed_import]
  UI[Browser or versioned API] --> Command[mutate and dispatch]
  Seed --> Tx[operations.transaction]
  Command --> Tx
  Tx --> Local[SQLite documents, allocations and checked journal projection]
  Local --> Coordinator[tryton_engine.coordinate]
  Coordinator --> PG[Tryton posted moves in PostgreSQL]
  PG -->|verified move IDs and decision| Coordinator
  Coordinator -->|commit ID and digest| Local
  Local --> State[register, snapshot and reports]
  CRM[CRM identity] -->|explicit links| State
  State --> Browser[Book detail and report exports]
  State --> Publish[ledger_views.sync]
  Publish --> Native[Native accounting lists]
```

## Which record to trust

| Fact | Owner and write path | Consumers and recovery |
| --- | --- | --- |
| Uploaded evidence | [QuickBooks](qbo_files/README.md) and [Xero](xero_files/README.md) use [shared intake](preservation/intake.py). The import archive keeps capture artifacts, original bytes and provenance. [Portable restore](portable.py) verifies the package. | [Review](import_review.py) verifies a disposable book. [archive.read](archive.py) rechecks digest, provider conversion, controls and stored lines. A working correction leaves these originals unchanged. |
| Company and document identity | [Company binding](company_sources.py) connects snapshot and provider company to a book. [seed_import](operations.py) maintains source IDs in source_documents, source_directory and related tables. Local activity.id references a unique transaction through activity.txn. | A source identifier is text. Keep leading zeros. Document number, name and reference are display data. [Native keys](ledger_views.py) use UUIDv5 of book, record kind and local key. A bank row includes both activity and account. |
| Posted debits and credits | [Tryton posting](tryton_engine/posting.py) creates and posts moves in the book's PostgreSQL database. la_move maps local transaction IDs to unique Tryton move IDs, la_party maps parties. | SQLite transaction and ledger rows are a checked projection. [Check books](operations.py) compares them to the engine. Other SQLite rows hold original working data. Do not discard the file or edit either journal by hand. |
| Commercial documents | [Operations](operations.py) owns contacts, activity details, drafts and schedules. [Invoicing](invoicing.py) prepares item pricing, numbering, customer details and branding. [Source forms](source_forms.py) bind conversions to drafts and posted activity. | A posted invoice and its journal share a transaction link. The invoice amount and its journal lines describe one sale. Drafts have no posted income. |
| Applied amounts | [relationships.py](relationships.py) translates provider payment kinds to working kinds and writes explicit applied rows. Imported source links are retained separately in payment_allocations. [Credit groups](credit_groups.py) preserve many-to-many evidence. [Report settlements](qbo_files/settlements.py) preserve aggregate evidence. | register derives open amounts. PostgreSQL la_book stores the active allocation payload in transaction IDs. [Tryton settlement](tryton_engine/settlement.py) reconciles a fully balanced connected group. An open invoice can have a valid partial allocation with no full reconciliation. |
| Corrections and bank history | [workflows.correct](workflows.py) records a linked offset and reason. [Bank matching](bankfiles.py) records the bank identity and matching activity. Statements and cleared rows belong to the book. | Original and offset remain auditable. Reversing an applied payment reopens the document. Historical links support cash classification. A void excludes both sides from active bank movement. A dated reversal offsets on its own date. |
| Field definitions and values | [ImportFields](custom_fields.py) resolves source namespace and definition ID or name fallback, with provider, company and column identity when supplied. book_fields holds definitions. Entity payloads, account_fields and source_contact_fields retain values. [Line evidence](preservation/fields.py) stays attached to source rows. | Render and filter by field ID. Two fields can share a label. Never convert provider IDs through the local integer key parser. |
| Settings | [Workspace registry](twenty/workspace.json) and [settings routes](web/settings/README.md) own navigation. invoice_settings, invoice_products and invoice_files belong to a book. [Delivery](delivery.py) stores per-book state separately. [Access settings](key_settings.py) share the API grant store. | Invoice branding is captured when preparing the invoice. A change to current settings does not retroactively change preserved source evidence. |
| CRM and native views | [CRM](crm.py) owns current people, companies and opportunities. crm_contacts links a role to a source type and UUID. [ledger_views](ledger_views.py) and [native list builders](twenty/records.py) publish accounting fields. | Book-only contacts can exist without a CRM row. Reads resolve available linked names. Publication reads the same directory. Published accounting fields can be regenerated from the book. CRM records, view preferences and user-added fields have their own lifecycle. |

## Financial rules and retry boundaries

1. **Verified import.** Source capture and snapshot publication have separate commits. A failed verification retains evidence for review. The application checks company identity and requires explicit selection to create a separate copy. It stages the book and links the completed SQLite file into the workspace. This does not give the archive, workspace provisioning and native publication one shared SQL transaction.
2. **Write.** Browser commands and the [versioned API](accounting_api.py) reach the application write handler. operations.mutate looks up actions.request before comparing the supplied company version. An identical command returns its saved result. A reused ID with changed content or a stale new command is rejected. A new user action can have a different request ID. Never infer that two same-amount sales are duplicates.
3. **Calculate.** [migration.cents](migration.py) parses exact USD amounts. Invoice quantities and rates use Decimal and invoice amounts round half up. Ledger arithmetic uses signed integer cents. Tryton receives decimal amounts and native money fields use 10,000 micros per cent. [reports](operations.py) sums the posted lines for income, trial and cash. Bank movement uses bank legs. The invoice face value never adds to cash by itself.
4. **Allocate.** Incoming provider Payment becomes Receipt. BillPayment becomes Payment. Validate party, control type, date and available amounts. Each payment command may target a document once. Another command can apply more of the remaining balance. Source pairs have a composite key. Working applications have no independent public allocation ID. Preserve both endpoints, day, amount and multiplicity. Never deduplicate history by the pair alone.
5. **Commit or recover.** SQLite enables foreign keys and uses BEGIN IMMEDIATE for writes. [coordinate](tryton_engine/__init__.py) serializes by book, resolves pending decisions and compares the prior projection digest before writing. A changed posting payload triggers the prepared PostgreSQL transaction, verified move mappings and a SQLite commit with the matching transaction ID. Resolution reads the durable SQLite ID to commit or roll back the prepared transaction. Metadata-only changes can commit without a new move. Preserve the pending marker until resolution. See [recovery notes](tryton_engine/README.md).
6. **Read and refresh.** The book snapshot supplies the register, balances, statuses and reports. A cached page alone cannot verify PostgreSQL. After a financial save or workspace open, [publication](ledger_views.py) creates missing native rows and patches changed fields. An interrupted native HTTP exchange allows one retry per sync. The publisher reads the affected collection again before writing because the server may already have accepted a request. It never repeats the financial command. The changed count includes acknowledged writes only. If publication still fails after a save, the ledger remains committed. Use Settings → Book details → Refresh views once the service recovers. A browser reload alone may keep stale rows. Sync skips empty collections and preserves unmatched native IDs. A void retains the original and its offset. CRM records and view preferences remain independent. See [publication checks](tests/test_twenty.py).

## Reference checks

- PostgreSQL [transaction boundaries](https://www.postgresql.org/docs/current/tutorial-transactions.html), [constraints](https://www.postgresql.org/docs/16/ddl-constraints.html) and [prepared transactions](https://www.postgresql.org/docs/16/sql-prepare-transaction.html) explain why database keys, application checks and a durable cross-store decision serve different purposes. A row check alone cannot guarantee a balanced multi-line move.
- [Tryton accounting design](https://docs.tryton.org/latest/modules-account/design/index.html) and [Odoo double entry](https://www.odoo.com/documentation/18.0/applications/finance/accounting.html) support the move and balanced counterpart model. OwnBook uses Tryton for new app books. It does not write a second Odoo ledger.
- ERPNext's [immutable ledger](https://docs.frappe.io/erpnext/immutable-ledger-in-erpnext) and [payment entry](https://docs.frappe.io/erpnext/payment-entry) illustrate linked corrections and explicit allocations. OwnBook keeps a separate working allocation history alongside the posted control lines.

## Regression and compatibility

[Posting parity](migration_quality/test_posting_parity.py) checks a $120 service invoice and $40 receipt through local commands and both restored manual file formats. Expected results are $80 open, $120 accrual income and $40 operating cash. Run [migration checks](migration_quality/README.md) for the SQLite and isolated PostgreSQL commands.

Existing unbound working files use Python Accounting. The standalone [derived book exporter](BOOK.md) also uses Python Accounting. A bound Tryton book keeps its engine even when PostgreSQL is offline. The following details concern standalone recovery and historical adapter planning.

## Standalone archive boundaries

- archive.py saves the input bytes before parsing. SHA-256 covers adapter ID plus two fixed-length file hashes. The same package reuses one snapshot. Changed inputs produce a separate snapshot. This detects accidental damage, not malicious database rewrites.
- migration.py maps both supported CSV layouts into one posting shape. USD is stored in integer cents. Any failed control prevents publishing the whole batch. Source capture and publication are separate commits so interrupted captures can be retried. Changes to parser semantics require a new adapter ID.
- SQLite sources, results and lines keep evidence, status and queryable postings distinct. A failed run stores its diagnostic. The local viewer is derived, never the source of record. The database is application-managed, not write-protected. Retain separate backups.
- [book.py](BOOK.md) uses the pinned Python Accounting checkout as the single writer of derived books. The Beancount pass is mandatory for dated QBO captures and optional for CSV. It checks the saved postings against independent source movements. Only verified snapshots are eligible.
- recover.py opens SQLite read-only. Recovering a rejected input does not mark it as valid.

## Historical adapter roadmap and gates

1. **QuickBooks Online first.** Validate the [report-backed adapter](QBO.md) with [dlt-quickbooks](https://github.com/jpig18/dlt-quickbooks) in an Intuit sandbox. Capture raw paginated responses, reports and binary attachments with company ID, source IDs, retrieval timestamps, scope, version and hashes before mapping. Preserve nested payment allocations. Do not derive financial postings twice from both invoices and ledger reports.
2. **Desktop.** Run [qbd-exporter](https://github.com/teich/qbd-exporter) on an authorized Windows machine with QuickBooks installed. Transfer the read-only snapshot, not a live company file. Require a consistent capture window.
3. **Xero.** Evaluate [XeroTrust](https://github.com/cjw296/xerotrust). Confirm [Journals permissions](https://developer.xero.com/documentation/api/accounting/journals) and document coverage. Missing scopes must be visible. Manual journals alone are insufficient.
4. **Before editable books.** Require entity-by-entity counts and ID sets, line splits, independent trial balance, balance sheet, profit and loss, receivables and payables aging, currency and basis agreement, payment links and file hashes. Test voids, deletes, partial payments, retries and restoration on a clean machine. Block completion for unexplained differences. Keep payroll and inaccessible history explicit.
5. **Later deployment.** Keep source adapters separate from storage. A future private VPS requires authenticated authorization, company isolation, encrypted transport and backups, concurrency controls and restore tests. The local HTML is not a server.

Pinned submodules are connected through [the capture bridge](CONNECTORS.md). The following roadmap covers work beyond initial capture. Review license terms and platform permissions before adoption. The current whole-file importer and fully rendered HTML target small test packages. Stream and paginate before testing large company histories.

## Editable workspace

[Workspace design and operational boundaries](WORKSPACE.md) describe local company files, document evidence and the independent check. The immutable migration path and editable working files have separate lifecycles.

### Operational extensions

The first write to a pre-extension working book adds the workflow tables inside the same outer transaction. Reading alone does not upgrade the file. A preview is read-only and a bank import revalidates rows in the write transaction. Each bank file selection records identifiers and linked activity. The retry log holds a digest of the upload instead of the source file. QBO archives follow their independent preservation rules.

The legacy adapter uses adjusting periods for older dates. The Tryton adapter creates fiscal years and standard periods as needed. Original transaction numbers and amounts survive corrections. Reversals carry their own dates and references. Additional checks compare the managed loan and asset accounts to repayment schedules and weighted cost records. The UI posts against the same application API and never edits the SQLite file directly.

---

[OwnBook](https://ownbook1.vercel.app/) · [Developer guide](https://ownbook1.vercel.app/docs/developers/introduction) · [Report a problem](https://ownbook1.vercel.app/#report)
