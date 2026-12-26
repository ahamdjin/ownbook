# Review a company's categories

1. Open [Import data](http://127.0.0.1:8325/accounting/import-data). Select the provider, company and capture time from the archive menu. The menu appears when several backups exist.
2. Open **Accounts and categories**. Pick a group or search by name, code, ID or status. Each backup has a separate list. Keep the original spelling, account code and parent when checking names that appear more than once.
3. Use **Needs review** to focus on exceptions and product checks. Expand the status for suggested checks. Select a name to open the exact source record. **View first** opens the first saved reference. The count covers structured references found in the captured records. A blank count cannot establish that a category has never been used.
4. Open **Backup coverage** for unavailable lists, incomplete exports and additional data. Download your ZIP and keep the capture ID separately. Protect both files. Restore and check the company before relying on a copy.

## QuickBooks Online

Check the chart of accounts, classes, locations, tax codes, products and product categories. The backup includes additional collections returned with a known query. It cannot discover an endpoint that was never queried. An unfamiliar list is retained for review. Its presence does not authorize a ledger entry.

| Status | What to check |
|---|---|
| Eligible account | The source type is recognised. Verify the ledger, then check the account in the new workspace. |
| Review account type | The type is unknown. Check the source chart. A posting to that account blocks conversion until its type can be mapped safely. |
| Reference only | A transaction mentions an ID missing from the exported list. Open the reference and check inactive records and export permissions. |
| Inactive | Keep the original record for history. Check current use before reactivating it in the source. |
| Duplicate source ID or missing ID or name | Compare the source rows and recapture. A matching display name alone cannot identify a record. |
| Check product details | Verify a service or non-inventory item's income account, price and active status. |
| Archive only | The source data remains readable. It is not a new working ledger account. |

Use **Verify for import** and compare the opening balance, ending balance and open invoices and bills. When the checks pass, create a separate workspace. In the transaction details, **QuickBooks categories** shows referenced names, original IDs and line positions. These are read-only. History before the report period is replayed once, with no extra opening posting.

## Xero

Restore a OwnBook ZIP and its capture ID in **Import data**. For a USD XeroTrust export with organisation, accounts and journal files, choose **Verify for import**, review the results, then **Create workspace from import**. Linked invoices, bills and payments need matching source records. Compare balances separately against Xero. [Test scope and offline demo](MIGRATION-STATUS.md#xero-offline-demo). Use the existing local connector with a configured private auth file for a single organisation. From the project folder, the following commands save the export in the local catalog and package the capture ID printed by the first command.

```sh
.venv/bin/python -B connectors.py --database data/workspaces/imports/archive.sqlite xero "$TENANT_ID" --auth "$XERO_AUTH_FILE"
.venv/bin/python -B connectors.py --database data/workspaces/imports/archive.sqlite pack "$CAPTURE_ID" data/xero-backup.zip
```

When XeroTrust splits journals or bank transactions by date, each period keeps its own file and contributes to one category count. **Check source ID** marks incomplete references. An option name or account code alone stays separate from confirmed ID matches. Check the organisation name, account codes including leading zeros, tracking category names, options, tax rates and archived statuses. A missing file may reflect a list with no rows or an unavailable export. Confirm this in the source organisation. The connector does not include attachment files or financial reports. Use **Restore a backup ZIP** with a OwnBook ZIP and its original capture ID to recover it locally.

---

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs) · [Report a problem](https://ownbook1.vercel.app/#report)
