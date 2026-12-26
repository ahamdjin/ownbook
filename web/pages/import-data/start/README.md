# Import start screen

[Start](index.tsx) shows company sources first. QuickBooks files and Xero are the first choices. Connected QuickBooks and OwnBook ZIP restore appear below them. [ProviderMark](ProviderMark.tsx) uses local paths from [Simple Icons](https://simpleicons.org/) v13 so offline users can identify the sources. The second group adds contacts, companies or products to the named workspace. The contacts shortcut brings this group to the top. Keep the destination visible whenever adding another action. [Styles](style.css) use Twenty theme values and stack the secondary actions when the panel narrows.

Recent imports lists up to three non-sample backups. **View all** includes samples and filters by status. Search matches company, provider, method, timestamp and backup ID. The last eight ID characters distinguish backups taken within the same minute. Select by full ID even when names match.

The [parent](../index.tsx) owns requests and keeps the history filters while the user reviews an import. The picker and row labels share `importStatus`. **Verified** describes the ledger check. Review still lists missing categories and warnings.

Getting Started opens this screen in Settings → Import data. In Twenty, the active workspace also offers contact and company spreadsheet imports. The parent checks the source frame and allows only People or Companies, then opens the native importer on the matching record list. Opening a preview does not complete onboarding.

---

[OwnBook](https://ownbook1.vercel.app/) · [Import help](https://ownbook1.vercel.app/docs/migration/troubleshooting) · [Report a problem](https://ownbook1.vercel.app/#report)
