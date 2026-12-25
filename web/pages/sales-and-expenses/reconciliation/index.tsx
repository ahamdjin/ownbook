import { Action } from "../../../ui";
import { R, dec } from "../../../format";

// A unique exact balance takes priority. Otherwise settle in due date order.
// Only prefill the existing editor. The user still reviews and submits it.
export function suggest(rows: R[], cents: number) {
  if (!Number.isSafeInteger(cents) || cents <= 0) return [];
  const exact = rows.filter((row) => row.balance === cents);
  const order =
    exact.length === 1
      ? exact
      : [...rows].sort(
          (a, b) =>
            (a.due || a.day).localeCompare(b.due || b.day) ||
            a.day.localeCompare(b.day) ||
            a.id - b.id,
        );
  const allocations = [];
  for (const row of order) {
    if (!cents) break;
    const use = Math.min(row.balance, cents);
    if (use > 0) {
      allocations.push({ id: row.id, amount: dec(use) });
      cents -= use;
    }
  }
  return allocations;
}

export function AllocationHelp({ rows, form, change }: any) {
  const cents = Math.round(Number(form.amount) * 100);
  if (!rows.length || !Number.isSafeInteger(cents) || cents <= 0) return null;
  return (
    <div className="between">
      <Action
        className="outline"
        onClick={() =>
          change({ autoApply: null, allocations: suggest(rows, cents) })
        }
      >
        {rows.filter((a: R) => a.balance === cents).length === 1
          ? "Match exact balance"
          : "Allocate earliest due first"}
      </Action>
      {!!form.allocations.length && (
        <Action
          className="link"
          onClick={() => change({ autoApply: null, allocations: [] })}
        >
          Clear allocations
        </Action>
      )}
    </div>
  );
}
