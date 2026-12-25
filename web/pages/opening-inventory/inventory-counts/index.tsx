import { StockCounts } from "../counts";
import { R } from "../../../format";
export function InventoryCounts({
  book,
  ...props
}: {
  book: R;
  [key: string]: any;
}) {
  return (
    <>
      <div className="between">
        <h2>Inventory counts</h2>
        <span>Alpha · {book.company.name}</span>
      </div>
      {book.stockPosition?.length ? (
        <StockCounts book={book} {...props} expanded />
      ) : (
        <p role="status">
          No opening quantities are available. Import QuickBooks inventory
          through Import data to compare warehouse counts. A product catalog
          alone has no stock quantities.
        </p>
      )}
      {!!book.stockCounts?.length && (
        <>
          <h3>Count history</h3>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Product</th>
                  <th className="right">Quantity on hand</th>
                  <th className="right">Counted</th>
                  <th className="right">Difference</th>
                </tr>
              </thead>
              <tbody>
                {book.stockCounts.map((c: R) => (
                  <tr key={c.id}>
                    <td>{c.day}</td>
                    <td>
                      {book.stockPosition.find((p: R) => p.id === c.item)
                        ?.name || c.item}
                    </td>
                    <td className="right">{c.tracked}</td>
                    <td className="right">{c.counted}</td>
                    <td
                      className="right"
                      style={{
                        color:
                          Number(c.difference) > 0
                            ? "var(--in)"
                            : Number(c.difference) < 0
                              ? "var(--out)"
                              : undefined,
                      }}
                    >
                      {c.difference}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
