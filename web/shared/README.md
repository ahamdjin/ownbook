# Shared OwnBook behavior

Start here when a change should apply across accounting, settings and import. Keep page folders for the form, table actions and calculations specific to the task.

| Change | Edit here | Responsibility |
| --- | --- | --- |
| Routes and workspace destinations | [Public registry](../../twenty/workspace.json) | Frame keys, slugs, default origins, installed layout numbers, folders, workflow kinds and imported views. Keep credentials and company data out of this file. |
| Browser navigation and theme | [workspace.ts](workspace.ts) | Initial page, workspace picker updates on creation, rename and focus without resetting the active book, dashboard links, theme handshake and frame classes. Use `notifyBookUpdate` after a save and `watchBookUpdates` for live widgets. The host determines the book for bound widgets. Standalone tabs keep their selection in session storage. Only tabs without a selection use the last book from local storage. Saves refresh widgets for the same book only. Call the initializer once from the entry point. |
| Parent communication | [host.ts](../host.ts) | Resolve the embedding workspace, parse URL options, send messages and check both origin and sender. Release each subscription on unmount. Use `workspaceHandoff` for creation and pass the destination origin when switching. The primary and already selected workspace need no server release. Other switches require the initiating tab ID. The [host](../../twenty/accounting-routes.js) owns the connection across embedded pages. |
| Data and downloads | [api.ts](api.ts) | Same-origin book URLs, the write header, JSON errors, CRM, backups, import files and invoice PDFs. Bind a client to the active book. Capture that client in callbacks. |
| Buttons and forms | [ui.tsx](../ui.tsx) | Use Action for buttons, SplitAction for related choices and InlineAction for unstyled row or slot controls. Use Checkbox for single and grouped selections, including indeterminate states. In browser tests query by role and accessible name so the hidden form input cannot match. Modal owns focus and teardown. Forms decide when dismissal is safe. |
| Toolbars and totals | [Toolbar.tsx](Toolbar.tsx) and [toolbar.css](toolbar.css) | Frame height, editing state, loading and error states, KPI layout. Pass in values from [list calculations](../pages/list-tools/metrics.tsx) or the relevant document model. |
| Transaction actions | [transactions.ts](transactions.ts) | Keep eligibility for payments, credits, edits, copies, voids and corrections consistent across lists, details and delivery. The book supplies the correction reason and checks again on save in [workflows.py](../../workflows.py). |
| Money and dates | [format.tsx](../format.tsx) and [movement.ts](../movement.ts) | Format minor units, signs and dates. Use the dated transaction and per-account states supplied by the book. Keep compatibility fallbacks here for older services. |
| Colors | [Brand palette](../../brand/colors.css) and [Twenty mapping](../../brand/twenty-theme.css) | Map brand colors to native theme and financial roles. [Accounting styles](../accounting.css) consume these tokens. Invoice print colors come from the business. |
| Storage and posting | [Engine policy](../../tryton_engine/__init__.py) | New book creation and import verification use the same destination policy. Existing books retain their saved engine. |

## Adding a page

1. Add an entry to the registry with a unique frame and slug. Give each public accounting page exactly one home in `rootSlugs` or a folder’s `slugs`. The folder keys identify earlier installations. Change the display name without renaming those keys. Use `workflows` on groups installed with filtered views. Set invoice and bill action kinds, payment and credit targets on the page so the host and document controls agree. The workspace tests compare these to the book’s allocation rules. Use the fieldScopes labels for custom-field shortcuts and keep their keys aligned with the supported book types. Preserve deployed layout IDs and aliases. Settings editors use [the settings list](../settings/pages.json).
2. Put task-specific UI in its own folder under [pages](../pages/README.md) or [settings](../settings/README.md). Connect the renderer in [app.tsx](../app.tsx). Reuse controls from the table above.
3. Keep QuickBooks and Xero parsing in their provider modules. Use [shared intake](../../preservation/intake.py) for both providers. See [where import logic belongs](../../CONTRIBUTING.md). Both feed [import review](../../import_review.py) before [book operations](../../operations.py). The browser never chooses a posting engine.
4. Run `npm run build` from web and `.venv/bin/python -B -m unittest tests.test_shared_workspace` from the project root. See [browser checks](../../benchmarks/README.md) for the integrated host.

[Client tests](contracts.test.mjs) exercise two book clients, parent messages, navigation and binary downloads without network access. The Python suite checks installed identities and catches bypasses of shared entry points.

---

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs) · [Report a problem](https://ownbook1.vercel.app/#report)
