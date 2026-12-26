# Accounting actions in Twenty

[The host adapter](../../../twenty/document-tools.js) places controls before Twenty’s view bar. [The router](../../../twenty/accounting-routes.js) translates old management links to the same native list. There is one URL per section.

- [ListTools](index.tsx) provides contextual actions for banking, accounts, schedules, reporting, planning, portfolio and imports. A worksheet expands in the same area. Choose **View records** to return to the native list. In the bank register and reconciliation worksheet, the statement action uses the selected account. The toolbar only shows that action while the worksheet is closed. The host retains the native table and its current view while hiding it. For Import data, the worksheet starts open. Choose **View imported records** to return to Filter, Sort and Options. Worksheet controls operate on the book independently of Twenty filters.
- [DocumentTools](../invoices/workspace/README.md) handles transactions, invoices and bills. [Movement](../../movement.ts) classifies postings by net bank movement. The totals follow the matching native records. Each partial payment has its own cash movement. The invoice or bill shows the remaining balance in Outstanding.
- [The app](../../app.tsx) owns book selection, loaded data, validated edits and the existing forms. The account and document panels look up the record by the same book-specific ID as the publisher. Never match a row by name or table position.
- [Native list checks](../../../benchmarks/README.md#native-accounting-tables) cover the 19 accounting lists and Settings → Import data. On a Twenty upgrade recheck the view bar, currency columns and panel selectors. Keep the upstream checkout unchanged.

## Summary rows

[List calculations](metrics.tsx) supply values to the [shared toolbar](../../shared/Toolbar.tsx), which renders four values above the native view bar. [List scope](scope.ts) joins native filter results to book records by stable ID. Twenty supplies the active view filter directly, including when Reset or Back uses cached data. The host uses Twenty’s query builder to read matching IDs in pages and cancels the previous read when the filter changes. If a filtered result cannot be read completely, the summary shows a retry message. Worksheets and explicit CSV selections still use their own controls.

Unfiltered bank activity uses the report period. Filtered banking shows matched cash movements instead of presenting a subset as the account balance. Filtering the Reports directory counts matching report definitions and leaves the financial statements unchanged. Cash movement uses the net amount from [book operations](../../../operations.py) through [motion](../../movement.ts), excluding voids and future dates. A bank transfer can change two account balances without changing total cash. Counts for imported records cover saved source rows only. A dash means the value is unavailable. Closing a worksheet restores its summary.

Run `node benchmarks/check_ownbook_layout.mjs` from the project root with the local app running. Pass one or more route slugs to check a subset. This exercises the import picker and 19 native lists at two widths with both themes. It changes theme classes only inside an isolated browser.


[Browser filter checks](../../../benchmarks/check_accounting_filters.mjs) use the Northstar sample with unsaved native filters and force small result pages to check cursor handling. [Column checks](../../../benchmarks/check_accounting_columns.mjs) cover each summary, empty results and hidden Type. Pass a one-time local sign-in URL on stdin. Use ACCOUNTING_SAMPLES=1 for temporary browser fixtures on empty lists.

## Selection and export

[Selection](selection.ts) resolves Twenty’s explicit IDs or Select all exclusions against the current book. [The adapter](../../../twenty/document-tools.js) sends filtered IDs separately from the selection count. Count probes cannot replace the active filter. If the number of unique rows differs from Twenty’s count, OwnBook withholds the CSV. Use the same hook for new export controls. Avoid reading checkboxes from a virtualized table.

[Interaction checks](../../../benchmarks/check_accounting_interactions.mjs) exercise native selection, totals, signed sort and filter behavior, advanced field labels, report links and browser history. Keep the [version checks](../../../twenty/onboarding/install.cjs) in sync when upgrading Twenty.

Sales receipts, expenses and payment summaries include settled reversal journals linked to the selected originals. Resolve those IDs against the full book because the type filter excludes journals. The original and reversal count as two bank movements on their respective dates. Voids contribute no movement. The original amount remains visible in the document list for reference.

---

[OwnBook](https://ownbook1.vercel.app/) · [User guide](https://ownbook1.vercel.app/docs/user-guide/introduction) · [Report a problem](https://ownbook1.vercel.app/#report)
