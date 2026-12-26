# OwnBook · QuickBooks conversion

**The repository contains only notices, documentation and the source inventory for this optional package.** The separately authorized local implementation and its tests stay outside Git. The paths below document that installation. A normal checkout runs in core mode without a configuration change. Do not add the upstream checkout, the parser or adapted code to a commit or installer.

To check your installation from the repository root, run `.venv/bin/python -B -c "import migration_extras; print(migration_extras.enabled())"`. A result of `False` is expected in a fresh clone. Enabling the environment flag alone cannot install the optional files.

These optional adapters run locally. Twenty remains the workspace. Tryton writes the new ledger. The original QuickBooks capture remains the source for rechecking a migration.

## Source and rights

FlexigoTech, QuickBooks Migration Odoo 19.0.1.1.16, [pinned source](https://github.com/Flexigotech/flexigo-quickbooks-to-odoo-19-accounting-migration-wiza/tree/d14e56badb40bbebcbcc49dfa31f16719509af14). The full checkout lives under ignored `data/flexigo-qbo`. The [original notice](FLEXIGOTECH-LICENSE) is preserved. The user confirmed reuse permission only. FlexigoTech retains ownership of its code. Keep the notice and the original credits. No permission to redistribute or relicense the source is assumed.

## Optional dependency

[The local integration module](../migration_extras.py) is the only application code that imports this package. With the package present, extras are on by default. Set `OWNBOOK_QBO_EXTRAS=0` before starting the process to disable them. The app also runs when the entire package is absent. This switch changes runtime behavior only. It does not remove files from a build.

- The core handles Online capture, verified restore, journal construction, balance checks, simple untaxed USD drafts, and access to original forms. [Local snapshot tables](../source_snapshots.py) remain readable regardless of the setting.
- The optional package adds new inventory and workforce snapshots, enhanced draft conversion and the Desktop IIF reader. In core-only mode, forms needing those checks stay available for review. Recheck draft eligibility after changing modes.
- Run `.venv/bin/python -B -m unittest tests.test_migration_extras` to exercise the app with provider imports blocked. An installed but broken adapter surfaces its errors rather than silently skipping data.

## Where changes belong

| Area | Implementation | What reaches the user |
| --- | --- | --- |
| Desktop IIF | Unchanged parser (`vendor/qbdt_export_parser.py`) and local wrapper (`desktop.py`) | Command-line list archive with original bytes, review counts and derived files |
| Opening stock | `stock.py` | Dated quantities after comparing the list, valuation report and ledger. No stock movements |
| Estimate and purchase order | `orders.py` and [source_forms.py](../source_forms.py) | Drafts for eligible forms. Checks tax direction, discounts and explicit exchange rates against totals |
| Payment terms | `terms.py` | Terms by QuickBooks ID. Standard days start from the draft date. Complex terms require review |
| Employees and time | `workforce.py` | Read-only employees, contractor references and time entries. Unresolved rows remain visible. No payroll, expense or invoice posting |
| Integration | [Import review](../import_review.py), [working books](../operations.py), [API](../accounting_api.py) | Capture preview, transactional initialization, reopen checks and book-scoped reads |
| Display | [Twenty panels](../web/preservation/) and [offline copy](../preservation/offline.py) | Backup warnings and read-only tables in Sales & expenses |

### Existing components retained

[Local capture](../qbo_backup.py) handles authentication, downloads, retries and raw evidence. [Source categories](../source_categories.py) retain the company's own class and location labels. [Journal reconstruction](../qbo_migration.py), [balance checks](../preservation/balances.py) and [aging checks](../qbo_aging.py) compare financial evidence. Running a second opening-entry writer could count the same balances twice.

### Boundaries

No Odoo database, cloud relay, credential migration, Odoo screens, payroll, statutory tax configuration, historical currency rate table, inventory movement engine or reviewer sign-off was added. No parity claim is implied by a matching component name.

## Audit and tests

[components.tsv](components.tsv) records each tracked upstream file, its Git blob ID and its use. `provenance.py` maps selected upstream functions to their local implementations and checks every source loader. A local implementation covers a related purpose and may have different limits. The upstream checks require the original checkout. Normal runtime does not.

Run from the OwnBook root with the pinned checkout present.

```sh
.venv/bin/python -B -m qbo_conversion.provenance
.venv/bin/python -B -m unittest qbo_conversion.test_desktop qbo_conversion.test_workforce qbo_conversion.test_conversion tests.test_source_forms
```

When reviewing a new upstream version, compare changed files and loaders before updating pins. Keep the parser and license byte-for-byte intact. Make behavior changes in the adapter, then run the complete suite and [sandbox checks](../MIGRATION-STATUS.md).

---

[OwnBook](https://ownbook1.vercel.app/) · [QuickBooks imports](https://ownbook1.vercel.app/docs/migration/quickbooks) · [Report a problem](https://ownbook1.vercel.app/#report)
