# OwnBook onboarding

[Empty workspace setup](empty-workspace.cjs) skips the example-record phase in the pinned server before signup. It checks both the original and installed hashes and stops on an unreviewed version. [Business provisioning](../business.py) checks for active and deleted records before installing the accounting extension. It never cleans existing workspaces. The accounting dashboard and workflow templates are installed separately.

The main drawer and /getting-started route use Twenty 2.70.0's GettingStartedSidebarCard, GettingStartedPage, StepStack, StepCard and snooze controls. Settings → Getting started remains the way back after dismissal. The resume link clears snooze and hide, keeping completed steps.

[install.cjs](install.cjs) runs before [the settings installer](../settings/install.cjs) through the Compose wrapper. It checks original hashes and writes new named copies. Only the two onboarding consumers use local progress. Billing, trial state, upstream files and the original GraphQL services stay unchanged. Review both pinned chunks on upgrades.

Each workspace has a separate localhost origin. The browser saves step IDs, selection and dismissal in localStorage per origin. This is browser-local guidance, never evidence that data migrated. Review steps count when their book data loads or the user marks them done. Verification requires a successful Check book response. The existing frame message handler validates origin and source. Other browser profiles start fresh.

Run `node benchmarks/check_onboarding.mjs` from the root against the local sample workspace. It uses a disposable browser and checks navigation, progress, verification, hide, snooze and resume. It does not submit a migration.

## Import your data

The native card opens Settings → Import data. Import books uses the standard order. Import contacts & companies uses ?section=contacts to show spreadsheets first. The old Accounting URL remains available for bookmarks and the main drawer hides that shortcut. The same start screen is available inside Settings. Import contacts and Import companies invoke Twenty’s own spreadsheet dialog with the person or company object. An import map keeps the pinned command module shared between onboarding and the normal record commands. Recheck its hash and hook on upgrades.

Opening a picker or preview never finishes this step. A successful nonempty spreadsheet submission, workspace creation from a verified source, or manual acknowledgement completes it. The older explore-only flag does not count. Browser checks preview synthetic CSV files and stop before writing records.

## Native accounting list integration

The installer shares Twenty’s own table filter, selection rule, selected count and first selected ID with [document tools](../document-tools.js). The accounting frame receives only the list and selection results. It never receives the Apollo client or its credentials. Filtered totals request IDs in a stable order through the native query builder. The advanced picker and selected filter labels share the same page-specific names as Filter, Sort and Options.

The installer checks pinned assets and fails if an expected hook changes. On an upgrade review the hooks against the matching Twenty sources, then run the [accounting interaction tests](../../benchmarks/check_accounting_interactions.mjs), including Back, Reset and offscreen selection.

---

[OwnBook](https://ownbook1.vercel.app/) · [Quickstart](https://ownbook1.vercel.app/docs/getting-started/quickstart) · [Report a problem](https://ownbook1.vercel.app/#report)
