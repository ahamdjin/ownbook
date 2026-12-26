# Reports

Reports selects financial reports and filters. Check the reporting dates and underlying totals before adjusting display formatting. Custom report controls have a separate folder. [Report periods](period.ts) belong to the active book and Reports tab. Leave the base book intact when running a report. Reset the period on navigation and book replacement so late responses cannot change another tab.

For imported fiscal years, the general ledger uses the posted journal balance and period activity. The trial balance and balance sheet use the source presentation with any carried earnings.

[Source](index.tsx)

## Modules

- [Custom](custom/README.md)


[Report definitions](../../../twenty/records.py) supply both the list and the picker. The [book endpoint](../../../app.py) returns each title with its book-specific record ID, including after date changes. Selecting a row opens the corresponding report in the current worksheet. Keep the ID as the link when changing the display or reordering the directory.

---

[OwnBook](https://ownbook1.vercel.app/) · [Reports](https://ownbook1.vercel.app/docs/user-guide/reports) · [Report a problem](https://ownbook1.vercel.app/#report)
