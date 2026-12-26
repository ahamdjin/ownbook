# Upstream connector bridge

The three source connector checkouts are unchanged Git submodules. Git tracks their revisions and upstream.lock records the expected commit for each. Keep all integration code in the parent project. Each provider is an independent source into the same SQLite archive. No provider receives another provider's data.

## Local setup

From OwnBook, use Git and uv. The original CSV application still works with the Python standard library. The bridge requires Python 3.13 and the pinned environment.

```sh
git submodule update --init --recursive
uv run --no-project --python 3.13 bootstrap.py
python3 setup_book.py
.venv/bin/python -B connectors.py check
uv pip install --python .venv/bin/python -r app-requirements.txt
(cd web && npm ci && npm run build)
.venv/bin/python -B -m unittest tests.test_archive tests.test_connectors
.venv/bin/python connectors.py list
```

Use .venv/Scripts/python.exe on Windows. The check verifies pinned revisions and tracked source changes, then imports the Python projects. No remote account is accessed by the checks. The Windows binary must separately be compiled from the pinned Desktop checkout.

## Capture commands

Use test companies only. Commands below describe opt-in access. No credentials are bundled. Avoid putting secrets in the source tree. The database and refresh-token files are plaintext and require a private, access-controlled directory.

- [QuickBooks Online migration](QBO.md) uses the dated capture, source Journal and General Ledger reports and linked records. Use the dated command for a verified book.
- QuickBooks Online without dates runs the upstream quickbooks() entity source. Supply QBO_CLIENT_ID, QBO_CLIENT_SECRET and QBO_REFRESH_TOKEN through the process environment. Run `connectors.py qbo REALM_ID` using the environment's Python. Sandbox is the default. Production requires an explicit --production. Token rotation uses a separate file per realm and environment. Each capture starts a new extraction. This path serializes decoded entity records to JSONL, not original HTTP bytes. The optional reports, change feed, payment processor and file download pipelines are not connected.
- Xero runs XeroTrust's export command for one tenant. Use `connectors.py xero TENANT_ID --auth /private/path/auth.json` with existing XeroTrust credentials. Export uses the upstream default endpoints. Missing scopes, including journal access, can block the capture. No separate attachment capture.
- Desktop requires the Windows SDK workflow in [the upstream instructions](https://github.com/teich/qbd-exporter/blob/9e0f29948a122a586a20aec6ec933cf1541a45ba/README.md). Build QuickBooksProbe in Release and create a snapshot outside Git. Run `connectors.py desktop PATH_TO_SNAPSHOT` on Windows. The bridge calls that build's verify command and accepts only full catalog 13 format 2 snapshots with no unavailable entities. Reports are excluded by this upstream profile. Only the command and fixture contract have been tested here.

## Storage and verification

Use `connectors.py --database PATH COMMAND` to override data/archive.sqlite. Use `connectors.py restore CAPTURE_ID NEW_FOLDER` to recover artifacts. An identical package from the same revision reuses its capture ID. Each file is hashed and stored as a BLOB with its relative name and JSONL count. The bridge reads one file into memory at a time. Failed captures are not published. Temporary exports are discarded. Keep original company backups.

Recovery and duplicate capture checks recompute the full inventory ID and validate the payloads before reuse. Dated QBO captures can feed the verified journal and viewer. Supported USD XeroTrust exports can also create local books through [Import data](MIGRATION-STATUS.md#xero-offline-demo). Desktop and entity-only QBO captures remain separate. Live account behavior, large archives, token lifecycle and cross-platform builds remain unverified.

## Desktop IIF lists

Creating a new Desktop IIF capture requires the separately authorized [conversion package](qbo_conversion/README.md). A standard clone can list and restore existing captures.

The list command displays **OwnBook · QuickBooks Desktop IIF** for new and existing IIF captures. The stored provider identifier participates in the capture hash. Leave existing identifiers unchanged. Identical legacy imports reuse the original capture ID after verifying the saved bytes. The list and restore commands work with optional conversion disabled.

Run locally with a synthetic IIF export. Use a separate archive file. The command prints the capture ID for verification and restore.

```sh
.venv/bin/python -B connectors.py --database data/iif.sqlite desktop-iif /path/to/lists.iif
.venv/bin/python -B connectors.py --database data/iif.sqlite restore CAPTURE_ID /path/to/new-directory
```

[OwnBook for QuickBooks Desktop](qbo_conversion/README.md) retains the unencrypted original and indexes accounts, classes, customers, vendors and items. Check review.json for missing names, duplicate names, malformed values and counts by list. Transactions and other unsupported content remain in original.iif. This command creates no working book or ledger entries. The Windows SDK connector is separate.

---

[OwnBook](https://ownbook1.vercel.app/) · [Developer guide](https://ownbook1.vercel.app/docs/developers/introduction) · [Report a problem](https://ownbook1.vercel.app/#report)
