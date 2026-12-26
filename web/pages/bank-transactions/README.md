# Bank transactions

Register displays bank activity through today for the selected account. Future transactions remain visible as Scheduled in the native list. Voids and scheduled movements do not change cash totals. Use the Voided tab to inspect cancelled rows. The register, native list, reconciliation and selection export share the per-account state from [book operations](../../../operations.py). Check balances against the underlying entries and use the import panel to preview a statement before writing.

[Register layout](style.css) arranges the balance, activity totals and filters. Use the shared Twenty inputs and tabs for register controls.

[Source](index.tsx)

## Modules

- [Import](import/README.md)

[Selection actions](selection.tsx) use the native row UUID for each transaction and account pair. Selection exports require every selected row to resolve in this book. A single eligible row can open the existing correction dialog. Voiding offsets the source entry and keeps both records. Never delete a generated bank row to change a posted balance.

Bank activity defaults to Date, Bank description, Spent, Received, From/To, Category and Status. Account, running balance, signed amount and document remain in Options. This is a posted register. Statement import still handles review and matching separately.

---

[OwnBook](https://ownbook1.vercel.app/) · [Bank register](https://ownbook1.vercel.app/docs/user-guide/register) · [Report a problem](https://ownbook1.vercel.app/#report)
