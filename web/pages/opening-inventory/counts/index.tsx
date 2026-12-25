import { Action, Picker, TextField } from "../../../ui";
import { useState } from "react";
import { R } from "../../../format";

export function StockCounts({ book, saveAux, busy, open, expanded }: any) {
  const [id, select] = useState("");
  const [rows, set] = useState([{ warehouse: "", quantity: "" }]);
  const [note, reason] = useState("");
  const [notice, show] = useState("");
  const item = book.stockPosition?.find((x: R) => x.id === id);
  const history = (book.stockCounts || []).filter((x: R) => x.item === id);
  const reset = () => {
    set([{ warehouse: "", quantity: "" }]);
    reason("");
    show("");
  };
  if (!book.stockPosition?.length) return null;
  return (
    <details className="backup-summary" open={expanded}>
      <summary>Check warehouse counts</summary>
      <p>
        Compare the total across warehouses with opening stock plus linked
        purchase bills. Sales and other stock movements are excluded. Counts are
        saved for review and never post a journal entry.
      </p>
      <label>
        Product
        <Picker
          aria-label="Count product"
          disabled={busy}
          value={id}
          onChange={(e) => {
            select(e.target.value);
            reset();
          }}
        >
          <option value="">Select product</option>
          {book.stockPosition.map((x: R) => (
            <option key={x.id} value={x.id}>
              {x.name + " · " + (x.sku || x.id)}
            </option>
          ))}
        </Picker>
      </label>
      {item && (
        <>
          <p>
            Opening quantity {item.quantity} · Tracked quantity {item.tracked} ·
            Tracked cost USD {item.trackedValue}
          </p>
          {item.purchases.map((x: R, i: number) => (
            <Action
              className="link"
              key={i}
              onClick={() =>
                open("detail", { a: book.acts.find((a: R) => a.id === x.id) })
              }
            >
              {x.number} · {x.day} · +{x.qty}
            </Action>
          ))}
          {item.day > book.today ? (
            <p role="status">
              The opening balance is dated {item.day}. You can save a count from
              that date.
            </p>
          ) : (
            <>
              {rows.map((row, i) => (
                <div className="pair" key={i}>
                  {["warehouse", "quantity"].map((k) => (
                    <label key={k}>
                      {k === "warehouse" ? "Warehouse" : "Counted quantity"}
                      <TextField
                        value={row[k]}
                        disabled={busy}
                        type={k === "warehouse" ? "text" : "number"}
                        min={k === "quantity" ? 0 : undefined}
                        step={k === "quantity" ? "0.0001" : undefined}
                        onChange={(e) => {
                          show("");
                          set(
                            rows.map((r, n) =>
                              n === i ? { ...r, [k]: e.target.value } : r,
                            ),
                          );
                        }}
                      />
                    </label>
                  ))}
                  {rows.length > 1 && (
                    <Action
                      disabled={busy}
                      onClick={() => set(rows.filter((_, n) => n !== i))}
                    >
                      Remove
                    </Action>
                  )}
                </div>
              ))}
              <Action
                disabled={busy}
                onClick={() => set([...rows, { warehouse: "", quantity: "" }])}
              >
                Add warehouse
              </Action>
              <label>
                Count notes
                <TextField
                  value={note}
                  disabled={busy}
                  onChange={(e) => reason(e.target.value)}
                />
              </label>
              <Action
                className="primary"
                disabled={
                  busy || rows.some((r) => !r.warehouse.trim() || !r.quantity)
                }
                onClick={async () => {
                  const result = await saveAux({
                    op: "stockCount",
                    item: id,
                    locations: rows,
                    note,
                  });
                  if (result) {
                    reset();
                    show("Count saved for review.");
                  }
                }}
              >
                Save count
              </Action>
              {notice && <p role="status">{notice}</p>}
            </>
          )}
          {history.map((count: R) => (
            <details key={count.id}>
              <summary>
                {count.day} · Counted {count.counted} · Difference{" "}
                {count.difference}
              </summary>
              <p>Tracked at count · {count.tracked}</p>
              {Object.entries(count.locations).map(([name, qty]) => (
                <p key={name}>
                  {name} · {String(qty)}
                </p>
              ))}
              <p>{count.note}</p>
            </details>
          ))}
        </>
      )}
    </details>
  );
}
