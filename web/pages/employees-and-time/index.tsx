import { Workforce } from "../../preservation/Workforce";
import type { R } from "../../format";

export function EmployeesAndTime({
  book,
  find,
  inPeriod,
}: {
  book: R;
  find: (values: string[]) => boolean;
  inPeriod: (date: string) => boolean;
}) {
  if (!book.workforceSummary)
    return (
      <p className="empty">
        No employees or time entries imported for this book.
      </p>
    );
  return (
    <Workforce
      data={book.workforceSummary}
      employees={book.sourceEmployees || []}
      time={(book.sourceTime || []).filter(
        (entry: R) => !entry.day || inPeriod(entry.day),
      )}
      find={find}
    />
  );
}
