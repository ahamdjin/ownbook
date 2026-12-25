import { canCorrect, canVoid } from "../../shared/transactions";
import { bankState } from "../../movement";
import { numberOf } from "../../format";
import { Action } from "../../ui";
import { useSelection } from "../list-tools/selection";
import { csv, total, R } from "../../workflow-format";
import { launch } from "../../host";

export function BankSelection({ book }: { book: R }) {
  const movements = (book.acts as R[]).flatMap((a) =>
    Object.entries(a.bankRows || {})
      .filter(([, account]) => total(a, Number(account)) !== 0)
      .map(([id, account]) => ({ id, a, account: Number(account) })),
  );
  const { rows, message } = useSelection(movements, (row) => row.id);
  if (message)
    return (
      <div className="doc-row" role="status">
        {message}
      </div>
    );
  const count = rows.length;
  if (!count) return null;
  const { id, a } = rows[0];
  const download = () =>
    csv("register", [
      [
        "Date",
        "Description",
        "From/To",
        "Account",
        "Amount",
        "Document",
        "Status",
      ],
      ...rows.map(({ a, account }) => [
        a.day,
        a.bankDescriptions?.[account] || a.detail.description || a.ref,
        a.party,
        book.accounts.find((b: R) => b.id === account)?.name,
        total(a, account) / 100,
        numberOf(a),
        bankState(a, account, book.today),
      ]),
    ]);
  return (
    <div className="doc-row">
      <span>{count} selected</span>
      <div className="doc-actions">
        {count === 1 && (
          <Action onClick={() => launch("bank-detail", id)}>
            View transaction
          </Action>
        )}
        <Action onClick={download}>Export CSV</Action>
        {count === 1 &&
          (canVoid(a) ? (
            <Action
              style={{ color: "var(--out)" }}
              onClick={() => launch("bank-void", id)}
            >
              Void transaction
            </Action>
          ) : (
            <span title={a.correctionBlock}>{canCorrect(a) ? "Cleared · review details" : "Protected entry"}</span>
          ))}
      </div>
    </div>
  );
}
