import { InlineAction, Action, TextField } from "../../../ui";
import { useState } from "react";
import { fileUrl } from "../../invoices/preview";
import { numberOf } from "../../../format";

type Row = Record<string, any>;
const amount = (row: Row, value = row.amount) =>
  !value && value !== 0
    ? "—"
    : /^[A-Z]{3}$/.test(row.currency) && Number.isFinite(Number(value))
      ? Number(value).toLocaleString("en-US", {
          style: "currency",
          currency: row.currency,
        })
      : row.currency + " " + value;
export function FormList({
  rows,
  select,
  limit,
  more,
}: {
  rows: Row[];
  select: (row: Row) => void;
  limit: number;
  more: () => void;
}) {
  return (
    <>
      <p>
        QuickBooks originals · These forms don’t change your balances. Open a
        form to see related transactions or start a draft.
      </p>
      {!rows.length ? (
        <p className="empty">
          No matching forms. Check your search and date range.
        </p>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Form / No.</th>
                <th>Date</th>
                <th>Name</th>
                <th>Source status</th>
                <th className="right">Amount</th>
                <th>In this book</th>
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, limit).map((row) => (
                <tr key={row.id}>
                  <td>
                    <InlineAction className="record-link" onClick={() => select(row)}>
                      {row.title}
                    </InlineAction>
                  </td>
                  <td>{row.day || "—"}</td>
                  <td>{row.party || "—"}</td>
                  <td>{row.status || "Not supplied"}</td>
                  <td className="right">{amount(row)}</td>
                  <td>
                    {row.activity
                      ? row.target + " created"
                      : row.draft
                        ? "Draft saved"
                        : row.parts?.some(
                              (part: Row) => part.activity && !part.corrected,
                            )
                          ? "Partly billed"
                          : row.links.some((l: Row) => l.activity)
                            ? "Linked"
                            : row.reason
                              ? "Review only"
                              : "Ready for draft"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length > limit && (
        <Action className="outline" onClick={more}>
          Show more
        </Action>
      )}
    </>
  );
}
export function FormDetail({
  row,
  book,
  acts,
  detail,
  draft,
  busy,
}: {
  row: Row;
  book: string;
  acts: Row[];
  detail: (a: Row) => void;
  draft: (quantities?: string[]) => void;
  busy: boolean;
}) {
  const lines = row.raw.Line;
  const [split, toggle] = useState(false);
  const [quantities, set] = useState<string[]>(
    (row.availableLines || []).map((line: Row) => line.remaining),
  );
  const created = acts.find((a) => a.id === row.activity);
  return (
    <div className="document source-form">
      <div className="between">
        <h3>{row.party || "No matching contact"}</h3>
        <b>{amount(row)}</b>
      </div>
      <p>
        QuickBooks · ID {row.sourceId || "missing"} ·{" "}
        {row.day || "Date missing"} · {row.status || "Status not supplied"}
      </p>
      {Array.isArray(lines) &&
        lines.map((line: Row, i: number) => {
          if (!line || line.DetailType === "SubTotalLineDetail") return null;
          const fields = line[line.DetailType] || {};
          const name = row.categories.find(
            (c: Row) =>
              c.line === i + 1 && ["Item", "Account"].includes(c.kind),
          )?.name;
          return (
            <div className="line" key={i}>
              <span>
                {String(
                  line.Description ||
                    name ||
                    fields.ItemRef?.name ||
                    fields.AccountRef?.name ||
                    "Line " + (i + 1),
                )}
                {fields.Qty != null && fields.UnitPrice != null && (
                  <small>
                    {" "}
                    · {String(fields.Qty)} × {amount(row, fields.UnitPrice)}
                  </small>
                )}
              </span>
              <b>{amount(row, line.Amount ?? "")}</b>
            </div>
          );
        })}
      {!!row.categories.length && (
        <details open className="backup-summary">
          <summary>QuickBooks categories</summary>
          {row.categories.map((c: Row, i: number) => (
            <p key={i}>
              {c.line && "Line " + c.line + " · "}
              {c.group} · {String(c.name)} · ID {c.id}
              {!c.resolved && " · Reference only"}
            </p>
          ))}
        </details>
      )}
      {row.parts
        ?.filter((p: Row) => p.activity && p.activity !== row.activity)
        .map((p: Row) => {
          const target = acts.find((a) => a.id === p.activity);
          return (
            target && (
              <Action
                className="line"
                key={target.id}
                onClick={() => detail(target)}
              >
                View {row.target.toLowerCase()} {numberOf(target)} ·{" "}
                {target.day} {target.correction || ""}
              </Action>
            )
          );
        })}
      {row.links.map((link: Row, i: number) => {
        const target = acts.find((a) => a.id === link.activity);
        return target ? (
          <Action className="link" key={i} onClick={() => detail(target)}>
            View {link.kind} {link.number}
          </Action>
        ) : (
          <p key={i}>
            {link.kind || "Unknown record"} · ID {link.sourceId || "missing"} ·
            Check this link in the archive
          </p>
        );
      })}
      {row.files.map((f: Row, i: number) => (
        <p key={i}>
          <a className="record-link" download={f.name} href={fileUrl(book, f)}>
            {f.rendered ? "Download QuickBooks PDF" : f.name}
          </a>
        </p>
      ))}
      <details className="backup-summary">
        <summary>Original fields</summary>
        <pre>{JSON.stringify(row.raw, null, 2)}</pre>
      </details>
      {row.stockPurchase && (
        <p>
          After posting, check the tracked quantity in Opening inventory. The
          original opening count stays fixed.
        </p>
      )}
      {row.dueDays != null && (
        <p>
          Payment terms ·{" "}
          {row.dueDays === 0 ? "Due on receipt" : "Net " + row.dueDays} from the
          new document date
        </p>
      )}
      {row.draftTaxRate && <p>Mapped tax rate · {row.draftTaxRate}%</p>}
      {row.draftRate && (
        <p>
          Source exchange rate · {row.draftRate} USD per {row.currency}. Confirm
          the rate for the new document date.
        </p>
      )}
      {created ? (
        <Action className="link" onClick={() => detail(created)}>
          View {row.target.toLowerCase()} {numberOf(created)}
        </Action>
      ) : row.reason ? (
        <p>{row.reason}</p>
      ) : (
        <>
          <p>
            {row.draft
              ? "Your draft is saved."
              : "Check the source for later activity before continuing. The draft uses today’s date and any mapped payment terms."}{" "}
            Review the lines, tax and terms before posting. Categories stay on
            the original.
          </p>
          {!!row.availableLines?.length && (
            <>
              <Action className="outline" onClick={() => toggle(!split)}>
                {split ? "Use full remainder" : "Choose quantities"}
              </Action>
              {split && (
                <p>
                  Enter 0 to skip a line. Selected quantities and prices are
                  locked in this draft.
                </p>
              )}
              {row.availableLines.map((line: Row, i: number) => (
                <label className="allocate" key={i}>
                  {line.name} · {line.remaining} of {line.ordered} remaining
                  {split && (
                    <TextField
                      aria-label={"Quantity for line " + (i + 1)}
                      type="number"
                      step="0.0001"
                      min="0"
                      max={line.remaining}
                      value={quantities[i]}
                      onChange={(e) =>
                        set(
                          quantities.map((q, j) =>
                            j === i ? e.target.value : q,
                          ),
                        )
                      }
                    />
                  )}
                </label>
              ))}
            </>
          )}
          <footer>
            <Action
              className="primary"
              disabled={
                busy || (split && !quantities.some((q) => Number(q) > 0))
              }
              onClick={() => draft(split ? quantities : undefined)}
            >
              {row.draft ? "Open" : "Create"} {row.target.toLowerCase()} draft
            </Action>
          </footer>
        </>
      )}
    </div>
  );
}
