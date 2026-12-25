# Migration architecture

A company can try a migration without changing its active books. Extraction and accounting semantics stay separate. A snapshot is an independent version, never an automatic addition to prior periods.

```mermaid
flowchart TD
  QB[QuickBooks Online] --> C[Unchecked captures and artifacts]
  D[QuickBooks Desktop snapshot] --> C
  X[Xero] --> C
  C -->|Dated QBO only| J[Match Journal and General Ledger to entities and payment allocations]
  J --> S
  F[Journal CSV and independent controls] --> S[SQLite original source store]
  S --> A[Versioned format adapter]
  A --> V[Check identities, dates, counts, cents and account movements]
  V -->|failed| Q[Quarantine and keep originals]
  V -->|passed| L[Atomic posting snapshot]
  L --> R[Recheck original hash and replay mapping]
  R --> H[Offline searchable HTML]
  R --> P[Staged Python Accounting journal]
  P --> M[Reopen and reconcile against original]
  M -->|Required for QBO| B[Beancount in-memory validation]
  B -->|passed| O[Derived SQLite book]
  M -->|CSV without optional check| O
  S --> E[Byte-for-byte recovery]
  B -->|Separate verified working copy| W[Company SQLite with activity and document links]
  UI[React local browser] --> API[FastAPI on loopback]
  API --> T[Revision check and atomic posting]
  T --> PA[Python Accounting]
  PA --> W
  W --> Q[Reports and independent arithmetic checks]
  Q --> API
```

## Implemented boundaries

- archive.py saves the input bytes before parsing. SHA-256 covers adapter ID plus two fixed-length file hashes. The same package reuses one snapshot. Changed inputs produce a separate snapshot. This detects accidental damage, not malicious database rewrites.
- migration.py maps both supported CSV layouts into one posting shape. USD is stored in integer cents. Any failed control prevents publishing the whole batch. Source capture and publication are separate commits so interrupted captures can be retried. Changes to parser semantics require a new adapter ID.
- SQLite sources, results and lines keep evidence, status and queryable postings distinct. A failed run stores its diagnostic. The local viewer is derived, never the source of record. The database is application-managed, not write-protected. Retain separate backups.
- [book.py](BOOK.md) uses the pinned Python Accounting checkout as the single writer of derived books. The Beancount pass is mandatory for dated QBO captures and optional for CSV. It checks the saved postings against independent source movements. Only verified snapshots are eligible.
- recover.py opens SQLite read-only. Recovering a rejected input does not mark it as valid.

## Adapter roadmap and gates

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

The engine accepts journal entries in adjusting periods. The application uses this route for older dates, cent-rounded tax lines and FX settlement differences. Original transaction numbers and amounts survive corrections. Reversals carry their own dates and references. Additional checks compare the managed loan and asset accounts to repayment schedules and weighted cost records. The UI posts against the same application API and never edits the SQLite file directly.
