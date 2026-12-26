# Accounting record lists

Companies and every Accounting list use Twenty’s record index. Twenty renders Filter, Sort, Options and saved views. The embedded controls provide actions for the current book.

- [lists.json](lists.json) defines the ten additional lists. Each slug maps to the stable object key, title, icon and ordered columns. The first column labels the record name. Later entries contain a field name, label and optional type.
- [schema.ts](schema.ts) supplies read-only objects and default views to the SDK entry files in [objects](../objects) and [views](../views). Keep the numeric keys fixed and append new field names to preserve IDs.
- [records.py](../../records.py) maps committed book data into these fields. Reports lists the available reports. Import data lists source directory references. Full files and report results stay in their dedicated workflows.
- [ledger_views.py](../../../ledger_views.py) also populates ledger entries and accounts. Invoices and bills use filtered views of entries. The list publisher has no delete permission.
- [list_navigation.py](../../list_navigation.py) resolves each workspace’s view IDs. [accounting-routes.js](../../accounting-routes.js) maps the native list to its public address. Every list hosts [accounting actions](../../../web/pages/list-tools/README.md) on the same page. Old `/manage` links resolve to that list.

Run [the list check](../../../benchmarks/check_native_lists.mjs) after SDK or router changes. Test filters only on fields included in the record projection. Drafts, full line items and local custom values remain in the accounting workflows.

[Column presets](columns.json) list the visible fields in reading order and their widths. The SDK creates the required primary label first. [Column defaults](../../column_defaults.py) then apply the page layout only to known factory views with unchanged settings. The six filtered sales and expense views require their label to remain first. The native Options menu retains hidden fields. Transactions and Chart of accounts keep their dedicated layouts in list_navigation.py.

Bank rows and reconciliation rows use the same account-specific movement. Positive postings become Received and negative postings become Spent, with the other side empty. Future rows show Scheduled and retain their original Amount. They affect neither Spent nor Received nor running balances until their posting date. Rebuild the projection at launch or with Refresh views after a date change. Bank description uses the matched statement text first, then the book memo or reference. The category comes from the other accounts on the posting. A previously matched statement whose narrative was never stored can only show the available book detail.

Recurring shows the face amount of one occurrence. The book snapshot calculates it in cents using the posting rules for invoice discounts, taxes and journal debits. The projection applies the [same sign rules](../../records.py) used by transactions and purchase orders. The native fields carry the sign for filters, sorting and display. Original amounts remain in the book. No occurrence is posted when a user opens this list.

The shared display formatter in [document-tools.js](../../document-tools.js) marks outgoing bills, payments, purchases and expenses with a red minus. Mixed lists use the record ID to look up the type even when its column is hidden. Imported currency symbols stay in place. Account and bank balances keep their original signs. The formatting does not change CSV data or the ledger.

Payments received, Sales receipts, Expenses and Bill payments show Status beside the historical amount. The [preset installer](../../column_defaults.py) checks the original transaction type filter before changing any of these columns. It appends Status only when absent on a recognized factory layout. An existing hidden Status stays hidden. The [list scope](../../../web/pages/list-tools/scope.ts) supplies correction labels by record ID, so the [display adapter](../../document-tools.js) can label an original amount even when Status is hidden. Net cash and open balances come from the book independently.

---

[OwnBook](https://ownbook1.vercel.app/) · [Developer guide](https://ownbook1.vercel.app/docs/developers/introduction) · [Report a problem](https://ownbook1.vercel.app/#report)
