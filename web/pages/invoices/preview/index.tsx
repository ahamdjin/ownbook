import { money, dt as dateText } from "../../../format";
import { bookFile } from "../../../shared/api";
import { FieldValues } from "../../../settings/custom-fields/values";
import React from "react";
export type Row = Record<string, any>;
export function fileUrl(bookId: string, f: Row) {
  return f?.data
    ? "data:" + f.mime + ";base64," + f.data
    : bookFile(bookId, f.id);
}
export const dueLabel = (t: string) =>
  t === "0" ? "Due on receipt" : t === "custom" ? "Custom" : "Net " + t;
export function InvoicePaper({
  bookId,
  company,
  invoice,
  items,
  day,
  due,
  pricing,
  branding,
  customer,
  currency,
  taxRate,
  balance,
  fields,
  payments = [],
  state,
}: any) {
  const i = invoice,
    b = branding,
    q = pricing;
  const fmt = (v: number) => money(v, currency);
  const accent = b.color || "#2969df";
  return (
    <article
      className={"invoice-paper paper-" + b.template}
      style={{ "--brand": accent } as React.CSSProperties}
    >
      <div className="paper-top">
        <div>
          {b.logo && <img alt="Company logo" src={fileUrl(bookId, b.logo)} />}
          <strong>{b.business || company}</strong>
          <p>{b.address}</p>
          <p>{[b.email, b.phone].filter(Boolean).join(" · ")}</p>
        </div>
        <div className="paper-heading">
          <h1>Invoice</h1>
          <b>{i.number || "Draft"}</b>
          {state && <p>{state}</p>}
        </div>
      </div>
      <div className="paper-parties">
        <div>
          <h4>Bill to</h4>
          <strong>{customer || "Customer name"}</strong>
          <p>{i.billing}</p>
          <p>{i.email}</p>
          {i.shipping && (
            <>
              <h4>Ship to</h4>
              <p>{i.shipping}</p>
            </>
          )}
        </div>
        <dl>
          <dt>Invoice date</dt>
          <dd>{dateText(day)}</dd>
          {i.terms && i.terms !== "custom" && (
            <>
              <dt>Terms</dt>
              <dd>{dueLabel(i.terms)}</dd>
            </>
          )}
          <dt>Due date</dt>
          <dd>{dateText(due)}</dd>
          {i.reference && (
            <>
              <dt>Reference</dt>
              <dd>{i.reference}</dd>
            </>
          )}
        </dl>
      </div>
      <FieldValues fields={fields} paper />
      <table>
        <thead>
          <tr>
            <th>Description</th>
            <th>Qty</th>
            <th>Rate</th>
            <th>Amount</th>
          </tr>
        </thead>
        <tbody>
          {items.map((r: Row, idx: number) => (
            <tr key={idx}>
              <td>
                <strong>{r.product || r.description || "Item"}</strong>
                {r.product && r.description && r.description !== r.product && (
                  <p>{r.description}</p>
                )}
                {q?.tax > 0 && !r.taxable && <p>Non-taxable</p>}
              </td>
              <td>
                {r.qty}
                {r.unit === "Hour" ? " hr" : ""}
              </td>
              <td>
                {r.rate
                  ? Number(r.rate).toLocaleString("en-US", {
                      minimumFractionDigits: 2,
                      maximumFractionDigits: 4,
                    })
                  : "—"}
              </td>
              <td>{fmt(q?.gross[idx])}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="paper-totals">
        <div>
          Subtotal<b>{fmt(q?.subtotal)}</b>
        </div>
        {!!q?.discount && (
          <div>
            Discount
            {i.discountType === "percent" ? " (" + i.discount + "%)" : ""}
            <b>−{fmt(q.discount)}</b>
          </div>
        )}
        {!!q?.tax && (
          <div>
            Sales tax ({taxRate}%)<b>{fmt(q.tax)}</b>
          </div>
        )}
        <div>
          Total · {currency || "USD"}
          <b>{fmt(q?.total)}</b>
        </div>
        {payments.map((p: Row, index: number) => (
          <div key={index}>
            {p.label || "Payment"} · {dateText(p.day)}
            <b>−{fmt(p.amount)}</b>
          </div>
        ))}
        <div className="paper-due">
          Balance due<b>{fmt(balance ?? q?.total)}</b>
        </div>
      </div>
      {i.notes && (
        <section>
          <h4>Message</h4>
          <p>{i.notes}</p>
        </section>
      )}
      {i.instructions && (
        <section>
          <h4>Payment instructions</h4>
          <p>{i.instructions}</p>
        </section>
      )}
    </article>
  );
}
