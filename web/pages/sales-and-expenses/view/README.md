# Transaction filters and display

[Controls](index.tsx) provides local display and filter choices only for the standalone book. The embedded workflow omits this control and ignores saved standalone display preferences. The main Accounting pages use [Twenty’s native record index](../../../../twenty/src/records/README.md) for all three menus.

[model.ts](model.ts) owns the shared invoice and bill status choices and matches local rows using their display type, status, party, posting account, inclusive dates, absolute amount in cents and active custom fields. Totals use all matching records before pagination. Collection and payment amounts use outstanding balances. Extra overdue totals overlap the corresponding open balances.

Display choices persist by book in this browser. Type and number remain the fixed entry link. Search and filters reset on reload. Page size limits rendered rows only. The local API still supplies the full book.

---

[OwnBook](https://ownbook1.vercel.app/) · [User guide](https://ownbook1.vercel.app/docs/user-guide/introduction) · [Report a problem](https://ownbook1.vercel.app/#report)
