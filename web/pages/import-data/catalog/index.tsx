import { Action, Picker } from "../../../ui";
import { useRef, useState } from "react";
import { R } from "../../../format";

const labels = {
  name: "Product or service",
  rate: "Unit price",
  account: "Income account",
  unit: "Billing unit",
  taxable: "Taxable",
  description: "Description",
};
export function CatalogImport({
  book,
  bookId,
  api,
  saveAux,
  busy,
  standalone = false,
}: any) {
  const accounts = book.accounts.filter(
    (a: R) => a.role === "OPERATING_REVENUE",
  );
  const fileInput = useRef<HTMLInputElement>(null);
  const [body, setBody] = useState("");
  const [mapping, map] = useState<R>({});
  const [income, choose] = useState("");
  const [result, show] = useState<R>(null);
  const [ready, confirm] = useState(false);
  const [pending, wait] = useState(false);
  const [message, notify] = useState("");
  const [error, fail] = useState("");
  const reset = () => {
    confirm(false);
    notify("");
    fail("");
  };
  async function preview(text: string, columns?: R) {
    reset();
    wait(true);
    try {
      const res = await api("/" + bookId + "/preview", {
        op: "importProducts",
        body: text,
        income,
        mapping: columns,
      });
      map(res.mapping);
      show(res);
      confirm(!res.errors.length);
    } catch (e) {
      fail(e.message);
    } finally {
      wait(false);
    }
  }
  const form = (
    <>
      {!standalone && (
        <p>
          Add up to 1,000 items to {book.company.name}. Existing products,
          transactions and stock levels stay unchanged.
        </p>
      )}
      <label className="catalog-upload">
        Catalog CSV
        <input
          ref={fileInput}
          type="file"
          accept=".csv,text/csv"
          disabled={pending || busy}
          onChange={async (e) => {
            const file = e.target.files?.[0];
            if (!file) return;
            reset();
            show(null);
            setBody("");
            wait(true);
            try {
              if (file.size > 2000000) throw Error("Choose a CSV up to 2 MB.");
              const text = new TextDecoder("utf-8", { fatal: true }).decode(
                await file.arrayBuffer(),
              );
              setBody(text);
              await preview(text);
            } catch (e) {
              fail(e.message);
            } finally {
              wait(false);
            }
          }}
        />
      </label>
      {!result && standalone && (
        <p className="destination-note">
          Use a UTF-8 CSV up to 2 MB with a name and rate for each item. You can
          match columns before saving.
        </p>
      )}
      {pending && <p role="status">Checking your file…</p>}
      {result && (
        <>
          <h3>
            Match columns · {result.count} {result.count === 1 ? "row" : "rows"}
          </h3>
          <div className="pair">
            {Object.entries(labels).map(([key, label]) => (
              <label key={key}>
                {label}
                <Picker
                  aria-label={label + " column"}
                  disabled={pending || busy}
                  value={String(mapping[key] ?? "")}
                  onChange={(e) => {
                    reset();
                    const next = { ...mapping };
                    if (e.target.value === "") delete next[key];
                    else next[key] = Number(e.target.value);
                    map(next);
                  }}
                >
                  <option value="">
                    {key === "name" || key === "rate"
                      ? "Select column"
                      : key === "account"
                        ? "Use default"
                        : "Skip"}
                  </option>
                  {result.headers.map((name: string, i: number) => (
                    <option key={i} value={String(i)}>
                      {i + 1 + " · " + name}
                    </option>
                  ))}
                </Picker>
              </label>
            ))}
          </div>
          <label>
            Default income account
            <Picker
              aria-label="Default income account"
              value={income}
              disabled={pending || busy}
              onChange={(e) => {
                reset();
                choose(e.target.value);
              }}
            >
              <option value="">Select for blank accounts</option>
              {accounts.map((a: R) => (
                <option key={a.id} value={String(a.id)}>
                  {a.name}
                </option>
              ))}
            </Picker>
          </label>
          <p>
            Missing units default to Item. Blank tax flags default to
            non-taxable. Use 0 for variable pricing.
          </p>
          {ready && (
            <>
              {!!result.ignored.length && (
                <p>Excluded columns · {result.ignored.join(", ")}</p>
              )}
              <div className="scroll">
                <table>
                  <caption>
                    {result.count > 10
                      ? "Preview of the first 10 items"
                      : "Preview"}
                  </caption>
                  <thead>
                    <tr>
                      <th>Name</th>
                      <th>Price</th>
                      <th>Unit</th>
                      <th>Taxable</th>
                      <th>Income account</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.preview.map((v: R) => (
                      <tr key={v.name}>
                        <td>{v.name}</td>
                        <td>{v.rate}</td>
                        <td>{v.unit}</td>
                        <td>{v.taxable ? "Yes" : "No"}</td>
                        <td>
                          {accounts.find((a: R) => a.id === v.account)?.name}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          {!ready && !!result.errors.length && (
            <div role="alert">
              {result.errors.slice(0, 10).map((x: string, i: number) => (
                <p key={i}>{x}</p>
              ))}
              {result.errors.length > 10 && (
                <p>{result.errors.length - 10} more issues</p>
              )}
            </div>
          )}
          <div
            className="doc-actions"
            style={{ display: "flex", gap: 8, marginTop: 12 }}
          >
            <Action
              disabled={pending || busy}
              className="outline"
              onClick={() => preview(body, mapping)}
            >
              Check rows
            </Action>
            {ready && (
              <Action
                className="primary"
                disabled={pending || busy}
                onClick={async () => {
                  const saved = await saveAux({
                    op: "importProducts",
                    body,
                    mapping,
                    income,
                  });
                  if (saved) {
                    reset();
                    show(null);
                    setBody("");
                    if (fileInput.current) fileInput.current.value = "";
                    notify(
                      saved.id.length +
                        (saved.id.length === 1
                          ? " catalog item imported."
                          : " catalog items imported."),
                    );
                  }
                }}
              >
                Import {result.count} {result.count === 1 ? "item" : "items"}
              </Action>
            )}
          </div>
        </>
      )}
      {pending && <p role="status">Checking file…</p>}
      {message && <p role="status">{message}</p>}
      {error && <p role="alert">{error}</p>}
    </>
  );
  return standalone ? (
    <>
      <div className="import-heading">
        <h2>Products and services</h2>
        <p>
          Add up to 1,000 items to <strong>{book.company.name}</strong>.
          Existing products, transactions and stock levels stay unchanged.
        </p>
      </div>
      {form}
    </>
  ) : (
    <details className="backup-summary">
      <summary>Import products and services from CSV</summary>
      {form}
    </details>
  );
}
