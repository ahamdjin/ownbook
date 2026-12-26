# Saved table views

Accounts, bills, invoices and transactions each declare a Twenty view here. Inspect the object fields, filters and visible columns together. Verify the projected balances against the selected book after refreshing views.

The ten additional native accounting lists use [shared record definitions](../records/README.md).

Bills and Invoices start with the counterparty, status, issue and due dates, amount and balance. The document number, person, memo and book remain selectable in Options. The installer in `../../list_navigation.py` updates the original default field layout only when all positions, widths and visibility flags still match. The underlying field names stay unchanged for API clients.

`../../document-tools.js` supplies the page title, contextual column labels and empty states. It scopes those changes to accounting routes and restores reused label nodes on navigation. Check the pinned host selectors when upgrading the CRM. Run `node benchmarks/check_ownbook_layout.mjs` from the project root with the local app running.

Transactions starts with Date, Type and Name. Chart of accounts retains the account name first and hides the workspace Book field. Reconcile starts with Date and Payee. Hidden fields remain available through Options. Keep the shipped layouts synchronized with register_defaults in twenty/list_navigation.py. Run benchmarks/check_accounting_columns.mjs with the sample workspace sign-in URL on stdin to check the three native lists.

## Fixed view scope

The [pinned host adapter](../../onboarding/install.cjs) combines Twenty's native preset with the document type from [document-tools.js](../../document-tools.js) by saved view ID. The native list, count, selection and export use that same predicate. Removing an editable Type chip can never broaden a document page. The same adapter supplies contextual field labels to Filter, Sort and Options before the native field search runs. It leaves saved field IDs and the underlying object unchanged.

Use the Northstar demo with [the filter regression check](../../../benchmarks/check_accounting_filters.mjs) after changing a view or upgrading the host. The check clears the editable Type chip on eight views, compares the returned IDs and summary, then resets without saving.

---

[OwnBook](https://ownbook1.vercel.app/) · [Developer guide](https://ownbook1.vercel.app/docs/developers/introduction) · [Report a problem](https://ownbook1.vercel.app/#report)
