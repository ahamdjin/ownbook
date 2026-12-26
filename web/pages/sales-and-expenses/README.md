# Sales and expenses

In Twenty, [document tools](../invoices/workspace/README.md) show book totals and selection actions above the native view. The [Transactions view](../../../twenty/src/views/transactions.view.ts) displays native Money in and Money out currency fields, sorted by date with newest first. The [publisher](../../../ledger_views.py) supplies both fields. Document is available under Options → Fields → Hidden Fields. The expanded details and Create dialog use the same forms as the standalone app.

The [activity pages](activity/README.md) group sales and purchases by transaction type.

TransactionList shares search, tabs, status, amounts and row actions across sales, invoices and bills. [totals.tsx](totals.tsx) contains DocumentTotals. [documents.tsx](documents.tsx) holds DocumentList and PrintDocument. Check that money due and money already received or paid remain distinct.

The invoice and bill creation menus use Twenty ButtonGroup and Dropdown. Pass the selected kind to the shared entry handler.

[Source](index.tsx)

## Modules

- [Estimates](estimates/README.md)
- [Transaction filters and display](view/README.md)

The embedded workspace uses [native folders](../../../twenty/book_navigation.py) to open estimates, employees and inventory in separate layouts. The standalone ledger retains the data-dependent tabs. Keep the URL allowlist in importedView aligned with the three routes. A missing import must show its own empty state.

- [Related records](connections/README.md)
- [Payment allocation](reconciliation/README.md)

---

[OwnBook](https://ownbook1.vercel.app/) · [User guide](https://ownbook1.vercel.app/docs/user-guide/introduction) · [Report a problem](https://ownbook1.vercel.app/#report)
