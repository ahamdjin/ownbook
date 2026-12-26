# Contributing to OwnBook

Our first priority is reliable manual migration from QuickBooks and Xero. A small, reproducible example of a missing payment or an incorrect balance is one of the most useful contributions you can make.

## Start with an issue

Search [existing issues](https://github.com/ahamdjin/ownbook/issues) for the same symptom. Add new evidence to an existing report where possible. Anyone can help reproduce bugs, clarify documentation and suggest improvements.

| What happened | Where to start |
| --- | --- |
| An import changed a value, missed a row or linked the wrong records | [Import problem](https://github.com/ahamdjin/ownbook/issues/new?template=migration.yml) |
| A screen, calculation, setup step or command failed | [Bug report](https://github.com/ahamdjin/ownbook/issues/new?template=bug.yml) |
| A guide is confusing or a workflow could be clearer | [Improvement](https://github.com/ahamdjin/ownbook/issues/new?template=improvement.yml) |
| You suspect a vulnerability or exposure of private data | [Private security reporting](SECURITY.md) |

**Public issues are visible to everyone.** Use synthetic records. For example, an invoice for $100 with a $35 payment should reopen with $65 outstanding. Include the observed balance and the stage where it changed. Never attach real exports, invoices, credentials, customer screenshots, environment files or unredacted logs.

## Choose and coordinate work

Check [good first issues](https://github.com/ahamdjin/ownbook/labels/good%20first%20issue) when available. Comment on the issue with your proposed approach and how you would verify it. Check whether someone else is already working on it. For large changes, agree on a small first step with a maintainer.

### Permission to contribute code

The [OwnBook license](LICENSE) allows use of the unchanged product. GitHub allows viewing and forking public repositories under its terms. A fork, label or issue assignment does not grant permission to modify OwnBook. Obtain separate written authorization from the relevant rights holders before editing covered files, sharing a modified fork or submitting changes. Agree on any required contribution terms and the review channel first. Only submit work you have the right to contribute.

Follow the [third-party terms](THIRD_PARTY_NOTICES.md) for other components. The dependencies under `upstream/` have their own contribution processes. Keep separately licensed conversion code outside Git.

## Prepare an authorized change

1. Follow the [source setup](README.md#source-checkout). Keep the seven upstream checkouts at the recorded revisions. Review the [workspace boundaries](WORKSPACE.md) and [project decisions](project-memory.md).
2. Create a branch from the latest `main` in the approved checkout. Use a descriptive name such as `fix/payment-link-replay`.
3. Reproduce the problem with synthetic data. Add a regression test that fails before your fix. Use the ownership map below to change the shared implementation.
4. Run the checks for the affected areas. Update the relevant guide and keep unrelated changes out of the branch.
5. Review `git diff --cached` for sensitive data and unintended files. Commit with a concise description. Push only to a remote covered by the authorization.

## Verify the change

Keep application regression tests and synthetic books in [tests](tests/README.md). Package-specific tests can live next to their modules. Run checks from the repository root after setup. Build the web assets before application tests.

| Area | Checks |
| --- | --- |
| General regression | `.venv/bin/python -B -m unittest discover` |
| Manual migration | [Paired QuickBooks and Xero checks](migration_quality/README.md#run-manually) and the focused tests for the affected reader |
| Web interface | `(cd web && npm run build)` and the relevant [browser checks](benchmarks/README.md) |
| Workspace extension | `(cd twenty && npm run typecheck && npm run build)` and `.venv/bin/python -B -m unittest tests.test_shared_workspace` |
| Installer contents | `.venv/bin/python -B -m unittest desktop.test_payload` after building the web client |

## Review and merge

Open a pull request against `main` if authorized for public review. Link the issue, explain the cause, list the tests and their results, and call out any skipped checks or remaining risks. Show both the before and after state for visual changes using synthetic data. Include dependency provenance and licensing changes where relevant.

Respond to review comments on the same branch. Rerun affected tests after revisions. Maintainers review the scope, permissions, test results and documentation before deciding whether to merge.

Follow the [code of conduct](CODE_OF_CONDUCT.md) in issues, reviews and discussions.

## Where a change belongs

| If you are changing | Start here |
| --- | --- |
| Pages, controls, colors, actions or navigation | [Shared behavior and page checklist](web/shared/README.md) |
| Tab placement, workflow destinations or allowed document actions | [Workspace registry](twenty/workspace.json) and [workspace tests](tests/test_shared_workspace.py) |
| Document numbers, settlement state or cash movements | [Book operations](operations.py), [native projections](twenty/records.py) and [display rules](web/movement.ts) |
| Transaction actions, payments or corrections | [Action rules](web/shared/transactions.ts), [book checks](operations.py) and [correction writer](workflows.py) |
| Settings shortcuts and related pages | [Settings directory](web/settings/README.md) and [host routes](twenty/accounting-routes.js) |
| An export format specific to one provider | [QuickBooks](qbo_files/README.md) or [Xero](xero_files/README.md) |
| How both providers read, validate or connect imported data | [Manual intake](preservation/intake.py) and the [preservation guide](preservation/README.md) |
| Column aliases, payment roles or supported match options | [Reference fields](preservation/reference_fields.py) |
| Which file or record a correction applies to | [Mapping](preservation/mapping.py) and [record matching](preservation/record_matching.py) |
| Creating and checking a working book | [Import review](import_review.py), [book operations](operations.py) and [engine policy](tryton_engine/README.md) |
| File selection, confirmation and review for either provider | [Manual import UI](web/pages/import-data/manual/README.md) and [parent navigation](web/pages/import-data/README.md) |
| Shared spreadsheet decoding, dates, amount and original text | [File reader](preservation/reader.py) |
| Desktop release files, preview ports and dependency selection | [Shared desktop packaging](desktop/README.md) |
| Automatic regression tests or generated companies | [Migration checks](migration_quality/README.md) |

Give each page and settings folder a README and link it from its parent guide. [Workspace tests](tests/test_shared_workspace.py) check that readers can reach the guides and that controls use shared components.

## Changing a shared import rule

1. Reproduce the same business case with synthetic QuickBooks and Xero exports. Include a valid example and one with a single inconsistent value.
2. Keep the provider's field layout in its reader. Put shared interpretation in the owner above. Use the same intake function for initial upload, review corrections and replay.
3. Preserve original uploads and identifiers. If a new interpretation changes saved receipts, keep the previous behavior for their stored version.
4. Check the review result, backup restore and reopened records. A balanced trial balance alone cannot prove a payment went to the right invoice. Add a case to [connection tests](preservation/test_connections.py) or a focused neighboring test. Add repeatable variations to [the generator](tests/mutations.py).
5. Run the [local checks](migration_quality/README.md#run-manually) and review any outstanding failures. Use the isolated database harness for native posting tests. Report what the tests covered separately from any live or packaged build verification.
