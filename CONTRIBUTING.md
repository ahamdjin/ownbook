# Contributing to OwnBook

## Before you start

Reports and suggestions are welcome. Include the revision, steps, expected outcome and actual result using synthetic data. Follow the [private reporting instructions](SECURITY.md) for security concerns.

The [OwnBook license](LICENSE) grants usage rights. Obtain separate written authorization from the rights holders before modifying covered code or submitting a patch. This guide describes the workflow for authorized contributors. Follow the [third-party terms](THIRD_PARTY_NOTICES.md) for other components. Submit only material you have the right to contribute and document its origin and terms.

Use a focused branch, add regression coverage, run the relevant checks below and describe what you verified in the pull request. Never stage company files, credentials, browser profiles, generated installers or separately licensed conversion code.

Start with the [workspace boundaries](WORKSPACE.md) and [project decisions](project-memory.md). Keep changes in OwnBook. The dependencies under `upstream/` have their own contribution processes.

## Where a change belongs

| If you are changing | Start here |
| --- | --- |
| Pages, controls, colors, actions or navigation | [Shared behavior and page checklist](web/shared/README.md) |
| Tab placement, workflow destinations or allowed document actions | [Workspace registry](twenty/workspace.json) and [workspace tests](test_shared_workspace.py) |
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

Give each page and settings folder a README and link it from its parent guide. [Workspace tests](test_shared_workspace.py) check that readers can reach the guides and that controls use shared components.

## Changing a shared import rule

1. Reproduce the same business case with synthetic QuickBooks and Xero exports. Include a valid example and one with a single inconsistent value.
2. Keep the provider's field layout in its reader. Put shared interpretation in the owner above. Use the same intake function for initial upload, review corrections and replay.
3. Preserve original uploads and identifiers. If a new interpretation changes saved receipts, keep the previous behavior for their stored version.
4. Check the review result, backup restore and reopened records. A balanced trial balance alone cannot prove a payment went to the right invoice. Add a case to [connection tests](preservation/test_connections.py) or a focused neighboring test. Add repeatable variations to [the generator](preservation/mutations.py).
5. Run the [local checks](migration_quality/README.md#run-manually) and review any outstanding failures. Use the isolated database harness for native posting tests. Report what the tests covered separately from any live or packaged build verification.
