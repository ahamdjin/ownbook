# Accounting pages

Choose the folder for the user-facing task. Its index exports the main screen or the view-specific controls. Nested folders hold editors and detail panels. The common book loader, write dispatcher and shared transaction forms live in [app.tsx](../app.tsx). Several tabs intentionally reuse [the transaction list](sales-and-expenses/README.md).

For a new page, add a folder, document the user action, assign its home in the [workspace registry](../../twenty/workspace.json), register its component in the dispatcher and check [Twenty navigation](../../twenty/src/navigation-menu-items/README.md). Put persistent configuration in [Settings](../settings/README.md).

## Modules

- [Bank transactions](bank-transactions/README.md)
- [Bills](bills/README.md)
- [Chart of accounts](chart-of-accounts/README.md)
- [Contacts](contacts/README.md)
- [Import data](import-data/README.md)
- [Invoices](invoices/README.md)
- [Shared accounting actions](list-tools/README.md)
- [Overview](overview/README.md)
- [Planning](planning/README.md)
- [Portfolio](portfolio/README.md)
- [Reconcile](reconcile/README.md)
- [Recurring](recurring/README.md)
- [Reports](reports/README.md)
- [Sales and expenses](sales-and-expenses/README.md)
- [Employees and time](employees-and-time/README.md)
- [Opening inventory](opening-inventory/README.md)
- [Products & services](products-and-services/README.md)
- [Inventory counts](opening-inventory/inventory-counts/README.md)
- [Sales and purchase views](sales-and-expenses/activity/README.md)

---

[OwnBook](https://ownbook1.vercel.app/) · [User guide](https://ownbook1.vercel.app/docs/user-guide/introduction) · [Report a problem](https://ownbook1.vercel.app/#report)
