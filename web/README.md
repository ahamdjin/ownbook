# Workspace interface

[Shared controls, routes and engine](shared/README.md) lists the owner of each cross-page behavior and the steps for adding a page.

Start with [app.tsx](app.tsx) for book loading, revision checks, writes and shared dialogs. It selects a Settings editor before rendering the operational page. Twenty owns the outer navigation. The local service supplies the current book.

- [Pages](pages/README.md) contains daily work. [Settings](settings/README.md) contains configuration. [Preservation](preservation/README.md) shows the evidence behind imports.
- [ui.tsx](ui.tsx) maps shared actions, pickers, text fields and tabs to Twenty UI. Reuse these wrappers and Twenty sections before introducing a control. [twenty.tsx](twenty.tsx) links to CRM records and opportunities. [host.ts](host.ts) resolves the embedding workspace origin.
- [format.tsx](format.tsx), [movement.ts](movement.ts) and [workflow-format.tsx](workflow-format.tsx) handle presentation and movement labels. Additional dialogs live in [workflows.tsx](workflows.tsx). [invoice-pdf.mjs](invoice-pdf.mjs) produces invoice PDFs.

Run `npm run build` here. See [checks](../benchmarks/README.md) for browser verification. Edit sources and rebuild. Generated assets in dist are disposable.

## Workspace theme

[Twenty](../twenty/accounting-shell.js) owns the theme. Each embedded screen requests the current mode on startup and accepts updates only from its own parent at the expected origin. [style.css](style.css) loads the upstream light and dark tokens. [accounting.css](accounting.css) maps the tokens to shared surfaces and financial meanings. [books.css](books.css) arranges book workflows. Keep page-specific layout with its component. Printed invoices use the saved branding.

Use Twenty UI buttons, groups, inputs, tabs, chips and dropdowns. Avoid overriding host palette variables or setting the workspace class from a book route. Check changes with [the theme test](../benchmarks/check_workspace_theme.mjs).

Builds require the pinned Twenty source at upstream/twenty. [Transaction controls](pages/sales-and-expenses/view/README.md) import the Settings options component and search utility directly. The TypeScript aliases and build-time NODE_PATH resolve their dependencies from this project. Verify both imports after upgrading Twenty.

[OwnBook theme](../brand/twenty-theme.css) maps shared colors and styles native solid accent buttons for the host and accounting frames. Use Action with the primary class for a solid accent button. Keep business document colors independent.

---

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs) · [Report a problem](https://ownbook1.vercel.app/#report)
