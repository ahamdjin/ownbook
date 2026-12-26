# Import data

**Getting started → Import your data** offers two shortcuts to Settings → Import data. The contacts shortcut places the workspace spreadsheets first. The old /accounting/import-data route supports bookmarks. **View imported records** returns to the native table with its saved filters. **Import & review** returns to the importer.

The [start screen](start/README.md) lists available methods and recent captures. Choose a saved capture to resume review or use **View all** to search. The [connected importer](connection/README.md) and manual file importer both save a backup before showing the next action. [Restore](restore/README.md) checks a previously downloaded ZIP against its capture ID. Products and services is a separate CSV preview for the open book.

The parent coordinates the selected capture, review requests and workspace actions. Its reviewSaved function refreshes the catalog and opens the saved ID for manual files, supplements, ZIP restores, attachment recovery and connected backups. A delayed initial response cannot replace the newer catalog. It shows blocking steps and coverage warnings before creation. **Records, reports and detailed checks** expands the original data, recovery tools and review panels. The standalone backup library shares the same forms and review, without workspace creation. [Preservation components](../../preservation/README.md) display coverage and unresolved items.

## Interaction and checks

The [parent page](index.tsx) keeps the company, period and backup ID next to the verification result. When a different backup already has a workspace, keep opening that workspace and creating a separate copy together. The ZIP and ID file are a pair for recovery.

The design uses Twenty controls. The source list follows [Carbon structured lists](https://carbondesignsystem.com/components/structured-list/usage/). File steps follow [Cloudscape multi-page creation](https://cloudscape.design/patterns/resource-management/create/multi-page-create/) and the [GOV.UK check answers pattern](https://design-system.service.gov.uk/patterns/check-answers/) for revising selections without entering details again.

With Twenty running, run `.venv/bin/python -B benchmarks/check_quickbooks_files.py` from the project root. It exercises source selection, editing, recovery, saved filters and workspace handoff in a disposable book. Run `.venv/bin/python -B benchmarks/check_import_book.py --xero-files --settle` for the offline Xero workflow.

## Modules

- [Choose a source or resume an import](start/README.md)
- [Manual files, payment matching and review](manual/README.md)
- [QuickBooks export guide](quickbooks/README.md)
- [Xero files, connected imports and trial balance checks](xero/README.md)
- [Connected QuickBooks backups](connection/README.md)
- [Restore a backup](restore/README.md)
- [Aging](aging/README.md)
- [Categories](categories/README.md)
- [Files](files/README.md)
- [Records](records/README.md)
- [Transactions](transactions/README.md)

- [Product and service CSV import](catalog/README.md)

A saved capture with missing required ledger inputs shows **Incomplete**. The review reads verificationBlocker from the catalog, keeps the backup download accessible and withholds the verification action. The converter rechecks the same inputs even if a caller bypasses the UI.

---

[OwnBook](https://ownbook1.vercel.app/) · [Import help](https://ownbook1.vercel.app/docs/migration/troubleshooting) · [Report a problem](https://ownbook1.vercel.app/#report)
