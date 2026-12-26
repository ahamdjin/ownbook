# Transaction, invoice and bill workspace

Twenty owns the table, saved views, filters, sort, columns and record panel. [document-tools.js](../../../../twenty/document-tools.js) mounts the summary above the native view bar and document actions inside the selected record panel. Old management links return to the native list.

- [index.tsx](index.tsx) renders totals for the current document type and matching native filter results. It matches checked rows and the open panel using the deterministic Twenty record ID. CSV uses [shared selection](../../list-tools/selection.ts) across the entire native view, including rows outside the visible table.
- Read-only data cells open the row’s native record link. Selection checkboxes and CRM links keep their own behavior. The panel shows the document number and date. Available actions depend on type, payment state and whether the record is managed or imported.
- [Shared toolbar styles](../../../shared/toolbar.css) scope layout to these tools. Colors and controls follow the workspace theme.
- [app.tsx](../../../app.tsx) opens the existing invoice, bill, draft, payment and detail flows. The accounting API validates writes. See [ListTools](../../list-tools/README.md) for the other sections. A correction retains the original. A completed write refreshes the list, so save view changes first.
- Custom fields are managed in Settings. Document values live in the editor and CSV, separate from Twenty column metadata.

Check the host integration and temporary-book writes using the [browser checks](../../../../benchmarks/README.md) after changing Twenty versions.

---

[OwnBook](https://ownbook1.vercel.app/) · [Invoices](https://ownbook1.vercel.app/docs/user-guide/invoices) · [Report a problem](https://ownbook1.vercel.app/#report)
