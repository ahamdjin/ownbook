# Settings source map

[pages.json](pages.json) defines the public paths, labels, icons and positions inside Twenty. [index.tsx](index.tsx) renders the matching editor. [types.ts](types.ts) defines the shared book state and callbacks. [Item.tsx](Item.tsx) uses a Twenty list row and [style.css](style.css) scopes editor styles.

To add a setting, create a folder matching the path with an index and README. Register its path and native neighbor or section, wire the editor into the dispatcher, and test saving and reopening it. Keep operational tables in [pages](../pages/README.md). Reuse shared controls and handlers for contextual shortcuts. For links from a dashboard frame check the allowlist in [accounting-routes.js](../../twenty/accounting-routes.js).

[Twenty integration](../../twenty/settings/README.md) owns the sidebar and routing. Rebuild the web client for editor changes and recreate the local server when changing the registry. Verification instructions are in [benchmarks](../../benchmarks/README.md).

## Layout

The drawer keeps workspace details together and groups data, invoice setup and connections by task. The common Twenty Section header identifies the current scope. Related settings use [Item](Item.tsx). Define related paths on each source page in [pages.json](pages.json). Each destination owns its label, detail and native icon. Register that icon in [index.tsx](index.tsx) to keep the browser bundle small. Keep instance-level administration links inside the native permission checks. The contextual editors share the same handlers and storage.

## Direct routes

- [Import data](../pages/import-data/README.md) · `/settings/import-data` reuses the migration frame
- [Getting started](getting-started/README.md) · `/settings/getting-started`
- [Book details](business/README.md) · `/settings/business`
- [Custom fields](custom-fields/README.md) · `/settings/custom-fields`
- [Business overview](dashboard/README.md) · `/settings/dashboard`
- [Book API keys](book-api-keys/README.md) · `/settings/book-api-keys`
- [Invoice branding](invoicing/branding/README.md) · `/settings/invoicing/branding`
- [Invoice defaults](invoicing/defaults/README.md) · `/settings/invoicing/defaults`
- [Invoice email](invoicing/email/README.md) · `/settings/invoicing/email`
- [Online payments](invoicing/payments/README.md) · `/settings/invoicing/payments`
- [Payment reminders](invoicing/reminders/README.md) · `/settings/invoicing/reminders`
- [AI providers](ai-providers/README.md) · `/settings/ai-providers`

## Modules

- [AI providers](ai-providers/README.md)
- [Book API keys](book-api-keys/README.md)
- [Book details](business/README.md)
- [Custom fields](custom-fields/README.md)
- [Business overview](dashboard/README.md)
- [Invoicing](invoicing/README.md)

---

[OwnBook](https://ownbook1.vercel.app/) · [User guide](https://ownbook1.vercel.app/docs/user-guide/introduction) · [Report a problem](https://ownbook1.vercel.app/#report)
