# Twenty workspace

[Open Accounting](http://127.0.0.1:8325/accounting/overview) in the configured OwnBook workspace. [Start the workspace](../start.command) to open Accounting directly as the local owner. On this Mac, data/twenty-auto-open enables a one-time loopback handoff that expires after 45 seconds. The launcher uses Twenty’s one-use sign-in verification flow to open the Accounting page. It reads data/twenty-login.txt privately. Anyone running the launcher as this Mac user can open the local account. Other browsers may still prompt when visiting the ordinary URL directly.

To restore interactive sign-in, rename data/twenty-auto-open to data/twenty-auto-open.off and sign out of Twenty. Rename it back to enable automatic startup again.

This is a single-user prototype for sample books. The local ledger port has no login and does not inherit Twenty permissions. Do not expose either port to a network or use real financial records. Logging out of Twenty leaves the separate loopback ledger service running.

## One workspace per business

Use the top-left workspace menu → **Switch or create workspace** → **New workspace**. Choose an empty USD book or a verified import. Import data uses the same flow. Creating a workspace initializes one ledger and a clean local Twenty instance, with its own PostgreSQL, Redis, files, scoped keys, dashboard, People, Companies and automations. This can take several minutes on the first launch. The first workspace starts with an empty My business book. Renaming the book changes its accounting name. Its permanent ID and the Twenty workspace name stay the same.

**Import data** is available from the workspace picker and the Accounting sidebar. All workspaces on this Mac see the same backup catalog and the same configured QuickBooks sandbox connection. Switching books does not switch the connected Intuit company. Saving a backup leaves all books unchanged.

A verified backup from a known company offers **Open workspace**. To start another book from that backup, choose **Create separate copy**, enter a unique name and confirm. A newer backup never updates the existing ledger automatically. Company matching uses the QuickBooks environment and company ID or the Xero tenant ID. Newly imported books keep a local fingerprint for this comparison. Older books require the original verified snapshot to match a different backup from the same company. Sources without a company identifier can only match an identical snapshot.

Each additional server uses a port-specific Twenty session cookie in its disposable container. The default instance runs on port 8325. The others use loopback ports 18325–19324 on the same dedicated Colima VM. Returning to the primary workspace leaves the additional server running, even during a save. To fit the local memory budget, opening a different additional workspace or creating a workspace may suspend the previous additional instance and its CRM worker. Save your work first. If another tab is using that instance, switch that tab back to the primary workspace or close it, then retry. The switch does not run automatically later.

When a second tab is still opening a workspace, wait for it to finish before creating or opening a different additional company. Both tabs can join the same company or return to the main one. The book service protects the destination while the browser follows its single-use link and until the matching host registers its connection. A cancelled navigation releases that temporary protection within 45 seconds. A connected tab keeps its normal protection until it leaves.

The workspace picker updates when another tab creates or renames a book. Escape follows the picker’s Back or Close action. While a switch is in progress, the picker stays open and disables further submissions until the browser navigates or the request fails. An update never changes the current selection. Two tabs can swap the main and additional workspaces at the same time. When both request the same additional workspace, server checks run in sequence and each tab receives its own single-use login ticket.

Rename uses the name and revision from the same workspace row. A draft keeps its original revision until you save or leave the form. If another tab saved in the meantime, use Back and reopen Rename current to review the latest name.

The server and worker share Node heap settings in [compose.yaml](compose.yaml). Both companies can have a server and worker running in the same 5 GiB VM. When upgrading the runtime, test a fresh company with both Chrome tabs joining it during worker startup. Check container exits and the contact directory as well as dashboard totals. The local book can still display totals if the company server stops.

When several widgets read the same book together, the book service shares one successful contact directory read for up to one second. Each book and lookup endpoint has its own read lock. Saves and native synchronization always fetch the current directory. A failed lookup leaves the next read free to retry.

Creating a workspace and opening it are separate requests. If opening fails after a confirmed creation, the picker lists the saved workspace. Select it to retry. This requests a new login ticket for the same book without repeating the creation or import.

Each additional workspace tab registers once through the local `/workspace-tab` WebSocket. The host passes its temporary tab ID to the embedded picker for opening and creating workspaces. Only the initiating tab can release its own hold. The registry tracks saves by book ID through native sync. A tab can keep saving to the main company during setup or a switch. Two tabs can also join and save to the same additional company. A switch that would pause a saving company waits for a manual retry. The registry rechecks connected tabs before stopping a server.

If a tab is reconnecting, the picker repeats the ID lookup for up to two seconds. It sends the actual request only once. A tab that stays disconnected can still return to the main workspace. If Docker reports no free network, check address pool capacity before retrying. OwnBook leaves existing networks and books in place.

When reopening an additional workspace, OwnBook checks the running server in Compose. A running server keeps its container. A stopped server starts with the saved route map. Both paths verify the workspace identity and the served routes before issuing the login ticket. The local and packaged builds share startup probes in [compose.yaml](compose.yaml). Probes run every second during startup and every five seconds once healthy. Migrations, background jobs and the wait for healthy services still run on a cold start of an additional workspace.

Creating a business from Settings or the local API reserves a single workspace ID. The new server must finish onboarding, archiving its system examples and installing the accounting pages before the book receives its permanent Tryton database. A failed server setup cannot publish a book or post its transactions. A failed import keeps its validation error and leaves the workspace unmarked. The ready marker and working book use the same ID.

An empty migration queue can precede successful record reads. Only the initial example lookup gets the longer startup allowance (up to five waits totaling 16 seconds, plus request and schema check time). Every retry verifies the workspace identity and schema. A failed mutation is never replayed.

The primary worker pauses during setup and restarts afterward. The ledger reminder service is independent. Overview display preferences remain browser-local per book. Layout edits are saved separately by Twenty. The import catalog is local to the Mac and is available as a source for new businesses.

Keep data/primary-book, data/businesses, data/workspaces, data/tryton and the corresponding Docker volumes together. See [Tryton backups](../tryton_engine/README.md). Do not move individual ledgers between workspaces. The binding uses the book ID, never the business name or file modification time. The launcher and credentials remain local to this Mac user. This separates business data for the single-user prototype. Anyone with local access to the accounting service can still switch businesses. Do not expose it to other users.

## Workspace settings

Open the workspace gear. Find Book details in Workspace, [Custom fields](http://127.0.0.1:8325/settings/custom-fields) and Business overview in Data & layout, and Book API keys in Connections. Invoicing groups design, defaults, email, payments and reminders. See [all direct links and source folders](../web/settings/README.md). The selected workspace determines the book. Invoice branding and PDF defaults, custom fields, Gmail, Stripe and reminders use the same editors and storage as the contextual shortcuts. Dashboard preferences are per browser and book. The backup catalog is shared locally. Manage local [accounting API keys](../API.md#manage-a-book-key-in-settings) separately from **Developers** in Twenty.

**AI providers** links to Twenty's native admin settings. For OpenAI, Anthropic, Google, Mistral or xAI select **Configure** next to **API Key**, choose **Edit**, save the provider's key, then enable an available model. For OpenRouter choose **Openrouter** in the provider list, verify the base URL `https://openrouter.ai/api/v1` and supply the key. Custom provider availability depends on Twenty's server permissions and eligibility. Review enabled models and tools under **Workspace → AI** before sending a message. Provider settings are shared on that Twenty instance and managed by its administrator. Configuring a provider may incur charges when used and send selected records to the provider. It does not grant access to the accounting REST API.

## Navigation and themes

[workspace.json](workspace.json) supplies the public workspace defaults to the SDK, host, server and React client. [workspace_config.py](workspace_config.py) loads the server values. The installer rewrites local ports in its staged payload. Keep installed layout numbers and folder keys stable. Workspace-specific IDs and saved views still take precedence over fallback routes.

See the [shared component map](../web/shared/README.md) before adding actions or styles.

[The shell](accounting-shell.js) keeps Twenty's native drawer, disclosure controls and view icons. It marks the current accounting route by path because several pages share a record type. [The router](accounting-routes.js) signals when a link mounts in a new drawer. The existing theme bridge supplies the palette to every local frame. The [Carbon left panel](https://carbondesignsystem.com/components/UI-shell-left-panel/usage/) informed the navigation hierarchy.

Run [theme checks](../benchmarks/check_workspace_theme.mjs) for both color modes and narrow widgets, plus [settings navigation](../benchmarks/check_settings_navigation.mjs) after updates. Set NAV_SCREENSHOTS to a local folder to keep comparison images separate and SHOTS=1 for the theme check. Pipe a local one-time login through stdin as described in the [test guide](../benchmarks/README.md).

## Accounting links

[Invoices](http://127.0.0.1:8325/accounting/invoices) · [Bills](http://127.0.0.1:8325/accounting/bills) · [Sales & expenses](http://127.0.0.1:8325/accounting/sales-and-expenses) · [Chart of accounts](http://127.0.0.1:8325/accounting/chart-of-accounts) · [Bank transactions](http://127.0.0.1:8325/accounting/bank-transactions) · [Reconcile](http://127.0.0.1:8325/accounting/reconcile) · [Recurring](http://127.0.0.1:8325/accounting/recurring) · [Reports](http://127.0.0.1:8325/accounting/reports) · [Planning](http://127.0.0.1:8325/accounting/planning) · [Portfolio](http://127.0.0.1:8325/accounting/portfolio) · [Import data](http://127.0.0.1:8325/accounting/import-data)

The Compose wrapper passes [the workspace route map](accounting-routes.js), [accounting navigation](accounting-shell.js), [widget and workspace controls](dashboard-controls.js) and the [provider helper](accounting-settings.js) to the local server. The [settings adapter](settings/README.md) adds native drawer entries and routes using a version-checked copy of the Twenty frontend entry. On startup the wrapper also adds a same-origin script to the disposable container’s HTML. It uses React Router’s masked location for matching and keeps the readable address in the browser. Existing IDs still work. The official image and upstream checkout remain unchanged. The local workspace stores sidebar preferences in Twenty metadata. A different workspace needs its own layout and view IDs. After updating these scripts, run `twenty/compose up -d --no-deps --wait server` and refresh the browser. Run `.venv/bin/python -B benchmarks/check_routes.py` after a Twenty upgrade to verify the router integration.

## Business overview and imports

Open **Business overview → Edit** in Twenty to arrange, resize or remove the four live accounting widgets. Twenty saves the dashboard layout. The widgets render the book assigned to the embedding workspace. Use the sliders in each widget header or click it in Edit mode for just its options. Cash flow supports 3, 6 or 12 months, bars or lines and three color palettes. Edit mode leaves one spare drop row. **Create** opens Sales & expenses in a new tab. Choose **Customize** in Business summary to select and reorder up to four metrics, change the cash-flow period, and filter or limit both lists. Those preferences and **Chart of accounts → Columns** are saved per book in this browser. **Sales & expenses** links directly to recurring transactions. **Reports** links to Planning and Portfolio. Run `.venv/bin/python -B twenty/dashboard.py` once after installing the app in a new local workspace. Keep the configured dashboard identifier in data/accounting-home.json.

**Import data → Accounts and categories** lists the selected backup’s own categories. **Chart of accounts** shows the active book’s accounts. Sidebar links open tools and stay the same across different sets of accounts.

**Import data** browses the original files from configured local QuickBooks archives. Searches run within the selected file. The source remains read-only. The button to create a workspace uses the verified mapping. A row present in an original file is not necessarily a postable document. No live download is started by this screen.

**Invoices → Settings** opens the same Invoice branding page as the workspace gear. Choose Invoice defaults for terms and tax. See the [invoice workflow](../WORKSPACE.md#local-invoice-editor). The customer picker reads Twenty. Inline customer creation saves to the local book only and requires explicit linking to associate a CRM identity.

## How it fits together

- Twenty v2.70.0 provides the original app, workspace settings, CRM, sidebar and navigation modes. The [unmodified checkout](../upstream/twenty) is pinned to b2276f12b68a44cb4a2d326549bc32cd0988bc36. The runtime uses the corresponding official Docker release. See the [upstream license](https://github.com/twentyhq/twenty/blob/b2276f12b68a44cb4a2d326549bc32cd0988bc36/LICENSE) for the application exception and commercial files.
- **People** and **Companies** are the shared directory. One identity can be a customer and a vendor. The book keeps the stable object ID, accounting roles and a local fallback for unavailable names. On a fresh load, linked entries show current CRM names. When a book has unlinked imports, open its book selector and choose **Link book records**. Review the match explicitly. A name alone never merges records.
- All 14 Accounting links open [native Twenty tables](src/records/README.md). Filter, Sort and Options work like Companies. Transactions, Invoices and Bills include [document tools](../web/pages/invoices/workspace/README.md) on the list. Select a transaction name, amount or account name for actions. In Transactions, open **Options → Fields → Hidden Fields** and click the eye beside **Document** to show numbers. [Additional tools](../web/pages/list-tools/README.md) open inside the current page. Business overview stays a dashboard.
- The SDK provides the underlying records and layouts. The navigation installer replaces the accounting page shortcuts with view shortcuts. Run it after applying the SDK. Existing personal navigation stays separate.
- The specialized finance screens use the local React app in a Twenty iframe. They use Twenty UI 2.70.0 controls and Inter. The host shares the current light or dark theme with the local frames on load and whenever the theme changes. CRM and accounting use the same workspace preference. Accounting pages use the native navigation without a second shortcut rail. The finance-specific grids and forms are implemented locally. Home, AI and Settings remain in the native sidebar. Use the [standalone ledger](http://127.0.0.1:8317) for printing or downloads when the iframe sandbox restricts them.
- On a People, Companies or Opportunities record, select **Accounting** to find linked drafts and transactions. The full record and side panel both support this shortcut. A receipt inherits the invoice’s opportunity only when the entire payment applies to one deal.
- In **Sales & expenses**, choose **Create → Invoice from opportunity** to prefill an invoice. Review the person or company and a positive USD amount in whole cents before posting.
- Twenty stores CRM and read models in PostgreSQL. [Tryton](../tryton_engine/README.md) posts journal entries to a dedicated PostgreSQL database for each configured book. SQLite retains the local projection and document details. Legacy books can still use Python Accounting. The extension marks ledger objects as non-creatable and non-editable in the UI. A server-side publisher creates or updates matching rows after commits on the default local ledger and at launch. A failed refresh leaves the saved ledger intact. Use **Refresh views** or run `.venv/bin/python -B ledger_views.py` to retry. It never deletes rows or writes back to People and Companies. Manual deletions and restored or removed books require review.
- Two local API keys are stored with mode 0600. The Accounting lookup role reads Companies, People and Opportunities through `data/twenty.key`. The Ledger publisher role reads Company, Person and Opportunity for relations and can read and update Ledger entry and Ledger account through `data/twenty-ledger.key`. Keep global access and deletion disabled. Renew both one-year keys under **Settings → Developers**. The local CLI has been signed out.

## Local services

The dedicated Colima profile has 3 CPUs, 5 GiB memory and a 12 GiB virtual disk. The compose wrapper always targets colima-ledgerarchive. PostgreSQL and uploaded files use Docker volumes. Configuration secrets are in data/twenty.env with mode 0600. Preserve that file with the volumes and keep credentials out of version control. The book files live separately in data/workspaces.

From the project root, use the following to check or stop the CRM. Stop the ledger with Control-C in its own terminal. Stopping Colima releases the VM resources.

```sh
twenty/compose ps
twenty/compose stop
colima stop ledgerarchive
```

## Rebuilding the extension

Run the following from the project root. The checked-in npm lock installs the tools. The Twenty CLI requires yarn.lock to package the extension. Keep both locks in sync with package.json.

```sh
(cd web && npm ci && npm run build)
(cd twenty && npm ci && npm run typecheck && npm run build)
.venv/bin/python -B -m unittest -v
```

For a new local instance, install Colima and the Docker CLI with Compose, start the dedicated profile using the settings in start.command, then create data/twenty.env with independent random PG_PASSWORD, APP_SECRET and ENCRYPTION_KEY values. Never replace existing secrets. Start the instance with twenty/compose up -d --wait. Complete local onboarding at http://127.0.0.1:8325. Create a temporary installation key with the admin role in Settings → Developers. Run the commands below with that key supplied over standard input. Revoke it immediately after installation.

```sh
twenty/cli auth login --url http://127.0.0.1:8325 --name ledgerarchive --use --with-token
twenty/cli app apply --remote ledgerarchive --create --no-prune
twenty/cli auth logout --remote ledgerarchive
```

For a fresh workspace, enable the native sidebar for the new workspace using its ID, then reload the browser.

```sh
twenty/compose exec -T server node dist/command/command feature-flag:update -w "$WORKSPACE_ID" -f IS_CUSTOMIZABLE_SIDEBAR_ENABLED --value true
```

Use the generated accounting-home.json for the Overview dashboard. The fallback for older installations is in workspace.json. Create an API-key-only role named Accounting lookup, disable global record access, allow read access to only Company, Person and Opportunity, then create its separate lookup key. Create a separate Ledger publisher key with the scopes above, then run the publisher from the project root. The current Mac is already configured. Never install into a cloud workspace with these loopback URLs.

## Checking upstream before upgrades

Run `.venv/bin/python -B twenty/check-upstream.py --running --remote` from the project root. Omit both flags for an offline check. It compares the unmodified official checkout, Git submodule pin, SDK and UI packages, npm locks and Compose image. The optional checks compare running images and official release tags. The command never upgrades anything.

Keep invoice branding, delivery and the reminder worker in the local ledger and its web client. The Twenty extension embeds that UI. Twenty’s own email driver stays on logger. No provider credentials belong in Twenty metadata, the extension or its Docker environment.

The current checkout is shallow and pinned to a tag. For a future upgrade, back up the database, files and books first. Test with a separate copy of the stack. Fetch the selected official release tag explicitly, check out the tag and update the submodule pin, Compose image, extension SDK and engine range, web UI dependency and locks together. Check release notes and database migrations before starting the new services. Rebuild both clients. Verify permissions, dashboard widgets, company and people lookup, document posting, delivery and saved views before switching the working stack.

## Accounting folders

[Book navigation](book_navigation.py) provisions the underlying layouts. After native views are installed, [the app menu](app_menu.py) reuses the existing folders under All apps. Reports opens directly. Accounting includes bank transactions, reconciliation, chart of accounts, transactions and recurring activity. Sales & Get Paid and Expenses & Bills retain their document views. Customer Hub groups the standard Companies, People and Opportunities pins. Planning, Time and Alpha mode stay separate. Personal shortcuts and saved filters keep their IDs. Import data stays in Settings and Getting started. [Business.routes](business.py) provisions new workspaces after SDK installation. Three additional layouts reuse the local transaction controller with a fixed view parameter.

For an existing installation, apply the current extension with `--no-prune`, then run `.venv/bin/python -B twenty/book_navigation.py primary` from the project root. For a secondary workspace substitute the business ID. This also updates the Ledger publisher role. Recreate only the matching Twenty server with its existing Compose project and configuration. Keep extra-pages.json and record-lists.json with that workspace. Refresh the read models from the bound book before checking its lists.

### Sales, expenses and inventory

[Workflow navigation](workflow_navigation.py) extends the saved views during provisioning and upgrades. Sales & Get Paid contains Invoices, Payments received, Sales receipts and Products & services. Expenses & Bills contains Bills, Expenses and Bill payments. Import data opens directly under Accounting. The collapsed Alpha mode folder holds Estimates, Purchase orders, Estimates & orders, Opening inventory and Inventory counts. Upgrades reuse the app’s Inventory folder and keep existing view IDs, URLs, filters and records. Alpha is a navigation label. It does not change access permissions.

Six filtered views share two existing objects. View IDs derive from this workspace's base view ID. Two standalone page layouts use the standard book-scoped transaction controller. A full restart through compose refreshes the public routes. Keep the generated route maps with the corresponding workspace. [Document tools](document-tools.js) open accounting details directly for narrow transaction rows and imported source forms. CRM relation links, selection and modifier-clicks remain native. The narrow threshold follows Twenty UI MobileViewport.

Run the read-only checks with a local sample company, piping the launcher's one-time URL into the browser process without saving it.

```sh
.venv/bin/python -B -c 'from twenty.launch import sign_in_url; print(sign_in_url())' | node benchmarks/check_workflow_pages.mjs
```

Use SAMPLE_BOOK=0 with the QA workspace login to check imported estimates and purchase orders. Run benchmarks/check_migration_tools.py separately for writes in a disposable book.

### Transactions upgrade

The shared accounting object now uses `transaction` and `transactions`. Keep the existing object and field UUIDs. Follow the existing installation steps above for each workspace separately. The navigation upgrade retargets unchanged active invoice and bill review templates. Check custom workflows separately. External API consumers must switch from `/rest/ledgerEntries` to `/rest/transactions` and update GraphQL collection and relation names to `transactions`. The local publisher consults each workspace's route map for older installations.

---

[OwnBook](https://ownbook1.vercel.app/) · [Workspaces](https://ownbook1.vercel.app/docs/getting-started/workspaces) · [Report a problem](https://ownbook1.vercel.app/#report)
