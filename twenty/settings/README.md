# Twenty settings integration

This is a compatibility adapter for the pinned Twenty 2.70.0 frontend. The [Compose wrapper](../compose) supplies the [page registry](../../web/settings/pages.json) and these modules to the local server at startup. No upstream checkout edits are required.

- [navigation.mjs](navigation.mjs) inserts entries after visible native items. The same drawer renders built-in and added pages. Workspace keeps general settings, book details and people. Data & layout groups objects, fields and dashboard settings. Invoicing groups invoice setup. Connections keeps apps and API keys together. AI providers follows the admin panel. Hidden destinations stay hidden, and unknown workspace items retain their place.
- [page.mjs](page.mjs) uses the host React instance and SettingsPageLayout. A sandboxed local frame loads the selected editor on port 8317. It receives theme changes. The application checks the referring workspace to select the book. This is still a single-user loopback service.
- [install.cjs](install.cjs) verifies the original bundle hash and insertion points, builds a separate hashed entry and changes the disposable container’s HTML reference. Route groups use the guards from General and Admin Panel.
- [accounting-routes.js](../accounting-routes.js) maintains the old settings URL and handles allowed shortcut requests from book frames. [accounting-settings.js](../accounting-settings.js) supports provider configuration.

On upgrade, review the new router, navigation hook, icon exports, layout and permissions before changing the pin. A changed bundle stops the installer. Avoid bypassing the integrity check. After registry or adapter changes recreate the selected local server with `twenty/compose up -d --no-deps --wait server` from the project root. Verify each instance separately. Run [navigation tests](navigation.test.mjs) and the [browser check](../../benchmarks/README.md).

### Search and quick actions

The pinned host adapter in `actions.cjs` uses the native search panel, menu sections and dropdown. Search and ⌘K start with a focused prompt. The page menu starts with view and object commands. The sidebar plus opens Sales, Expenses, Data and Help. The Help actions open the website documentation and private report form in a separate tab. The shared destinations live in the support section of the workspace registry. Financial actions read the allowed actions and workflow labels from [the workspace registry](../workspace.json) and reuse the document form controller. Import data opens Settings. When upgrading the host, check the pinned insertion points and run `benchmarks/check_quick_actions.mjs` with a local sign-in URL on stdin against a test workspace.

---

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs) · [Report a problem](https://ownbook1.vercel.app/#report)
