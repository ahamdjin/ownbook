# Local Tryton accounting

The configured Mac runs Twenty on 8325 and the existing OwnBook API on 8317. Use [start.command](../start.command). It starts the dedicated PostgreSQL 16 container on loopback port 15488. Each book has a database named la_ followed by its workspace ID. The database comes from an empty USD template. No separate Tryton web interface runs.

## Where the data lives

- Tryton 8.0.17 creates the chart, parties, fiscal years, periods and posted double-entry moves. A separate interpreter runs [posting.py](posting.py) against unmodified Tryton modules. Only the adapter's mapping tables use direct SQL writes. The shared source archive remains independent.
- OwnBook owns the invoice and bill editors, custom fields, original files, pricing, corrections, payment allocation details, bank statements and the data used to display reports. The integration posts these as Tryton journal moves. It does not create a second set of native Tryton invoice, stock or payment documents. Twenty owns CRM identity and the working interface.
- [settlement.py](settlement.py) reconciles fully balanced groups of linked control lines with a single account and party. A payment spanning two invoices stays partially open in Tryton until the linked group balances. The app retains the individual open balances. Explicit allocation links are also stored in PostgreSQL.
- The former Python Accounting adapter remains for older unbound files, standalone book.py exports and regression tests. The app launches with Tryton for new books. Existing bound files always select Tryton. There is no fallback writer if PostgreSQL is offline.
- The app stores a checked local projection in data/workspaces. Each posting requires matching dates, accounts, cents, sides, control parties and due dates. The adapter prepares the PostgreSQL transaction, commits the corresponding ID in SQLite, then finalizes PostgreSQL. A pending marker under data/tryton lets the next access complete or roll back an interrupted decision. Keep these files together. Do not manually commit prepared transactions or clear the markers.
- **Reports → Check books** compares the workspace against the saved moves and annual debit and credit totals from Tryton’s general ledger. Beancount provides a separate arithmetic check. Ordinary page reads use the local projection. The current implementation verifies the full journal during posting. Large-company performance is unmeasured.

## Available storage

Before import verification or creation of a working book, [cluster.py](cluster.py) checks the host and the dedicated OwnBook PostgreSQL volume. Its 512 MiB minimum gives the database and Twenty room to keep working. This floor does not guarantee a larger import will fit. The local service uses the existing Docker CLI with the explicit colima-ledgerarchive context. An unavailable volume check stops the operation. Isolated tests check only their temporary storage.

Saving and downloading a backup do not require a new Tryton database. Keep the ZIP and its separate ID. If verification stops for low space, recover storage and retry from the saved import. If the shared volume is already full, Twenty itself may be unavailable until the volume recovers. Never infer that a database is disposable from an empty pending marker.

For a complete local Mac installation, follow the [cold recovery procedure](../macos/RECOVERY.md). A matched accounting export alone omits the native CRM, its files and the shared provider archive.

## Concurrent import checks

The gateway serializes checks against the shared `la_preview` database with session advisory lock 201023. It covers setup, retries and rollback. Closing the guard connection releases the lock on success or failure. The separate template creation lock 201022 is released before waiting. Ordinary workspace reads and posting use their own databases.

## Operating the local prototype

Use synthetic data only. Keep the existing dedicated Colima profile and cached postgres:16-alpine image. Run from the project root. Startup reads the pinned [package lock](../benchmarks/tryton/requirements.lock). The normal launcher handles the first command.

```sh
sh tryton_engine/start.sh
.venv/bin/python -B app.py
```

For a matched accounting backup of the primary workspace run

```sh
.venv/bin/python -B -m tryton_engine.backup "$(cat data/primary-book)"
```

A finished folder under `data/tryton/backups/<book>/` contains `<book>.sqlite`, `accounting.dump` and `manifest.json`. The command holds the workspace lock, audits the book, checks SQLite integrity and reads the dump inventory. Treat a directory without a complete manifest as unfinished. An inventory check alone cannot prove a successful restore.

The pair covers one working book. PostgreSQL holds posted moves and the allocation record. SQLite holds the document details, local contacts, custom field definitions and values, embedded invoice attachments, allocation links and reporting projection. Preserve both files together with their original book ID. Keep separate copies of original provider files, the verified archive with its snapshot and capture IDs, external CRM data and metadata, host workspace mapping, engine configuration, credentials and external delivery settings. A provider ZIP alone cannot recover later work.

### Isolated accounting recovery drill

OwnBook has no full application restore command for this format. These are operator checks for a synthetic book in a disposable environment. Never point the drill at a running installation or overwrite a database, workspace or primary selection.

1. Use two independent PostgreSQL 16 test clusters with the project test harness in [benchmarks](../benchmarks/README.md#disposable-tryton-storage). With `OWNBOOK_TEST_CLUSTER` set, the backup command uses that cluster's `workspaces/`, private port and `backups/`. Pass the synthetic book ID directly to `tryton_engine.backup`. Transfer the entire completed directory before the source fixture exits.
2. Verify both SHA-256 digests against the manifest. Check SQLite integrity, foreign keys and the single `tryton_book.key` and `tid` against the manifest. Stop on any mismatch.
3. On the empty target cluster, confirm the database is absent. Use PostgreSQL's `createdb -T template0` to create `la_<book>` as the test role. Use `pg_restore --exit-on-error --single-transaction` on the custom dump into that new database. Specify the private target host, port, role and database explicitly. Confirm the single `la_book.tid` equals the manifest commit. Stop on error and leave the original backup untouched.
4. Place a fresh byte-verified copy of `<book>.sqlite` in the empty target workspace folder. Run `operations.check(path)` with Tryton enabled on that target before serving it. Compare the returned Tryton proof with the manifest. A normal page can read the SQLite projection alone. Use **Reports → Check books** to audit postings, and reconcile actual balances, allocations and posting IDs.
5. Verify the separate archive with `archive.read` and original file hashes. Match the archive snapshot to the company and verify CRM links separately if used. Preserve pending markers in an interrupted installation and use normal engine recovery. Never combine a dump with an earlier working file, even for the same company.

## Verification on 17 December 2026

- The existing sample was staged, compared, then switched under its original ID. Its original file remains in data/tryton/upgrade under the book ID. All 22 transactions and 10 accounts matched. The running app and a separate database restored from the backup each had 44 lines with $129,059.50 on each side.
- The regular regression suite passed 251 tests. It exercises the original adapter. Another 20 selected tests ran with Tryton enabled, covering migration, document edits, credits, bank deposits, inventory entries, cross-year history, taxes, currency settlement, API access and recovery before and after the local commit.
- Browser evidence (`output/playwright/tryton-verified/results.json`) used synthetic QuickBooks responses and the real app screens. Capture, restore, verify, create, settle and reopen passed. The fixture explicitly leaves InventoryAdjustment and ChangeOrder unavailable. This does not establish Intuit sandbox coverage or full QuickBooks or Xero migration.
- A separate browser check in the running Twenty instance loaded the overview, three invoices, two bills, 22 transactions and the profit and loss report. No live provider writes were performed.

To repeat the core checks, use a fresh evidence directory. Use the [disposable PostgreSQL test server](../benchmarks/README.md#disposable-tryton-storage) so no test books accumulate in the working database cluster.

```sh
.venv/bin/python -B benchmarks/isolated_tryton.py -m unittest tryton_engine.test_commit tests.test_operations.Workflows.test_qbo_to_live_receipt_and_supplier_payment
OWNBOOK_ENGINE=tryton .venv/bin/python -B benchmarks/check_qbo_workflow.py --evidence output/playwright/tryton-replay
```

---

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs) · [Report a problem](https://ownbook1.vercel.app/#report)
