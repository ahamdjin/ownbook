# Recurring

Recurring manages scheduled transaction templates. Check the next due date and verify pause and resume across reloads. Invoice payment reminders have [their own settings](../../settings/invoicing/reminders/README.md).

[Source](index.tsx)

The schedule editor and native list both use the book snapshot's total for one occurrence. Changing the next date or pausing a template does not change that amount.

Posting requires **Schedule actions → Post due entry**. A due date alone never posts a transaction in the current local app. Pausing disables posting. Resuming keeps the next date. The [book operation](../../../operations.py) checks that the template is active and due, posts one occurrence, records its date and advances the schedule in the same transaction. A later overdue occurrence requires another action.

---

[OwnBook](https://ownbook1.vercel.app/) · [Recurring transactions](https://ownbook1.vercel.app/docs/user-guide/recurring) · [Report a problem](https://ownbook1.vercel.app/#report)
