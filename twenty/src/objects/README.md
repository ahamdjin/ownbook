# Ledger projections

[Ledger accounts](ledgerAccount.object.ts) and [transactions](transaction.object.ts) describe workspace records for viewing account balances and transactions. Accounting writes go through the book service. When changing a field inspect [ledger_views.py](../../../ledger_views.py), saved view columns and CRM relationships together.

The entry label uses the party name, then the description, then the transaction type. The existing name field holds the document number for search and workflow references. Money in and Money out are nullable currency fields. A dated net bank posting populates one side with its signed value. Money out stays negative so that native filters and sorts match the displayed amount. Internal transfers, future entries and voided entries leave both sides empty. Outstanding is separate from cash.

The ten additional native accounting lists use [shared record definitions](../records/README.md).

---

[OwnBook](https://ownbook1.vercel.app/) · [Developer guide](https://ownbook1.vercel.app/docs/developers/introduction) · [Report a problem](https://ownbook1.vercel.app/#report)
