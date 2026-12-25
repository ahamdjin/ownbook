# Recurring

Recurring manages scheduled transaction templates. Check the next due date and verify pause and resume across reloads. Invoice payment reminders have [their own settings](../../settings/invoicing/reminders/README.md).

[Source](index.tsx)

The schedule editor and native list both use the book snapshot's total for one occurrence. Changing the next date or pausing a template does not change that amount.
