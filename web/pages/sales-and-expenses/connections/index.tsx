import { Action } from "../../../ui";
import { displayType, dt, usd, R } from "../../../format";
import { numberOf } from "../../../format";

export function Connections({ record, acts, forms, showForm, open }: any) {
  const ids = new Set(record.connections?.entries || []);
  const sources = new Set(record.connections?.forms || []);
  if (!ids.size && !sources.size) return null;
  return (
    <details className="backup-summary" open>
      <summary>Related records · {ids.size + sources.size}</summary>
      {forms
        .filter((f: R) => sources.has(f.id))
        .map((f: R) => (
          <Action key={f.id} className="line" onClick={() => showForm(f)}>
            {f.title} · {f.day}
          </Action>
        ))}
      {acts
        .filter((a: R) => ids.has(a.id))
        .map((a: R) => (
          <Action
            key={a.id}
            className="line"
            onClick={() => open("detail", { a })}
          >
            <span className="payment-reference">
              {displayType(a)} · {numberOf(a)} · {dt(a.day)}
            </span>
            <span>{usd(a.displayTotal ?? a.total)} total</span>
          </Action>
        ))}
    </details>
  );
}
