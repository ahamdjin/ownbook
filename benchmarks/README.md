# Accounting engine comparison

[Findings and limitations](RESULTS.md) · [Pinned commits](engines.lock) · [Measurements](results/)

The harness lives outside all engine repositories. Use only synthetic USD data. The test books and virtual environments stay under this directory in ignored folders. No credentials, live connections, production application changes or source patches are needed.

## Shared workspace checks

[Business switching](check_business_switch.mjs) takes a single-use launcher URL on stdin. Use a disposable registry with Northstar Studio and New studio QA and the scratch book service on 18317. Keep the sidebar expanded. [Two-tab checks](workspace_tabs.mjs) keep both tabs in one Chrome profile and check that the sidebar and dashboard show the same company, with the expected origin and balances after swaps, concurrent opens and reloads. The test requires both workspace services and checks for a missing CRM directory even when the dashboard still shows cached figures.

After building the web client, run `.venv/bin/python -B benchmarks/check_accounting_ui.py` on three disposable books. It checks the seven create forms, totals, workspace isolation, two Chrome tabs swapping books and reloading with distinct transaction lists, the open picker during workspace creation and renaming, retrying an interrupted open by the saved book ID, matching a browser redirect to its workspace registration, Escape during a pending switch and after a failed open, account columns and report dates after a shortcut or delayed response. [App menu](check_app_menu.mjs) visits the registered destinations. [Workflow pages](check_workflow_pages.mjs) checks the compact invoice editor, payments, Alpha placement and custom-field defaults for each sales and payment workflow. [Document workspace](check_document_workspace.mjs) checks the customer row, payment and document tools.

[Documents](check_documents.py) checks invoice and bill edits, signed list totals, print previews and settlement. [Fields](check_fields.py) checks CRM values, export and PDF visibility. Run both with the local Python environment and disposable books. [Quick actions](check_quick_actions.mjs) checks all seven menu destinations against the running host.

The layout, theme, accounting interaction and settings navigation checks use the installed host by default. Set `OWNBOOK_TEST_SOURCE=1` to intercept the public route script in the disposable browser with the output of `twenty/compose --print-routes`. This checks the current route adapters without changing the running container. It does not rebuild installed host components. Build the web client first and use a sample workspace. The [component map](../web/shared/README.md) lists the isolated checks.

## Disposable Tryton storage

A temporary SQLite folder alone leaves PostgreSQL databases behind. On macOS, run `sh benchmarks/test_postgres.sh` once from the project root to build the checksum-pinned PostgreSQL 16 test tools locally. The existing Tryton interpreter must be installed. Run engine tests through the wrapper below.

```sh
.venv/bin/python -B benchmarks/isolated_tryton.py -m unittest -v tryton_engine.test_cluster tryton_engine.test_commit qbo_files.test_controls qbo_files.test_files xero_files.test_files tests.test_xero_migration tests.test_saved_uploads
```

[The wrapper](isolated_tryton.py) creates a private loopback server, credentials, template and pending markers in a temporary directory. It stops the server and removes that directory on normal completion or a test exception. The import-book, QuickBooks file and Tryton browser round-trip runners start the wrapper automatically. The full Twenty tests still require the CRM service. The standalone round trip exercises only the accounting screens. Do not point disposable tests at the working company cluster on port 15488.

## QuickBooks file import in Twenty

Run `OWNBOOK_ENGINE=tryton .venv/bin/python -B benchmarks/check_quickbooks_files.py` after building web. [The browser test](check_quickbooks_files.mjs) uses a temporary accounting service, uploads synthetic reports without payment links, matches an invoice, verifies the book, checks for the workspace action and compares the original download with the upload. It then saves and verifies a simulated QuickBooks API backup through the same interface. See [file import](../qbo_files/README.md).

## QuickBooks browser check

From the project root, run `(cd web && npm run build)` and then `.venv/bin/python -B benchmarks/check_qbo_workflow.py`. For screenshots, both ZIPs and the comparison results, supply `--evidence` followed by a new folder path. The harness uses the installed Playwright CLI and browser, the built accounting pages and temporary local storage. It injects a synthetic QuickBooks company at the provider boundary. It never uses a real Intuit connection or provisions a Twenty CRM workspace.

The browser saves an archive before creating any books. A second local installation restores the ZIP using its separately saved ID and verifies the opening, closing and aging reports. It creates a working book, reopens it, settles one invoice and one bill, reopens again, then restores the original ZIP a second time. The check compares all captured file bytes, document balances, payment links, ledger counts and custom fields. The source includes two deliberately unverified record types. A passing result covers this synthetic workflow only.

## Reproduce on macOS

From the OwnBook root, initialize the pinned Git submodules on a fresh checkout. The supplied local checkouts are already initialized. Git, uv, a C compiler and the macOS command line tools are required. Beancount’s Python encryption tests also use GnuPG. This machine has a test-only copy in work/gpg-tools/env/bin. The suite can also find gpg in /opt/homebrew/bin or /usr/local/bin.

```sh
cd benchmarks
sh check-sources.sh
sh setup.sh
sh suites.sh
sh probes.sh
.envs/python-accounting/bin/python -B recovery.py
tag="trial-$(date +%Y%m%d-%H%M%S)"
sh duplicates.sh "$tag-duplicate"
.envs/python-accounting/bin/python -B repeat.py "$tag-short"
for engine in python-accounting django-ledger beancount
do
  sh launch.sh "$engine" 100000 "$tag-$engine"
done
.envs/beancount/bin/python -B verify.py "$tag"
sh check-sources.sh
```

The example runs the engines serially for cleaner timing. The original large runs overlapped. Use a new tag for each run. Recheck the original stored books with `.envs/beancount/bin/python -B verify.py`. Do not run Python with optimization enabled because the checks use assertions.

- **setup.sh** builds Beancount’s native extension from an archived copy. The SQLite tests import the two other checkouts with bytecode generation off. Python Accounting’s MySQL and PostgreSQL drivers are omitted. Package versions in the text files include test dependencies.
- **suites.sh** runs upstream Python tests from fresh exports. It writes logs under work/. Beancount’s compiled parser is copied only to the disposable test export. Its separate Meson C tests are outside this run.
- **bench.py** generates the same ten-entry cycle across five calendar years. The output stores signed annual movements in cents, ordered by bank, receivables, service revenue, supplies, payables and sales tax. File sizes include cache files. Fresh imports, schema creation, account creation and comparison with expected postings are excluded from posting time.
- **verify.py** independently reopens completed 100,000-entry books using read-only SQL and uncached Beancount parsing. It checks database integrity, foreign keys, per-entry balance, 60 months, six accounts and sorted posting hashes including labels. It keeps raw hashes and separately checks one documented tax account capitalization change. It needs the generated books under work/.
- **probes.sh** exercises separate December 2026 invoice scenarios. They assume the test reporting period is open. **duplicates.sh** adds a repeated transaction to a ten-entry batch. **recovery.py** deliberately exits its own worker after 1,000 of 2,000 entries. These scripts use isolated synthetic books.
- **repeat.py** rotates engine order for three 2,000-entry runs per engine. Each run starts with an empty book. The workload uses 127 labels and no individual customer records.

## Guided import in Twenty

Run `OWNBOOK_ENGINE=tryton .venv/bin/python -B benchmarks/check_quickbooks_files.py` with the web bundle built and local Twenty running. The browser uses disposable books and a simulated provider. It submits an incomplete export, adds the missing report, matches a payment, verifies balances, compares downloaded originals byte for byte, checks an API backup, rejects an incorrect recovery ID, restores with the correct one, searches saved imports and inspects records. It also downloads and imports a separate ID file, rejects a malformed file, blocks a one-cent discrepancy in a combined import and replaces the incorrect report. It stops before submitting workspace creation. Use `check_import_book.py` to exercise creation and reload.

### Reopen a book created by the importer

After building the web client, these commands run the accounting screens in Chrome with disposable PostgreSQL databases. They use enriched local fixtures and exclude the host CRM. No provider login is required.

```sh
.venv/bin/python -B benchmarks/check_import_book.py --manual --accounting-only --destinations --settle
.venv/bin/python -B benchmarks/check_import_book.py --xero-files --accounting-only --destinations --settle
```

The checks compare invoices, bills and transactions after reload with [explicit source expectations](../preservation/test_import_destinations.py), including customer and supplier links, payment allocations, product IDs, text values, tracking options and native view types. Both settlement retries must preserve the expected account movements and profit.

[check_import_book.py](check_import_book.py) uses the actual Twenty interface with an isolated local accounting registry. It submits the creation dialog, reloads, matches the original import, checks the Tryton ledger and confirms the first book is unchanged. It does not provision a new Twenty installation. The temporary registry and the test PostgreSQL cluster expire after the test. Use only synthetic data.

```sh
export OWNBOOK_ENGINE=tryton
.venv/bin/python -B benchmarks/check_import_book.py --manual
.venv/bin/python -B benchmarks/check_import_book.py --zip output/xero-offline/xero-demo.zip --id-file output/xero-offline/capture-id.txt
```

Add `--settle` to either offline command to settle an open invoice and bill through the local API. It retries each request, reopens the book, checks for zero remaining balances and requires exactly two additional posted moves. The sample must have both kinds of open document.

The optional `--sandbox` mode reads the configured Intuit sandbox through the local Keychain connection. It requires a synthetic company and may refresh its sandbox token. It refuses production credentials.

## QuickBooks backup and recovery in Twenty

Run from the OwnBook root on the configured Mac with the web bundle built, the local Twenty server running the current adapter, and Chrome installed. These checks use a synthetic company. They do not connect to Intuit. The first two commands require a new evidence folder and a fresh QA registry respectively.

```sh
.venv/bin/python -B benchmarks/check_qbo_workflow.py --evidence output/qbo-preservation/workflow/round-trip
.venv/bin/python -B benchmarks/check_qbo_twenty.py provision
.venv/bin/python -B benchmarks/check_qbo_twenty.py settle
.venv/bin/python -B benchmarks/check_qbo_twenty.py reopen
```

The first command records a standalone capture and restore. The second opens the real local Twenty sidebar with the accounting requests routed to a private test service. It verifies the test book name before restoring the ZIP. Normal provisioning briefly pauses the primary worker. The QA registry under `data/qa-qbo-twenty` and its separate Compose volumes persist between runs. The main ledger stays separate. Use `inspect` to compare local entries and accounts with the test workspace's GraphQL views.

The settlement check searches by an imported line field and records two local payments. It skips already settled records on retries. The reopen check stops and starts only the QA business, downloads source files through the browser, restores the same ZIP and checks for extra postings. It compares the original capture bytes, document hashes, offline pages and internal links. Evidence is under `output/qbo-preservation/workflow/connected`. Source categories listed as unavailable still need review.

Run `node benchmarks/check_download_frames.mjs` to check the local adapter in Chrome with intercepted requests. It exercises allowed pages and unrelated frames, including reused frames. After provisioning, `.venv/bin/python -B benchmarks/check_qbo_twenty.py export` verifies the ZIP from the primary Twenty interface against the original test capture without starting the secondary business.

## Workspace settings checks

Run from the project root. Use the local synthetic workspace. The browser check consumes a single-use sign-in URL through standard input. Keep that URL private.

```sh
node --test twenty/settings/navigation.test.mjs
(cd web && npm run build)
.venv/bin/python -B benchmarks/check_settings.py
.venv/bin/python -B benchmarks/check_routes.py
.venv/bin/python -B -c 'from twenty.launch import sign_in_url;print(sign_in_url())' | node benchmarks/check_settings_navigation.mjs
```

[The browser check](check_settings_navigation.mjs) visits registered settings, checks the old link and invoice shortcuts, exercises history and opens the OpenRouter form without saving credentials. Use check_fields.py, check_delivery.py and check_documents.py for synthetic write and PDF coverage.

## Workspace theme check

Run with the same one-use login pipe as the Settings check, substituting `node benchmarks/check_workspace_theme.mjs`. This compares the host and embedded theme tokens, exercises both modes in an isolated browser, checks dashboard sizes and opens the invoice dropdown. Set SHOTS=1 for local screenshots. The default layout and synthetic sample data are expected.

## Transaction views

Run on the configured sample book from the project root after building the frontend.

```sh
.venv/bin/python -B -c 'from twenty.launch import sign_in_url;print(sign_in_url())' | node benchmarks/check_transaction_views.mjs
```

[The browser check](check_transaction_views.mjs) combines filters, checks partial balances, changes summary and column visibility, paginates, reloads and opens the native saved view and the three imported-record pages. [accounting_link.mjs](accounting_link.mjs) expands native Twenty folders as needed. Preferences are saved only in the temporary browser context.

## Native accounting tables

Run these checks from the project root with the Northstar sample running. Each browser gets its own one-time sign-in. The suite covers live list behavior, filtered totals, selection, both themes, the import screen, and normally empty lists with browser-only samples.

```sh
(
  set -e
  run_ownbook_list_check() {
    .venv/bin/python -B -c 'from twenty.launch import sign_in_url;print(sign_in_url())' | node "benchmarks/$1.mjs"
  }
  run_ownbook_list_check check_accounting_interactions
  run_ownbook_list_check check_accounting_filters
  run_ownbook_list_check check_bank_actions
  node benchmarks/check_ownbook_layout.mjs
  run_ownbook_list_check check_accounting_columns
  ACCOUNTING_SAMPLES=1 run_ownbook_list_check check_accounting_columns
)
```

The [older list check](check_native_lists.mjs) targets a previous sidebar and its 14 destinations. The [route check](check_routes.py) covers previous bookmarks and invoice export. The standalone transaction controls have separate coverage.

## Invoice and bill workspace

- Run `.venv/bin/python -B benchmarks/check_document_writes.py` with the local Twenty host running and the web bundle built. It uses a temporary sample book for draft, post and correction checks.
- Supply the local single-use sign-in URL over stdin to `node benchmarks/check_document_workspace.mjs` for the Northstar sample. It checks the record panel, payment form, CSV selection, PDF, duplicate and bill bookmark without sending messages or posting transactions.

[check_migration_tools.py](check_migration_tools.py) exercises the catalog, counts, partial billing, connections and payment allocation in a disposable book.

## End-to-end migration checks

Run from the project root with Twenty and Tryton running locally. Use only test companies. [check_import_book.py](check_import_book.py) gives Chrome a disposable accounting registry. [check_import_book.mjs](check_import_book.mjs) uploads through the Twenty UI and retrieves each original through the local API. The runner checks a clean restore of the downloaded ZIP with the separate receipt ID after the server stops. It compares entry counts, source lines, debit and credit totals and unpaid balances. The original book must remain empty. The optional settlement test requires an open invoice, open bill and bank account. It submits each local payment twice with the same request ID and checks the two resulting entries.

```sh
export OWNBOOK_ENGINE=tryton
.venv/bin/python -B benchmarks/check_import_book.py --manual --settle
.venv/bin/python -B benchmarks/check_import_book.py --xero-files --settle
.venv/bin/python -B benchmarks/check_import_book.py --xero-connected-demo --settle
.venv/bin/python -B benchmarks/check_import_book.py --zip output/xero-offline/xero-demo.zip --id-file output/xero-offline/capture-id.txt --settle
```

The first two use generated layouts. The third uses the installed XeroTrust and pyxero clients against [simulated HTTP responses](../tests/xero_transport.py). It checks the tenant, all 23 endpoint requests, invoice pages, journal offsets and a supplemental Trial Balance. No external credentials or live Xero access are used. The last uses a synthetic backup. With a dedicated Intuit sandbox configured, --sandbox reads its 2026 data. With a saved sandbox ZIP and separate ID, --check-open adds reconstructed receivable and payable CSVs. These checks do not establish compatibility with the vendor's own Excel output.

### Storage failure and recovery

Add `--low-space` to an offline import case to return zero available database bytes on its first verification. The browser must show a warning, prevent creation, and download the original backup before retrying. The independent restore reads that pre-retry download. For the six-report case use `--reuse-uploads` with this flag so the first verification tests the storage failure.

The default run requires Twenty. To diagnose an unavailable CRM service, add `--accounting-only`. This explicitly opens the accounting application on its own temporary port. It skips shell navigation and never provisions a Twenty workspace. Separate results for the two modes. Neither diagnostic flag is accepted with live sandbox access.

### Untouched test-company files

For a full manual run, list the original export ZIP, Account List, Open Invoices and Unpaid Bills in that order. Run `check_import_book.py --exports <manifest> --settle` with the project interpreter. Add `--staged` to save the ZIP first and follow the missing report prompts. Both runs require a disconnected QuickBooks connector and use disposable storage.

[check_export_parity.py](check_export_parity.py) takes `--exports <manifest> --zip <separate-sandbox-backup> --id-file <recovery-id-file>`. It computes the file-only results first, closes that database, then opens the saved reference independently. Counters preserve repeated postings and document multiplicity. Only synthetic sandbox data is allowed.

Use `--sandbox --save-sandbox <new-private-directory>` to keep the verified UI download and check.json from a sandbox run. Keep this directory outside source control. The capture field in check.json is the recovery ID. Store that string in a separate ID file.

For a combined test use `--zip <download.zip> --id-file <id.txt> --vendor-reports <controls.json> --settle`. Supply the original exported ZIP, Account List, Open Invoices and Unpaid Bills in the manifest below. The runner checks the sandbox ID, company, dates and file hashes. It saves the manual import before reusing it on the connected backup, verifies the six reports, independently restores the manual originals and compares the connected book to the downloaded archive. A files-only posting block is logged separately. Use `--exports` to require files alone to create a working book.

Use --exports path/to/controls.json with the same command. Save the manifest next to the exported files in private local storage. Only explicitly listed files are read. Compute each digest using shasum -a 256. Enter independent control values from the source and keep the original filenames, ZIP and spreadsheets intact. The following is an illustrative shape. Replace the placeholder and values. Set companyType to sandbox for Intuit sandbox files. For QuickBooks Online files the default is production. This option identifies the company locally and does not contact the provider. Xero uses provider xero, organisation name under company and a stable companyId. A file test that requires manual payment allocation needs an allocation file or separate interactive review.

```json
{
  "testCompany": true,
  "provider": "quickbooks",
  "details": {
    "company": "Test company",
    "companyId": "123456",
    "companyType": "sandbox",
    "from": "2026-01-01",
    "through": "2026-12-31"
  },
  "sha256": {
    "Export.zip": "replace with SHA-256",
    "Account List.xlsx": "replace with SHA-256"
  },
  "expected": {
    "journals": 6,
    "source_lines": 13,
    "debits_usd": "24200.00",
    "credits_usd": "24200.00",
    "open_invoices_usd": "3850.00",
    "open_bills_usd": "950.00"
  }
}
```

### Sandbox comparison with six reports

Run the following against the saved local test-company ZIP and its independent capture ID. The harness reads the original Journal, General Ledger, Account List and Trial Balance response cells. It reconstructs Open Invoices and Unpaid Bills from the saved API records. The six CSV files exercise the combined upload workflow only. They cannot prove the format of an untouched Excel download.

```sh
OWNBOOK_ENGINE=tryton .venv/bin/python -B benchmarks/check_import_book.py \
  --zip data/migration-acceptance/qa-sandbox.zip \
  --id-file data/migration-acceptance/qa-id.txt --check-reports --settle
```

The browser must show the applicable matched report names. After download, the harness compares the recovered source with the browser-created book by entry ID and date, individual document total and balance, and account movement. These checks run before the two local settlements.

### Reuse and correction tests in Twenty

Add `--reuse-uploads` to either the `--check-reports` sandbox ZIP command or the `--xero-connected-demo` command. The browser first saves the files manually and then selects the saved set under **File source** on the connected backup. The second request must send no file contents. Verification, byte comparisons, independent restore and optional local payment retries still run.

Without `--reuse-uploads`, the six-report sandbox test deliberately changes an invoice reference in a disposable copy of the reconstructed journal. The UI must show an error and withhold creation. The browser then replaces the journal with the correct reports and continues through verification. These checks do not use original vendor Excel downloads.

Run `node benchmarks/check_onboarding.mjs` against the local sample workspace to verify [guided setup](../twenty/onboarding/README.md).

### Accounting list amounts

Run `check_accounting_columns.mjs` against the local Northstar Studio sample with a one-use login URL on stdin. It checks the native headers, Options menus, amount signs and rendered colors. Run it a second time with `ACCOUNTING_SAMPLES=1` to exercise the eight normally empty lists. [accounting_samples.mjs](accounting_samples.mjs) fills empty list responses inside the disposable browser only. It never posts the sample rows to the book.

### Accounting interactions

Run [check_accounting_interactions.mjs](check_accounting_interactions.mjs) with the Northstar sample running. It uses temporary browser responses for the 160-row test and the missing-row check. No views or records are saved.

```sh
.venv/bin/python -B -c 'from twenty.launch import sign_in_url; print(sign_in_url())' | node benchmarks/check_accounting_interactions.mjs
```

---

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs) · [Report a problem](https://ownbook1.vercel.app/#report)
