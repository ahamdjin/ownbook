# Local accounting API

OwnBook runs at `http://127.0.0.1:8317/api/v1`. A local script can work with a book without opening the app. Twenty still owns People, Companies, Opportunities, Tasks and Workflows through its native REST and GraphQL APIs on the corresponding workspace port. Write financial records through OwnBook so the ledger, balances and Twenty views stay consistent. Each business has one book.

Use synthetic data on a trusted Mac. The existing local browser application has its own internal endpoints. API keys only control the versioned routes. Keep both services on loopback. This prototype has no multi-user access boundary.

## Manage a book key in Settings

Open [Settings → Book API keys](http://127.0.0.1:8325/settings/book-api-keys) in the intended workspace. Choose **New API key**, name it, select the permission and expiration, then copy the token to private storage before choosing **Done**. The book address appears above the list. The token is returned once. The server stores grants under a digest and the list uses a separate reference. **Revoke** invalidates a key immediately, including keys issued by the CLI. Provisioning stays CLI-only because it spans workspaces.

Key management is a trusted local browser operation. The versioned integration API cannot issue, list or revoke keys. Use Twenty’s **Developers** section for CRM keys. Model provider keys belong under **AI providers** and do not authorize bookkeeping calls.

## Read a book

Run from the project directory with the server running. This example issues a short-lived read key, queries the primary book and revokes the key. It keeps the key out of the terminal output and the curl argument list.

```sh
book=$(cat data/primary-book)
base=http://127.0.0.1:8317/api/v1
token=$(.venv/bin/python -B accounting_api.py "$book" --days 1)
printf 'Authorization: Bearer %s\n' "$token" | curl -fsS -H @- "$base/books/$book/invoices?limit=10"
printf '%s\n' "$token" | .venv/bin/python -B accounting_api.py "$book" --revoke
unset token
```

Use the same Authorization header with `GET /openapi.json` for the interface description. Clients send JSON with `Content-Type: application/json`. Browser-origin requests are rejected. Choose the scope with `--scope`. The default lifetime is 30 days.

| Scope | Access |
| --- | --- |
| `read` | One book, linked CRM lookups, reports, previews, attachments and invoice PDFs |
| `write` | Read plus accounting commands for that book |
| `delivery` | Read plus email, reminder and payment link commands. These can reach real providers when configured. |
| `provision` | Use `setup` as the book argument. List workspaces, inspect local import sources and create workspaces. No existing book contents. |

## Routes

Use the prefix `/books/{book_id}` after the base URL unless specified otherwise. The ID is the 32-character book identifier. With a provision key, `GET /books` returns the IDs and origins. A book key cannot list other workspaces.

| Request | Result |
| --- | --- |
| `GET /` (omit the final slash) | Current book snapshot including company.version, settings, accounts, reports, drafts and delivery revision |
| `GET /resources` | Collections, transaction kinds and supported command names |
| `GET /{resource}?offset=0&limit=50` | data, total and version. Maximum 500 per page |
| `GET /{resource}/{id}` | One record and version. For budgets use YYYY-MM:accountId |
| `GET /reports?start=2026-01-01&end=2026-12-31` | Financial reports for the period |
| `GET /check` | Audit of the saved ledger |
| `GET /invoices/{id}/pdf` | PDF of an invoice with a saved print layout. Uses local headless Chrome internally. |
| `GET /files/{digest}` | Saved attachment bytes |
| `GET /crm/{kind}` | People, companies or opportunities with pagination via cursor |
| `GET /crm/{kind}/{id}/opportunities` | Deals for a person or company |
| `GET /crm/opportunities/{id}` | Opportunity, amount and related IDs |
| `GET /crm/fields` and `GET /fields/{kind}/{id}` | Available field definitions and configured values |
| `POST /preview` | Invoice price with op invoiceQuote, loan schedule with op loan, or bank statement preview |
| `GET /opening-stock` or `GET /opening-stock/{id}` | Opening product snapshot in a newly imported book. The id is the original QuickBooks item ID. Each row includes day, quantity, USD value, asset (source account ID) and account (local account ID). Check receipt.stockAtClose for missing evidence. |
| `GET /source-employees` or `GET /source-employees/{id}` | Read-only QuickBooks employees. The row ID is local to this import. Use sourceId for the QuickBooks ID. Review rows have a reason. |
| `GET /source-time` or `GET /source-time/{id}` | Read-only time entries in a new book, with workerKind and workerId, source project, customer and service IDs and exact seconds for resolved rows. The book's workforceSummary includes missingLinks, incomplete lists and review counts. |
| `GET /source-forms` or `GET /source-forms/{id}` | Imported estimates and purchase orders including saved fields, categories, files, typed links and any review reason |
| `POST /drafts` | Save an unposted transaction with its kind or start from a source form |
| `POST /invoices`, `/bills`, `/receipts`, `/bill-payments`, `/sales-receipts`, `/expenses`, `/journal-entries` | Post the specified transaction |
| `POST /actions` | Accounting command selected by op. See the table below. |
| `POST /delivery` | Separate delivery key required. Include revision. For an invoice include id and version. Review the current preview before confirming a send. |

### Starting from a QuickBooks estimate or purchase order

Send `fromSourceForm` (the numeric local form ID), `version` and a unique `request` to `POST /drafts`. Read `GET /drafts/{id}` using the returned draft ID. Review and post through the existing invoice or bill workflow.

When `availableLines` is present, you may also send a `quantities` array in the same order, for example `["2","0"]`. Use zero to skip a line. A form allows one active draft. The service checks account, product, price and quantity against the reserved portion at save and posting. Each posted portion appears in `parts`. Once a form has portions, omitting quantities uses its unbilled remainder. Partial conversion covers eligible USD orders and estimates with no tax or discount, cent prices and exact cent extensions. Existing linked or ambiguous imports stay protected.

### Catalog, links and stock

- Send `{"op":"importProducts","body":"Name,Rate,Income account\nRepair,80,Service revenue"}` to `POST /preview`. Map fields to zero-based column numbers with `mapping`. Optional `income` supplies a default local revenue account ID. Commit the same body with the reviewed mapping, version and request to `POST /actions`. Up to 1,000 new items are inserted in a single transaction. Zero prices are allowed for variable-rate items. An invalid row or name collision blocks the whole file.
- Transaction `connections.entries` and `connections.forms` reference local IDs. Check `links` for allocation amounts. The payment editor suggests allocations before submitting the existing `apply` action.
- `GET /stock-position` returns opening stock plus linked posted purchases. `GET /stock-counts` returns dated warehouse counts. Submit `{"op":"stockCount","item":"5","locations":[{"warehouse":"Main","quantity":"7"}],"note":"Physical count"}` plus version and request to `POST /actions`. Include every warehouse for the product once. Review discrepancies separately. These records do not change stock valuation in the general ledger.


### Saving a draft

Read the current book first. Replace version, dates, CRM UUID and revenue account ID with values for that book. Use a new request ID for each intended change. On a timeout retry the identical payload with the same ID and version. On a stale version, reload and review before making a new request. Input amounts are decimal strings. Posted totals and balances use integer cents.

```json
{
  "request": "example-draft-001",
  "version": 0,
  "kind": "Invoice",
  "contact": "crm:companies:<company-uuid>",
  "day": "2026-12-17",
  "due": "2027-01-16",
  "invoice": {"terms": "30"},
  "items": [{"account": 11, "description": "Design", "qty": "1", "rate": "144.50"}]
}
```

Existing contacts can use a numeric book contact ID. To attach an opportunity, include its UUID as opportunityId and select its company or point of contact. To post an approved draft, send its payload to the appropriate transaction endpoint with the numeric draft ID in draft, the latest version and a new request ID. A receipt uses day, contact, bank, amount and allocations with invoice ID and amount. A bill payment uses the corresponding vendor and bill. Posting never sends email.

| Area | Supported actions |
| --- | --- |
| Setup and links | company, account, contact (standalone only), invoiceCustomer, linkParty, job, customField, invoiceSettings, product, syncViews |
| Transactions | draft, post, editDocument, apply, correct, settle |
| Banking and planning | import, mark, reconcile, reopen, budget, schedule, toggle, run |
| Loans and assets | loan, instalment, trade, quote |

Use syncViews alone to refresh Twenty after a publication warning. Other ledger actions require version and request. The delivery commands are gmail, stripe, disconnect, schedule, preview, createLink, clearLink, deactivate, send, enroll, pause and resolve. The API does not return stored provider passwords.

For provisioning, use the base URL directly with `GET /imports/catalog`, `GET /imports/review/{token}` or `POST /books` with a unique name and optional verified source ID. Creating a workspace starts local services. A QuickBooks capture must already be available locally. The review response and ZIP receipt identify OwnBook in `application` and the original accounting system in `provider`. Use the capture ID to verify the original files.

For a provisioning key, `GET /books` includes `sources[].workspaces`. Each verified source also has a `workspaces` array in `GET /imports/catalog`. Entries have `id`, `name` and `exact`. An exact match uses the same snapshot. Other matches identify a different snapshot from the same company. An unverified capture returns no matches until verified.

Use `POST /books` with `{"name":"Business","source":"<verified source ID>"}` for a new business. If a match exists, open that workspace in Twenty. To create an independent book from the selected backup after explicit confirmation, send a new name, the source ID and `"copyOf":"<matching workspace ID>"`. The server rejects missing or unrelated confirmation IDs. This operation uses the backup as its starting point and leaves subsequent edits in the original workspace alone.

## Verification

- `.venv/bin/python -B benchmarks/check_settings.py` saves and reopens branding and a custom field, then verifies a temporary API key is revoked in a disposable book.

- `.venv/bin/python -B -m unittest` runs engine and API contract checks, including key boundaries and synthetic migration.
- `.venv/bin/python -B benchmarks/api_suite.py` runs ledger and provider scenarios through HTTP on temporary books. Email, Stripe and Keychain are simulated.
- `benchmarks/check_connected_api.py` requires the dedicated disposable QA Twenty instance with active test workflows. It creates synthetic records and verifies draft creation, attachments, PDF, duplicate protection, two payments and the projected relationships. Keep it separate from the primary workspace.

## QuickBooks preservation API

See [manual and combined imports](qbo_files/README.md). The local sandbox uses Keychain when configured. Production routing requires explicit server configuration with `OWNBOOK_QBO_ENVIRONMENT=production` and already authorized `QBO_REALM_ID`, `QBO_CLIENT_ID`, `QBO_CLIENT_SECRET` and `QBO_REFRESH_TOKEN`. Keep credentials out of the browser, requests and source control. Production routing has only been tested using a simulated provider. There is no self-service production sign-in in this build. Document retries are sandbox only. Keep this build on loopback with synthetic data.

Use the provision scope for these routes under /api/v1. These operations access the trusted local migration catalog. Book-scoped keys cannot access it.

| Request | Result |
|---|---|
| GET /imports/documents/{token}/{position} | Download the saved original identified by the one-based index in receipt.documentIndex. Requires a provision key. Notes and missing files have no downloadable payload. |
| POST /imports/supplements/{token} | When canAddExports is true, send the selected receipt's capture ID in `capture` and a `files` array of objects with `category` (dataset name or Other), `name` and `data` (standard base64 without a URL prefix). Up to 250 files and 128 MiB decoded, with 2 MiB for JSON metadata beyond the base64 payload. Returns id, capture and added. An all-duplicate batch returns the existing capture and added=0. |
| GET /imports/supplements/{token}/{position} | Download a reference file by one-based position in receipt.supplements.files. Use the token returned by the save. The original capture ID is in receipt.supplements.sourceCapture. |
| GET /imports/connection | Connection status, environment and masked company hint |
| GET /imports/xero-connection | Returns ready and tenantId for the configured local XeroTrust connection. Readiness indicates configuration only. |
| POST /imports/xero-backup | Confirm with tenantId and confirmed=true. Verify the returned capture separately. Failed categories block conversion. |
| POST /imports/xero-files | Supply company, companyId, confirmed=true and files as name and base64 data. To supplement use capture and the matching company name. Optional replaceOriginal takes the original upload SHA-256. See [accepted layouts](xero_files/README.md). |
| POST /imports/quickbooks-files | Send company, companyId (digits as text), companyType (production or sandbox), from and through (ISO dates), confirmed=true and files containing name and base64 data. To add files supply the original capture digest, company, confirmation and files. To correct a manual or combined import, pass the uploaded file’s SHA-256 from `fileReview.originals` as `replaceOriginal` with the new upload. An API record or linked document cannot be replaced through this route. The earlier backup remains intact. Returns id, capture and fileReview. Check blocked and pending before verification. |
| GET /imports/originals/{token}/{digest} | Download an original upload by the selected catalog id and SHA-256 from fileReview.originals. Requires provision access. |
| POST /imports/backup | Pass ISO dates as from and through. Defaults to sandbox. Production mode also requires environment=production in the request. Saves a separate capture. |
| GET /imports/progress | While the current QuickBooks backup is running, returns running, responses, recordsFinished and savedFiles from its committed checkpoints. Otherwise returns running=false. |
| GET /imports/interrupted | Lists interrupted runs and the number of responses and files saved locally |
| POST /imports/recover/{run} | Send an empty JSON object to recover a local archive offline. An incomplete record set is exportable only |
| POST /imports/retry-files/{token} | Send an empty JSON object to retry missing files from the same sandbox. Returns a separate capture for verification. Check canRetryFiles and the connection first |
| GET /imports/catalog | Local capture tokens, matched sources, verification status and outstandingCents for Invoice and Bill when verified document balances are available. Amounts reflect the original snapshot. |
| GET /imports/review/{token} | Category counts, errors, file evidence and receipt with the capture ID |
| GET /imports/links/{token} | QuickBooks references with source and target records, one-based positions, JSON pointers and resolution status. See receipt.recordLinks for counts. |
| GET /imports/fields/{token} | Indexed QuickBooks custom field values and their original file and record locations |
| GET /imports/download/{token} | ZIP download, verified before streaming |
| POST /imports/restore/{expected} | Send the ZIP bytes as application/zip. Use the independently stored 64-character capture ID as expected |
| POST /imports/verify/{token} | Send an empty JSON object to verify a local full backup against the ledger controls |

After verification, use the matching source from the catalog to create a separate workspace. See [QuickBooks migration](QBO.md) for verification limits and recovery.

To reuse a manual upload, open the connected backup with GET /imports/review/{token}. Its receipt.savedUploads lists matching local upload IDs and original names. POST to the same provider’s files route with capture set to the connected backup digest, savedUpload set to a manual capture digest, the matching company name in company and confirmed set to true. Omit files and replaceOriginal. The server checks both immutable inventories and the original content hashes. QuickBooks requires the same company ID, name, environment and dates. Xero requires the same tenant ID and name. Confirm the reporting period manually. Verify the resulting capture before creating a book. See [saved uploads](saved_uploads.py).

The catalog identifies the provider. Check canVerify and verificationBlocker before offering conversion. An incomplete capture can still be downloaded. The server repeats the required-input checks at verification. Xero entries support review, ZIP download and restore. Complete journal evidence permits verification and separate book creation. Check trialVerified before relying on a closing balance. For both providers, `receipt.categories` contains source groups, names, IDs, status, file and one-based record numbers. Pass `?file=accounts.jsonl&record=2` to review the exact second record without search or pagination. The firstReference field links to a source file and row when available. Use the capture token and category kind alongside the source ID. IDs alone can repeat across lists and organisations.

For full QuickBooks imports, history shows the earliest date, requested period start and count of earlier transactions when historical activity was required. The catalog also identifies any year-end comparisons and entries without posting amounts. See [category review](CATEGORIES.md).


For verified full QuickBooks backups, the verification result includes `transactionCounts`. The review route returns `receipt.transactionIndex.counts` and an exception list in `receipt.transactionIndex.records`. Each source record includes its kind, ID, date, reference, file and one-based record number. Use the same review route with `file` and `record` to read it. After verification, the downloaded ZIP contains the full list, including ordinary postings, in `receipt.json` under `workspaceVerification.transactionIndex`. The index covers core transaction types and inventory evidence. See `receipt.coverage` for other records.

| Outcome | Meaning |
|---|---|
| posted | One journal transaction matched the source record |
| reportOnly | Opening inventory value matched across reports without a separate source document |
| voided | The voided source record was retained without a posting |
| creditApplied | A credit application without cash changed open balances |
| afterCutoff or beforeStart | The original remains outside the verified ledger dates |
| linkedOnly | A linked inventory record has no matching monetary posting |

The posted count in the interface includes `reportOnly`. A restored ZIP does not confer verification. Re-run the verify route before relying on the index.

### Manual report fields

`GET /api/books/imports/report-fields/{token}/{index}` reads a manual v4 capture using the zero-based report index in the review. Choose a report with a populated `table`. Query parameters are `page` (zero-based, 40 results), `column` (one-based, 0 for all) and `search` (up to 256 characters). Preview excludes the selected header. Use `export=true` for all decoded rows including the header, independent of search and page. Column and row positions in the response are one-based. Download the verified original for the original spreadsheet bytes.

### Manual import reconciliation and correction

Use the existing book API permissions. The report preview accepts `unmatched=true` to filter unresolved supplementary rows. The full download always includes the original values.

- `GET /api/books/imports/reconciliation/{token}` streams a JSON inventory and all decoded rows with one-based row numbers. Join by zero-based report index and row ID. Look up corrections by row ID in `review.changes` and by field ID in its values. Non-tabular files remain in the inventory.
- `POST /api/books/imports/revise` accepts `revisionOf` (capture hash), `report` and either a zero-based `header` and `columns` array or a zero-based `row`, optional `target` and private `values` by column ID. Use row 0 for an attachment. An empty target requests automatic matching and `skip` preserves the source separately. Use `review.matchOptions` or `Field` for columns. Pass `native` with standard heading names from `review.nativeOptions` to run the accounting parser again. Empty native names retain original headings. Set `remember` only to reuse a layout or an identical row match in this company. The response selects a separate capture for verification. The original remains unchanged.

---

[OwnBook](https://ownbook1.vercel.app/) · [API requests](https://ownbook1.vercel.app/docs/developers/requests) · [Report a problem](https://ownbook1.vercel.app/#report)
