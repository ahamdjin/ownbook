import { InlineAction, Action, Picker } from "../../../ui";
import { useState } from "react";

import { Row, format } from "../format";
const outcomeLabels: Record<string, string> = {
  voided: "Voided · archive only",
  linkedOnly: "Linked detail · archive only",
  afterCutoff: "After end date · archive only",
  beforeStart: "Before start date · archive only",
  creditApplied: "Credit applied · no cash entry",
  reportOnly: "Posted from reports",
};

export function TransactionCheck({
  index,
  inspect,
}: {
  index: Row;
  inspect: (path: string, record: number) => void;
}) {
  const [filter, choose] = useState("");
  const [limit, show] = useState(30);
  const { counts, records } = index;
  const posted = (counts.posted || 0) + (counts.reportOnly || 0);
  const archived =
    (counts.voided || 0) +
    (counts.linkedOnly || 0) +
    (counts.afterCutoff || 0) +
    (counts.beforeStart || 0);
  const selected = records.filter((r: Row) => !filter || r.outcome === filter);
  return (
    <details className="backup-summary" open={!!archived}>
      <summary>
        Transaction check · {format(posted)} posted · {format(archived)} archive
        only
        {counts.creditApplied
          ? " · " +
            format(counts.creditApplied) +
            (counts.creditApplied === 1
              ? " credit application without cash"
              : " credit applications without cash")
          : ""}
      </summary>
      <p>
        These counts cover the transaction types checked against the reopened
        book. Download the backup for the full list in receipt.json. Other
        categories are listed under Backup coverage.
      </p>
      {!!counts.voided && (
        <p>
          Voided records have no balance or journal entry. Open a reference to
          inspect the original.
        </p>
      )}
      {!!records.length && (
        <>
          <div className="between category-controls">
            <Picker
              aria-label="Transaction outcome"
              value={filter}
              onChange={(e) => {
                choose(e.target.value);
                show(30);
              }}
            >
              <option value="">All exceptions</option>
              {Object.entries(outcomeLabels)
                .filter(([k]) => counts[k])
                .map(([k, title]) => (
                  <option key={k} value={k}>
                    {title} ({format(counts[k])})
                  </option>
                ))}
            </Picker>
            <small>
              {format(selected.length)} of {format(records.length)}
            </small>
          </div>
          <div className="coverage-table">
            <table>
              <thead>
                <tr>
                  <th>Reference</th>
                  <th>Category</th>
                  <th>Date</th>
                  <th>Source ID</th>
                  <th>Outcome</th>
                </tr>
              </thead>
              <tbody>
                {selected.slice(0, limit).map((r: Row) => (
                  <tr key={(r.file || r.kind) + ":" + (r.record || r.id)}>
                    <td>
                      {r.file ? (
                        <InlineAction
                          type="button"
                          className="category-name"
                          onClick={() => inspect(r.file, r.record)}
                        >
                          {r.reference || "ID " + r.id}
                        </InlineAction>
                      ) : (
                        r.reference || "ID " + r.id
                      )}
                    </td>
                    <td>{r.label}</td>
                    <td>{r.date || "—"}</td>
                    <td>{r.id}</td>
                    <td>{outcomeLabels[r.outcome]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {selected.length > limit && (
            <Action className="outline" onClick={() => show(limit + 30)}>
              Show more
            </Action>
          )}
        </>
      )}
    </details>
  );
}
