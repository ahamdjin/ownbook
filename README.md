# OwnBook

OwnBook brings local bookkeeping, customer records and QuickBooks and Xero imports into one workspace. **This repository is a preview for synthetic data.** Keep the application on loopback. A fresh checkout includes no company records, credentials or preconfigured services.

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs) · [Download](https://ownbook1.vercel.app/get-started) · **[Report a problem ↗](https://ownbook1.vercel.app/#report)**

## Start with OwnBook 0.1.9

| Where you’ll run it | Setup | Requirements |
| --- | --- | --- |
| Mac | [Apple silicon DMG](https://ownbook1.vercel.app/get-started#downloads) · [Mac guide](https://ownbook1.vercel.app/docs/getting-started/mac) | macOS 15 or later, or macOS 14 with Docker Desktop. Ad hoc signed and unnotarized. |
| Windows | [Windows x64 EXE](https://ownbook1.vercel.app/get-started#downloads) · [Windows guide](https://ownbook1.vercel.app/docs/getting-started/windows) | Windows 11 with WSL 2. Unsigned preview. Inspected but never run on Windows. |
| Local Docker | [Docker guide](https://ownbook1.vercel.app/docs/getting-started/docker) · [Compose file](docker/compose.yaml) | Docker Compose v2 with Linux containers on ARM64 or AMD64. |

Both desktop installers need internet access on first use. [Release notes](https://ownbook1.vercel.app/releases) · [SHA-256 checksums](https://ownbook1.vercel.app/downloads/SHA256SUMS.txt) · [Versioned downloads on GitHub](https://github.com/ahamdjin/ownbook/releases/tag/v0.1.9)

## Choose your next step

- **Starting fresh?** [Create your first invoice](https://ownbook1.vercel.app/docs/getting-started/quickstart) and [record a payment](https://ownbook1.vercel.app/docs/user-guide/payments).
- **Moving your books?** Follow the [QuickBooks](https://ownbook1.vercel.app/docs/migration/quickbooks) or [Xero](https://ownbook1.vercel.app/docs/migration/xero) guide, then [check your balances](https://ownbook1.vercel.app/docs/migration/verification).
- **Testing an integration?** Start with the [developer guide](https://ownbook1.vercel.app/docs/developers/introduction) and [API reference](API.md).

[License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [Security](SECURITY.md) · [Architecture](ARCHITECTURE.md)

OwnBook is source-available under the [OwnBook Personal and Internal Business Use License 1.0](LICENSE). You can download, build and run unchanged OwnBook from this repository for personal and internal business use. It reserves modification, redistribution, hosting for others and product rebranding rights. Third-party components retain their own terms. The [optional conversion package](qbo_conversion/README.md) is excluded. Standard QuickBooks Online and Xero file imports use the shared core.

## Help improve OwnBook

[Report a problem](https://ownbook1.vercel.app/#report) opens the private OwnBook form. Include the version, your platform, what you tried and what you expected. For example, “I imported a $100 invoice and a $35 payment. The balance still showed $100.”

Use invented records only. Leave out customer details, exports, credentials and logs. Read the [contribution guide](CONTRIBUTING.md) for code changes and the [security policy](SECURITY.md) for vulnerabilities.

## Source checkout

Clone with Git to include all seven pinned dependencies. GitHub source ZIPs omit submodule contents. For a local development environment use Git, uv, Python 3.13, Node.js and npm. Run these commands in a fresh directory on macOS.

```sh
git clone --recurse-submodules https://github.com/ahamdjin/ownbook.git
cd ownbook
git submodule status
uv run --no-project --python 3.13 bootstrap.py
.venv/bin/python -B setup_book.py
uv pip install --python .venv/bin/python -r app-requirements.txt
(cd web && npm ci && npm run build)
(cd twenty && npm ci && npm run typecheck && npm run build)
.venv/bin/python -B -m unittest tests.test_archive tests.test_migration_extras tests.test_xero_migration tests.test_qbo tests.test_shared_workspace tests.test_qbo_backup tests.test_connectors
```

A new installation starts with an empty **My business** book. Existing books are preserved on upgrade. Build the web assets before running app tests. See [workspace provisioning](twenty/README.md), [accounting setup](tryton_engine/README.md) and [local services](WORKSPACE.md) before first launch. The configured Mac launcher also needs Colima, Docker with Compose, local secrets and the workspace setup. For a standalone sample without those services, [run the read-only archive](#run-the-read-only-archive-locally).

## Guides

[Contribution guide](CONTRIBUTING.md) · [Regression tests](tests/README.md) · [OwnBook brand colors](brand/README.md) · [Shared controls, routes and engine](web/shared/README.md)

[Desktop packaging](desktop/README.md) · [Windows preview](windows/README.md) · [Apple Silicon Mac preview](macos/README.md) · [Tester instructions](macos/Start%20Here.txt)

[Open Accounting](http://127.0.0.1:8325/accounting/overview) or use [start.command](start.command) on this configured Mac. See [workspace setup and coverage](WORKSPACE.md) for the editable app and its limits. Use synthetic data only.

[Web source map](web/README.md) · [Settings directory](web/settings/README.md) · [Local accounting API](API.md) · [Twenty setup, login and boundaries](twenty/README.md) · [Standalone ledger](http://127.0.0.1:8317)

The original migration viewer stays read-only. Open the generated `data/review.html` from the archive example in a browser. Expand a transaction to see the original CSV row numbers, debits and credits. The generated viewer is a standalone copy of one snapshot.

## QuickBooks Online

[Upload QuickBooks exports, match payments or supplement an API backup](qbo_files/README.md)

[Open Backups](http://127.0.0.1:8317/backups) · [Save a copy and browse it offline without creating a book](QBO.md#save-a-copy-without-creating-a-book)

[Preserve and restore a company ZIP](QBO.md#preserve-a-company-before-conversion) · [Import data](http://127.0.0.1:8325/accounting/import-data). See the [authenticated Intuit sandbox results and remaining gaps](MIGRATION-STATUS.md).

[Capture, reconcile and build a local book](QBO.md) from a USD accrual journal, General Ledger and structured payment links.

[QuickBooks conversion map and source audit](qbo_conversion/README.md) · [QuickBooks Desktop IIF list archive](CONNECTORS.md#desktop-iif-lists)

## Xero

Use [Xero files and connected imports](xero_files/README.md) for the supported USD layouts. [Restore the offline demo](MIGRATION-STATUS.md#xero-offline-demo) or [prepare a XeroTrust capture](CATEGORIES.md). USD books with sufficient journal and document evidence can use the same import screen. Live Xero access has not been tested.

## Local accounting book

[Tryton and PostgreSQL](tryton_engine/README.md) handle posting for the running app. Use the matched backup procedure for working books. Twenty remains the main interface.

### Legacy standalone export

[Build and check a Python Accounting book](BOOK.md) from a verified CSV snapshot. The optional Beancount check runs in memory. [Engine comparison](benchmarks/RESULTS.md).

## Upstream repositories

[Connector setup, supported paths and limits](CONNECTORS.md). The bridge uses a separate Python 3.13 environment.

## Run the read-only archive locally

Python 3.9+ standard library. From this directory run

```sh
python3 -m unittest tests.test_archive -v
python3 archive.py examples/journal.csv examples/controls.json --view data/review.html
```

Pick a new HTML filename for each export. Import prints a snapshot ID. Recover the exact original inputs, including rejected ones, with

```sh
python3 recover.py data/archive.sqlite SNAPSHOT_ID data/recovered
```

Use a new output directory. Recovered files are untrusted originals. Avoid opening unknown CSV files in spreadsheet apps that evaluate formulas.

## Supported inputs

Use synthetic data only. See [journal.csv](examples/journal.csv) and [controls.json](examples/controls.json). Each CSV row is a posting, amounts in unsigned decimal USD with at most two decimal places. Rows with the same transaction ID must agree on date, type and reference. One side must be positive and the other zero or empty. The optional `--adapter grouped-v1` accepts the exact fixture layout in test_grouped_memo, with four preamble rows, a fixed header, ID group markers and US dates. It is experimental, not a general QuickBooks importer.

For payment journals include structured document and allocation evidence as in the example controls. Older snapshots can still be viewed. Book creation requires evidence for payments.

Provide counts and signed account movements (debits minus credits, including zero-net active accounts) from a separate source report covering the same company and dates. The software cannot establish independence or detect every offsetting omission. These are period movements, not closing balances.

The database, recovered originals and generated HTML contain plaintext financial fields. Keep under a private directory outside file syncing and version control. The local ledger has no authentication, database encryption or multiuser isolation. Optional [invoice delivery](WORKSPACE.md#email-payments-and-reminders) connects to Gmail and Stripe when configured. Do not host the files publicly or use as your only backup.

[Architecture and acceptance criteria](ARCHITECTURE.md)

[Workflows after import](migration_tools/README.md) covers related records, product CSVs, quantity conversion, warehouse counts and payment suggestions.

## Automatic migration tests

[Local checks, generated reports, schedules and failure replay](migration_quality/README.md)
