# Tryton 8.0.17 accounting trial

Evaluated on 17 December 2026 using Python 3.13.12 and Tryton’s Proteus client. The code here is an isolated experiment. Twenty, the existing writer, workspace files and migration code remain unchanged. No Intuit connection was used.

## Recommendation

Keep PostgreSQL for the next trial. Tryton can own the journal, receivables, payables, invoice posting, payment allocation and reconciliation. Keep the source archive, identity mapping and migration checks in OwnBook. Keep Twenty as the user interface. No engine switch has been made.

A direct server-side posting test submitted a $1.00 debit against a $0.99 credit. PostgreSQL rejected it. With this SQLite installation the server marked it posted inside the transaction. The test deliberately aborted the transaction and checked that no invalid record remained. This finding concerns this version and code path. The SQLite results record the failure even when the diagnostic script finishes successfully.

## Evidence

| Check | Result |
|---|---|
| Source | 23 unmodified source archives verified against PyPI SHA-256 digests. Server, Proteus and 21 business packages including one optional rules package for tests. |
| Upstream tests | 62 core and 34 extended scenarios passed in isolated SQLite test databases. See [scenario list](scenarios.tsv). The statement rules dependency was added after the first run. |
| Sample | The existing synthetic QuickBooks workflow archive, two invoices, one bill, one receipt and one vendor payment. No live or sandbox company. |
| Posting | Five posted moves and twelve lines. Six active accounts matched the source at January 31 and March 31, 2026, both by Tryton general ledger and independent journal sums. The two unused accounts were excluded. |
| Receipt | $3,500.01 was allocated as $3,000 and $500.01. Remaining invoice balances were $1,500 and $1,849.99. The $950 bill retained $150 after an $800 payment. |
| Follow-up | An additional receipt and vendor payment dated April 1 closed one invoice and the bill. The second invoice stayed open at $1,849.99. Both historical snapshots remained unchanged after restarting the script. Repeated runs retained seven posted moves. |
| Native reports | Invoice, general journal, general ledger and trial balance generated in ODT. Files opened as document archives and the invoice contained the source line description. Full formatting and tax compliance were outside the test. |
| Preservation | The full sample ZIP and four original PDFs plus a scan were attached through Tryton and read back with matching SHA-256 hashes. Three custom values including zero were checked inside the retrieved archive. |

See [PostgreSQL after import](results-postgres-imported.json), [after settlement](results-postgres-settled.json), [file hashes](files-postgres.json) and [SQLite control](results-sqlite-settled.json). The 20 active business modules are listed in each result. The optional statement rules package is exercised in separate test databases.

## Integration work remaining

- The sample maps six source accounts to the default chart and three source documents to invoices or bills. It uses a synthetic statement to apply both payments. This tests posting and allocation. A production importer must distinguish deposits, undeposited funds, genuine bank statements, transfers, unmatched payments and refunds.
- The sample uses Tryton’s standard test helpers for company, chart, period and sequence setup. Posting runs through the installed engine. Only the sample's historical due-date warning is acknowledged. Tryton assigns its own document numbers and keeps the source number in the reference.
- Name and reference lookups are adequate only for this fixed sample. Use provider, company, entity type and source ID for real mappings. Repeated names, corrections, retries and interrupted batches still need testing. Do not connect two writers to the same book.
- The estimate and first invoice both have ID 10. The estimate lacks a customer, so its PDF stays on the company. The payment PDF is attached to the trial statement. Both invoice PDFs and the scan use their invoice records. Preserving bytes does not make the estimate editable.
- Original custom fields remain inside the archive. Creating searchable fields, linking Twenty contacts, translating taxes and preserving source reports and provider-specific categories as usable records require an adapter. The ZIP attachment is a small-file test. Keep the independent archive as the source of truth.
- Before changing the app, replay a larger sandbox capture in isolation and reconcile every entity, attachment, balance and open amount. No head-to-head Odoo test has been run.

## Local reproduction

Run from this folder. The local environment and private database settings are under the ignored directories ../.envs/tryton and ../work/tryton. The script checks the exact fixture hash under ../../output/playwright/project-workflow before posting. It intentionally refuses another archive.

```sh
# Only on a fresh checkout with the original synthetic evidence available
uv venv --python 3.13 ../.envs/tryton
uv pip install --python ../.envs/tryton/bin/python -r requirements.lock
../.envs/tryton/bin/python -B sources.py
```

```sh
# Existing installation
sh db.sh
sh sqlite.sh
../.envs/tryton/bin/python -B trial.py postgres
../.envs/tryton/bin/python -B trial.py postgres --settle
../.envs/tryton/bin/python -B trial.py sqlite
../.envs/tryton/bin/python -B trial.py sqlite --settle
sh scenarios.sh core
sh scenarios.sh extended
sh db.sh stop
```

The dedicated PostgreSQL 16 container uses the local colima-ledgerarchive context, the cached postgres:16-alpine image and loopback port 15487. Stopping retains the volume. The existing sample databases already include the follow-up. A rerun checks both historical dates and the current state. No persistent Tryton web service is required. Generated ODTs are in ../work/tryton under the backend and phase name.

---

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs) · [Report a problem](https://ownbook1.vercel.app/#report)
