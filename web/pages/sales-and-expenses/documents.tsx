import { canPay, hasImportedQuantity } from "../../shared/transactions";
import { Checkbox, InlineAction, Action } from "../../ui";
import { SignedMoney, numberOf } from "../../format";
import {
  FieldValues,
  exportFields,
  entriesFor,
} from "../../settings/custom-fields/values";
import { InvoicePaper } from "../invoices/preview";
import { useEffect, useState } from "react";
import { csv } from "../../workflow-format";
import { IconArrowDown, IconArrowUp } from "twenty-ui/icon";

type Row = Record<string, any>;
export function DocumentList({
  definitions,
  items,
  kind,
  openDetail,
  pay,
  limit,
  more,
  today,
  status,
  usd,
  dt,
}: {
  definitions: Row[];
  items: Row[];
  kind: "Invoice" | "Bill";
  openDetail: (row: Row) => void;
  pay: (row: Row) => void;
  limit: number;
  more: () => void;
  today: string;
  status: (row: Row, today: string) => string;
  usd: (cents: number) => string;
  dt: (date: string) => string;
}) {
  const [sort, setSort] = useState({ key: "day", direction: -1 });
  const [selected, select] = useState<number[]>([]);
  const customer = kind === "Invoice";
  const visible = definitions.filter(
    (f) =>
      f.active &&
      f.column &&
      (f.kinds.includes(kind) ||
        f.kinds.includes(customer ? "Customer" : "Vendor")),
  );
  const columns = documentColumns(kind);
  function value(a: Row) {
    if (sort.key.startsWith("field:"))
      return entriesFor(a)[sort.key.slice(6)]?.value || "";
    if (sort.key === "number") return numberOf(a);
    if (sort.key === "status") return status(a, today);
    return a[sort.key] ?? "";
  }
  const sorted = [...items].sort((a, b) => {
    const left = value(a),
      right = value(b);
    return (
      sort.direction *
      (typeof left === "number"
        ? left - right
        : String(left).localeCompare(String(right), "en", {
            numeric: true,
            sensitivity: "base",
          }))
    );
  });
  const shown = sorted.slice(0, limit);
  const picked = shown.filter((a) => selected.includes(a.id));
  const all = picked.length === shown.length;
  const totalDue = picked.reduce((total, a) => total + a.balance, 0);
  const exportRows = () =>
    exportDocuments(kind, picked, definitions, today, status);
  return (
    <div className="scroll document-list">
      {picked.length > 0 && (
        <div className="batch-toolbar">
          <strong>{picked.length} selected</strong>
          <span>
            Balance due <SignedMoney value={totalDue} kind={kind} />
          </span>
          <Action onClick={exportRows} className="outline">
            Export selected to CSV
          </Action>
          <Action onClick={() => select([])}>Clear selection</Action>
        </div>
      )}
      <table aria-label={kind + "s"}>
        <thead>
          <tr>
            <th className="choose-doc">
              <Checkbox
                aria-label={"Select all visible " + kind.toLowerCase() + "s"}
                checked={all}
                indeterminate={!!picked.length && !all}
                onCheckedChange={() => select(all ? [] : shown.map((a) => a.id))}
              />
            </th>
            {[
              ...columns,
              ...visible.map((f) => ["field:" + f.id, f.label]),
            ].map(([key, label]) => (
              <th
                key={key}
                scope="col"
                className={["total", "balance"].includes(key) ? "right" : ""}
                aria-sort={
                  sort.key === key
                    ? sort.direction === 1
                      ? "ascending"
                      : "descending"
                    : "none"
                }
              >
                <InlineAction
                  onClick={() =>
                    setSort({
                      key,
                      direction: sort.key === key ? -sort.direction : 1,
                    })
                  }
                >
                  {label}
                  {sort.key === key &&
                    (sort.direction === 1 ? (
                      <IconArrowUp />
                    ) : (
                      <IconArrowDown />
                    ))}
                </InlineAction>
              </th>
            ))}
            <th scope="col" className="right">
              Action
            </th>
          </tr>
        </thead>
        <tbody>
          {shown.map((a) => {
            const state = status(a, today);
            return (
              <tr
                key={a.id}
                data-picked={selected.includes(a.id)}
                onClick={() => openDetail(a)}
              >
                <td className="choose-doc" onClick={(e) => e.stopPropagation()}>
                  <Checkbox
                    aria-label={"Select " + numberOf(a)}
                    checked={selected.includes(a.id)}
                    onCheckedChange={(checked) =>
                      select(
                        checked
                          ? [...selected, a.id]
                          : selected.filter((i) => i !== a.id),
                      )
                    }
                  />
                </td>
                <td>{dt(a.day)}</td>
                <td>
                  <InlineAction className="doc-number" title={numberOf(a)}>
                    {numberOf(a)}
                  </InlineAction>
                </td>
                <td title={a.party}>{a.party}</td>
                <td>{dt(a.due)}</td>
                <td className="right">
                  <SignedMoney value={a.total} kind={kind} />
                </td>
                <td className="right strong">
                  <SignedMoney value={a.balance} kind={kind} />
                </td>
                <td>
                  <span className="doc-state" data-state={state}>
                    {state}
                  </span>
                </td>
                {visible.map((f) => (
                  <td className="cf-cell" key={f.id}>
                    {entriesFor(a)[f.id]?.value || "—"}
                  </td>
                ))}
                <td className="right" onClick={(e) => e.stopPropagation()}>
                  {canPay(a) && (
                    <InlineAction
                      className="view-document"
                      onClick={() => openDetail(a)}
                    >
                      View
                    </InlineAction>
                  )}
                  <Action
                    className="link"
                    onClick={() => (canPay(a) ? pay(a) : openDetail(a))}
                  >
                    {canPay(a)
                      ? a.detail.foreignTotal
                        ? "Settle " + a.detail.currency
                        : customer
                          ? "Receive payment"
                          : "Pay bill"
                      : "View details"}
                  </Action>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <div className="doc-count">
        1–{shown.length} of {items.length}
      </div>
      {items.length > limit && (
        <Action className="more" onClick={more}>
          Show more
        </Action>
      )}
    </div>
  );
}

// The Twenty frame disallows print dialogs. Open a clean same-origin document
// for the browser's Print / Save as PDF command without changing the active book.
export function PrintDocument({ api, params, dt, usd, status }: any) {
  const [book, setBook] = useState<Row>();
  const [error, setError] = useState("");
  useEffect(() => {
    const key = params.get("book");
    if (!/^[a-f0-9]{32}$/.test(key)) return setError("Invalid book.");
    api("/" + key)
      .then(setBook)
      .catch((e: Error) => setError(e.message));
  }, []);
  if (!book) return <main>{error || "Opening document…"}</main>;
  const a = book.acts.find((r: Row) => r.id === Number(params.get("print")));
  if (!a || !["Invoice", "Bill"].includes(a.kind))
    return <main>Document unavailable.</main>;
  const party = book.contacts.find((p: Row) => p.id === a.contact);
  if (a.kind === "Invoice" && !a.imported) {
    // Older local invoices predate the pricing snapshot. Keep their posted
    // amounts and use current branding without inventing terms or discounts.
    const lines = a.detail.items.map((r: Row) => ({
      ...r,
      qty: r.qty ?? 1,
      rate: r.rate ?? r.foreignAmount ?? r.amount,
      taxable: r.taxable ?? true,
    }));
    const i = a.detail.invoice ?? {
      branding: book.invoiceSettings,
      number: numberOf(a),
      customer: a.party,
      billing: party?.address,
      email: party?.email,
      instructions: book.invoiceSettings.instructions,
      pricing: {
        gross: lines.map((r: Row) =>
          Math.round(Number(r.foreignAmount ?? r.amount) * 100),
        ),
        subtotal: (a.detail.foreignTotal ?? a.total) - (a.detail.tax || 0),
        tax: a.detail.tax,
        total: a.detail.foreignTotal ?? a.total,
      },
    };
    const payments = a.links.map((l: Row) =>
      a.detail.foreignTotal
        ? {
            ...l,
            amount: book.acts.find((x: Row) => x.id === l.id)?.detail
              .foreignPaid,
          }
        : l,
    );
    return (
      <main className="inv-print">
        <p className="print-help">
          Use {navigator.platform.startsWith("Mac") ? "⌘P" : "Ctrl+P"} to print
          or save as PDF.
        </p>
        <InvoicePaper
          bookId={params.get("book")}
          company={book.company.name}
          branding={i.branding}
          fields={a.detail.custom}
          invoice={i}
          customer={i.customer}
          items={lines}
          day={a.day}
          due={a.due}
          pricing={i.pricing}
          currency={a.detail.currency}
          taxRate={a.detail.taxRate}
          state={status(a, book.today)}
          balance={a.foreignRemaining ?? a.balance}
          payments={payments}
        />
      </main>
    );
  }
  return (
    <main className="print-document">
      <p className="print-help">
        Use {navigator.platform.startsWith("Mac") ? "⌘P" : "Ctrl+P"} to print or
        save as PDF.
      </p>
      <h1>
        {a.kind} {numberOf(a)}
      </h1>
      <h2>{book.company.name}</h2>
      <p>
        {dt(a.day)} · Due {dt(a.due)} · {status(a, book.today)}
      </p>
      <h3>{a.kind === "Invoice" ? "Bill to" : "Vendor"}</h3>
      <strong>{a.party}</strong>
      <FieldValues fields={a.detail.custom} paper />
      <p>
        {party?.address} {party?.email}
      </p>
      {!a.imported &&
        a.detail.description !== a.kind &&
        !a.detail.items.some(
          (i: Row) => i.description === a.detail.description,
        ) && <p>{a.detail.description}</p>}
      {a.detail.items.map((r: Row, i: number) => (
        <div className="line" key={i}>
          {r.description ||
            book.accounts.find((x: Row) => x.id === r.account)?.name}
          {hasImportedQuantity(a, r) && (
            <span>
              {r.qty} × {usd(Math.round(Number(r.rate) * 100))}
            </span>
          )}
          <b>{usd(Math.round(Number(r.amount) * 100))}</b>
        </div>
      ))}
      {!!a.detail.tax && (
        <div className="line">
          Tax · {a.detail.taxRate}%<b>{usd(a.detail.tax)}</b>
        </div>
      )}
      <div className="line total">
        Total<b>{usd(a.total)}</b>
      </div>
      {a.links.map((l: Row, i: number) => (
        <div key={i} className="line">
          {l.label || "Payment"} · {dt(l.day)}
          <b>−{usd(l.amount)}</b>
        </div>
      ))}
      <div className="line total">
        Balance due<b>{usd(a.balance)}</b>
      </div>
      {!!a.detail.foreignTotal && (
        <p>
          {a.detail.currency} {(a.detail.foreignTotal / 100).toFixed(2)} ·
          Outstanding {(a.foreignRemaining / 100).toFixed(2)}{" "}
          {a.detail.currency}
        </p>
      )}
    </main>
  );
}

function documentColumns(kind: string) {
  const customer = kind === "Invoice";
  const columns = [
    ["day", "Date"],
    ["number", kind + " no."],
    ["party", customer ? "Customer" : "Vendor"],
    ["due", "Due date"],
    ["total", "Amount"],
    ["balance", "Balance due"],
    ["status", "Status"],
  ];
  return columns;
}
export function exportDocuments(
  kind: string,
  picked: Row[],
  definitions: Row[],
  today: string,
  status: (row: Row, today: string) => string,
) {
  const columns = documentColumns(kind);
  const extra = exportFields(picked, definitions);
  csv(kind.toLowerCase() + "s", [
    [...columns.map(([, label]) => label), ...extra.headers],
    ...picked.map((a) => [
      a.day,
      numberOf(a),
      a.party,
      a.due,
      a.total / 100,
      a.balance / 100,
      status(a, today),
      ...extra.values(a),
    ]),
  ]);
}
