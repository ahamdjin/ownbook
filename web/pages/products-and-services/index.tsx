import { Action, TextField } from "../../ui";
import { useState } from "react";
import { IconPlus } from "twenty-ui/icon";
import { R } from "../../format";
import { ProductFields, Sheet, freshLine } from "../invoices/editor";
import { CatalogImport } from "../import-data/catalog";

export function Products({
  book,
  bookId,
  api,
  busy,
  saveAux,
  error,
  err,
}: any) {
  const [panel, setPanel] = useState<R>(null);
  const [search, find] = useState("");
  const [limit, more] = useState(50);
  const revenue = book.accounts.filter(
    (a: R) => a.role === "OPERATING_REVENUE",
  );
  const rows = book.products.filter((p: R) =>
    [p.name, p.description, p.unit]
      .join(" ")
      .toLowerCase()
      .includes(search.trim().toLowerCase()),
  );
  const edit = (item: R) => {
    err("");
    setPanel(item);
  };
  async function save() {
    if (await saveAux({ op: "product", product: panel })) edit(null);
  }
  return (
    <>
      <div className="between">
        <h2>Products & services · {rows.length}</h2>
        <Action
          className="primary"
          disabled={busy || !revenue.length}
          onClick={() => edit({ ...freshLine(revenue[0]?.id), name: "" })}
        >
          <IconPlus />
          New product or service
        </Action>
      </div>
      <p>
        {book.company.name} · These items appear in the product picker on
        invoices.
      </p>
      {!revenue.length && (
        <p role="status">
          Create an income account in Chart of accounts to add products.
        </p>
      )}
      <CatalogImport {...{ book, bookId, api, busy, saveAux }} />
      <div className="between">
        <TextField
          aria-label="Search products and services"
          placeholder="Search products and services"
          value={search}
          onChange={(e) => {
            find(e.target.value);
            more(50);
          }}
        />
      </div>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Product or service</th>
              <th>Description</th>
              <th>Unit</th>
              <th className="right">Unit price</th>
              <th>Income account</th>
              <th>Taxable</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, limit).map((p: R) => (
              <tr key={p.id}>
                <td>
                  <Action className="link" onClick={() => edit({ ...p })}>
                    {p.name}
                  </Action>
                </td>
                <td>{p.description || "—"}</td>
                <td>{p.unit}</td>
                <td className="right">
                  {Number(p.rate).toLocaleString("en-US", {
                    style: "currency",
                    currency: "USD",
                    maximumFractionDigits: 4,
                  })}
                </td>
                <td>
                  {book.accounts.find(
                    (a: R) => String(a.id) === String(p.account),
                  )?.name || "—"}
                </td>
                <td>{p.taxable ? "Yes" : "No"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length && (
        <p className="empty">
          {search
            ? "No matching items."
            : "Add a product or service here, or import your catalog from CSV."}
        </p>
      )}
      {rows.length > limit && (
        <Action onClick={() => more(limit + 50)}>Show more</Action>
      )}
      {panel && (
        <Sheet
          title={
            panel.id ? "Edit product or service" : "New product or service"
          }
          close={() => edit(null)}
          submit="Save"
          {...{ save, busy, error }}
        >
          <ProductFields
            panel={panel}
            panelChange={(v: R) => setPanel({ ...panel, ...v })}
            revenue={revenue}
          />
        </Sheet>
      )}
    </>
  );
}
