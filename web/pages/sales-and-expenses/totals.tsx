import { isActiveDocument } from "../../shared/transactions";
import { InlineAction } from "../../ui";
type Doc = Record<string, any>;
type Props = {
  items: Doc[];
  today: string;
  usd: (n: number) => string;
  select: (filter: string) => void;
  active: string;
};
// Split posted value into what remains due and the amounts applied to documents.
// No assumption that an applied payment was deposited in a bank.
export function DocumentTotals({ items, today, usd, select, active }: Props) {
  const totals = documentTotals(items, today);
  function group(
    label: string,
    first: [string, string, number],
    second: [string, string, number],
  ) {
    const total = first[2] + second[2];
    return (
      <section className="aging-group">
        <div className="aging-title">
          {usd(total)} {label}
        </div>
        <div className="aging-segments">
          {[first, second].map(([name, filter, value]) => (
            <InlineAction
              key={filter}
              aria-pressed={active === filter}
              onClick={() => select(active === filter ? "All" : filter)}
            >
              <strong>{usd(value)}</strong>
              <span>{name}</span>
            </InlineAction>
          ))}
        </div>
        <div className="aging-bar" aria-hidden="true">
          {total > 0 && (
            <>
              <div style={{ width: (first[2] / total) * 100 + "%" }} />
              <div style={{ width: (second[2] / total) * 100 + "%" }} />
            </>
          )}
        </div>
      </section>
    );
  }
  return (
    <div className="aging">
      {group(
        "Unpaid",
        ["Overdue", "Overdue", totals.overdue],
        ["Not due yet", "Not due yet", totals.open],
      )}
      {group(
        items.some((a) => a.links.some((link) => link.label))
          ? "Payments and credits applied"
          : "Payments applied",
        ["Partial payments", "Partial payments", totals.partial],
        ["Paid in full", "Paid", totals.paid],
      )}
    </div>
  );
}

export function documentTotals(items: Doc[], today: string) {
  const totals = { overdue: 0, open: 0, partial: 0, paid: 0 };
  for (const a of items) {
    if (!isActiveDocument(a)) continue;
    if (a.balance)
      totals[a.due && a.due < today ? "overdue" : "open"] += a.balance;
    const applied = a.links.reduce((sum, link) => sum + link.amount, 0);
    totals[a.balance ? "partial" : "paid"] += applied;
  }
  return totals;
}
