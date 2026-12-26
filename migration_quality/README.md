# OwnBook manual migration checks

These checks belong to the development checkout. They use generated USD books, temporary databases and local test servers. They do not monitor or import a customer's books.

## Posting parity

[The shared scenario](test_posting_parity.py) creates one service invoice and one partial receipt. It compares local commands to restored QuickBooks and Xero files, checks both allocation endpoints, retries the receipt and compares the native view payloads and reports. Its expected amounts are fixed independently of either importer. Run it with the development environment from the repository root.

```sh
OWNBOOK_ENGINE=sqlite .venv/bin/python -B -m unittest migration_quality.test_posting_parity
.venv/bin/python -B benchmarks/isolated_tryton.py -m unittest migration_quality.test_posting_parity tryton_engine.test_commit
```

Discovery includes the first check. The daily PostgreSQL task includes the second when the test tools are installed. See [book ownership and recovery](../ARCHITECTURE.md).

## Shared dependencies

The change detector watches the first-party host, desktop packaging, workspace registry, UI sources, shared theme and engine policy. It skips installed dependencies, generated SDK state, build outputs and local data. The regression suite includes [desktop assembly checks](../desktop/README.md). Discovery runs [workspace contract checks](../tests/test_shared_workspace.py) with the migration tests. The browser module tests require Node and the web build dependencies. They also run during every web build. Full Chrome checks use a separate [sample workspace](../benchmarks/README.md).

## Automatic runs on this Mac

Install with `.venv/bin/python -B -m migration_quality.install` from the project root. The per-user LaunchAgent is named `dev.ownbook.migration-quality`. It starts at login and checks source fingerprints every five minutes while logged in. Multiple edits in an interval share one run. One job holds the lock at a time. An edit during a run is picked up on a subsequent check.

- On first launch or after watched code changes, run unittest discovery and one full rotation of every paired export scenario in [the case registry](../tests/generated_companies.py).
- Daily after 03:00 local time, run discovery, 64 full rotations with a fresh seed and the isolated PostgreSQL suite when the local PostgreSQL test tools are installed. The next interval after wake catches up.
- Each pair represents a QuickBooks company and an equivalent Xero organisation. Each run checks the seed, pair count and expected restore and rejection counts for each provider. The runner records skipped tests separately and fails an empty or entirely skipped suite. New failures are saved in `pending.json` as they occur. The check retains earlier failures until replay and the new batch finish.
- Generated companies have a time budget of two seconds per pair with a one-hour minimum for the batch. A timeout fails the step, records its log in `failures.log` and allows independent checks to continue.
- The job watches Python source and fixtures, importer packages, web source and benchmarks. It ignores working databases, user files, output and dependencies. See `runner.WATCH` for the paths. Run the checks manually after changing dependencies.

Read the latest result (`output/migration-quality/latest.json`) and the daily result (`output/migration-quality/daily.json`) after the first daily run. Logs live alongside them. Failures return a nonzero exit status and request a local macOS notification. Notifications depend on Mac permissions. Read `agent.log` for launch errors. Use the replay command in `failures.log` to reproduce a failed generated case. An unchanged failure stays visible until the next run. Code fixes require review.

## Run manually

```sh
.venv/bin/python -B -m unittest discover
.venv/bin/python -B -m migration_quality.campaign --seed 681000
.venv/bin/python -B -m migration_quality.runner --force daily
.venv/bin/python -B benchmarks/isolated_tryton.py -m unittest preservation.test_import_audit preservation.test_manual_integrity preservation.test_migration_checks preservation.test_connected_evidence preservation.test_evidence preservation.test_financial_columns preservation.test_connections tryton_engine.test_commit tests.test_workflows.ExtendedWorkflows.test_corrections_keep_bank_identity_and_description preservation.test_report_fields.ReportFields.test_nested_review_reconciliation_and_portable_restore
PYTHONPATH=. .venv/bin/python -B benchmarks/check_manual_coverage.py
```

The browser check is an on-demand headless Chrome test. It needs the existing web dependencies. The native tests use a disposable cluster created by the project helper. Do not point them at a workspace server.

Check the local job with `launchctl print gui/$(id -u)/dev.ownbook.migration-quality`. To stop it for this login after a run, use `launchctl bootout gui/$(id -u)/dev.ownbook.migration-quality`. To keep it disabled across logins, use `launchctl disable gui/$(id -u)/dev.ownbook.migration-quality`. To resume, use `launchctl enable gui/$(id -u)/dev.ownbook.migration-quality` and rerun the installer.

## Coverage

- The paired clean case also checks expenses and direct sales. The journal includes cash activity separate from invoice collections and unpaid bills. [Destination tests](../preservation/test_import_destinations.py) check the native view types, amount and field links after restore. [Browser instructions](../benchmarks/README.md#reopen-a-book-created-by-the-importer) cover new workspace creation and payment retries.

[Connection tests](../preservation/test_connections.py) cover invoice and bill payments after portable restore, idempotent retries, rollback on overpayment or a different party, alternative ID headings, original Xero journal payment IDs, bank journal numbers with zero padding, same-name customer and vendor payments, wrong contacts, allocation references, statement lines, split payments, row corrections and linked field preservation. A row with a payment and an invoice reference must agree with the actual allocation. The recurring suite challenges these links even when all financial totals are unchanged.

[Financial evidence](../preservation/test_financial_columns.py) checks approval, posting, payments, amounts, dates, journal and bank sides, trial totals, Xero organisation IDs and customer names. The clean evidence scenario restores both formats with padded text, alternate headings, day-first dates and matching financial controls.

- `test_report_contract.py` compares CSV, workbook and ZIP source cells with the restored report viewer using separate readers. It covers accounts, customers, vendors, contacts, items, journals, trial balances, general ledger, open invoices, unpaid bills, invoice and bill exports, applications, allocations, bank reconciliation and extra reports. Add an example when adding a report family.
- `preservation/test_import_audit.py` exercises the eight audit findings, checks original uploads byte for byte, reopens restored books and simulates post-import damage.
- `tests/generated_companies.py` builds paired exports with different names, Unicode, dates, due terms, order, custom text, cash receipts, invoice amounts, expenses and outstanding balances. Expected amounts and identities come from the input model. A crash or unexpected validation reason fails the case. Conflicting report labels, blank worksheets or CSVs, broken CSV quotes, damaged UTF-8 with a byte order mark, missing trials, one-cent differences, impossible dates, duplicates, malformed numbers and broken allocations are negative cases.
- `preservation/test_connected_evidence.py` covers conflicting references, line extensions and discounts, balanced tax misclassifications, contact names, product collisions and prices, statement history and preservation of document IDs. The shuffled company combines these features and permutes the files and rows. Its checks compare each payment, product price, source ID and clearing date against the generated company after portable restore. Replay one case with `.venv/bin/python -B -m migration_quality.campaign --seed 981248 --pairs 1 --provider xero --fault clean_shuffled`.
- The paired clean_bundle case wraps a ZIP of reports in a second ZIP under Bills and invoices with day-first report dates, compact date controls, quoted UTF-8 fields, and rotating separators and line endings. Reopening must reproduce the same amounts and relationships. Paired failure cases cover cash-basis timestamps, conflicting statement currencies, dates outside the reporting period and nested currency mismatches. [Review checks](../preservation/test_report_fields.py) cover row identity and reconciliation after restoring nested uploads. [Bank corrections](../tests/test_workflows.py) check that voiding or reversing a posting cannot erase its bank statement identity.
- The paired clean_header_change case saves an earlier report layout, imports a newer export without the second heading, then verifies every private routing code on its invoice after ZIP restore and reopening.
- [Evidence tests](../preservation/test_evidence.py) damage each generated report in turn. They check owner and currency conflicts, missing and duplicated headings, unlabelled and extra cells, and edits to a reopened book. [Mutations](../tests/mutations.py) add separate faults and a mixed case across files. Exercise faults separately as well, since one early rejection can mask later errors. New cases in the shared rotation automatically increase both run sizes.
- `test_runner.py` checks changes, overnight catch-up, failure alerts and replay. The full project suite covers additional scenarios such as credits, report revisions, fields, substitutions and mapping.

A passing campaign covers the tested inputs. No finite set of generated files covers every historical or regional provider layout. Source-only fields remain in the archive. Inspect the import review for which records are usable. Older captures retain their original parser contract. Reimport original files as a separate capture to apply the new checks. Never silently rewrite an existing book.

---

[OwnBook](https://ownbook1.vercel.app/) · [Check import balances](https://ownbook1.vercel.app/docs/migration/verification) · [Report a problem](https://ownbook1.vercel.app/#report)
