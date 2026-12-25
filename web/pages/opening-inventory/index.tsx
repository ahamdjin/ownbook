import { StockCounts } from "./counts";
import { StockTable } from "../../preservation/OpeningStock";
import type { R } from "../../format";
export function OpeningInventory({
  book,
  find,
  saveAux,
  busy,
  open,
}: {
  saveAux: any;
  busy: boolean;
  open: any;
  book: R;
  find: (values: string[]) => boolean;
}) {
  if (!book.openingStock?.length)
    return (
      <p className="empty">No opening inventory imported for this book.</p>
    );
  return (
    <>
      <p>
        QuickBooks inventory as of {book.openingStock[0].day}. This snapshot
        excludes changes after import.
      </p>
      <StockCounts {...{ book, saveAux, busy, open }} />
      <StockTable
        rows={book.openingStock.filter((r: R) => find([r.name, r.sku, r.id]))}
      />
    </>
  );
}
