import { InlineAction, Action, Picker, TextField } from "../../../ui";
import { useState } from "react";

import { Row, format } from "../format";
const guidance: Record<string, string> = {
  "Check source ID":
    "Open the reference and confirm its account code or tracking option in the original organisation.",
  "Reference only":
    "Check inactive records and list permissions in the source. Save a fresh backup if the record is available.",
  "Missing ID or name":
    "Open the original and check the name and ID before matching records.",
  "Duplicate source ID":
    "Compare the original records and capture the list again. A shared name cannot identify them.",
  "Review account type":
    "Check this type in the chart of accounts before posting. No account type was assigned automatically.",
  "Check product details":
    "Check the product’s income account and unit price before importing.",
};
export function CompanyCategories({
  rows,
  xero,
  inspect,
}: {
  rows: Row[];
  xero: boolean;
  inspect: (path: string, record: number) => void;
}) {
  const [group, choose] = useState("");
  const [query, filter] = useState("");
  const [limit, show] = useState(50);
  const [reviewOnly, setReviewOnly] = useState(false);
  const attention = rows.filter((r) => guidance[r.status]).length;
  const groups = Array.from(new Set(rows.map((row) => row.group)));
  const matches = rows.filter(
    (row) =>
      (!group || group === row.group) &&
      (!reviewOnly || guidance[row.status]) &&
      [
        row.name,
        row.id,
        row.code,
        row.type,
        row.group,
        row.parent,
        row.parentName,
        row.status,
      ]
        .join(" ")
        .toLowerCase()
        .includes(query.trim().toLowerCase()),
  );
  if (!rows.length) return null;
  return (
    <details className="backup-summary">
      <summary>Accounts and categories · {format(rows.length)}</summary>
      <p>
        {xero
          ? "Review Xero account codes and tracking options. Tracking categories stay in the archive."
          : "Check the names and account types against your chart of accounts. Eligible accounts still need ledger verification. Class and location references appear on imported transactions. Product categories stay in the archive."}
      </p>
      <p>
        Select a name to open its source record. View first opens the first
        saved reference. For a missing ID or an unknown type, check the source
        list and save a new backup before switching.
      </p>
      <div className="between category-controls">
        <Picker
          aria-label="Category group"
          value={group}
          onChange={(e) => {
            choose(e.target.value);
            show(50);
          }}
        >
          <option value="">All groups</option>
          {groups.map((g) => (
            <option key={g} value={g}>
              {g}
            </option>
          ))}
        </Picker>
        <TextField
          type="search"
          aria-label="Search categories"
          placeholder="Name, code or ID"
          value={query}
          onChange={(e) => {
            filter(e.target.value);
            show(50);
          }}
        />
        {!!attention && (
          <Action
            className="outline"
            aria-pressed={reviewOnly}
            onClick={() => {
              setReviewOnly(!reviewOnly);
              show(50);
            }}
          >
            {reviewOnly
              ? "Show all statuses"
              : "Needs review · " + format(attention)}
          </Action>
        )}
        <small>
          {format(matches.length)} of {format(rows.length)}
        </small>
      </div>
      {!matches.length ? (
        <p>No categories match these filters.</p>
      ) : (
        <div className="coverage-table">
          <table>
            <thead>
              <tr>
                <th>Source name</th>
                <th>Group</th>
                <th>Type</th>
                <th>Source ID</th>
                <th>References</th>
                <th>Import status</th>
              </tr>
            </thead>
            <tbody>
              {matches.slice(0, limit).map((r, i) => (
                <tr key={i}>
                  <td>
                    <InlineAction
                      className="category-name"
                      type="button"
                      onClick={() => inspect(r.file, r.record)}
                    >
                      {r.code && r.code + " · "}
                      {r.name || "Unnamed record"}
                    </InlineAction>
                    {r.parent && (
                      <small>
                        {" "}
                        · {r.parentName || "Parent"} · {r.parent}
                      </small>
                    )}
                  </td>
                  <td>{r.group}</td>
                  <td>{r.type || "—"}</td>
                  <td>{r.id || "—"}</td>
                  <td>
                    {r.firstReference ? (
                      <InlineAction
                        type="button"
                        className="category-name"
                        aria-label={"First reference to " + r.name}
                        onClick={() =>
                          inspect(r.firstReference.file, r.firstReference.row)
                        }
                      >
                        {format(r.references)} · View first
                      </InlineAction>
                    ) : (
                      "—"
                    )}
                  </td>
                  <td>
                    {guidance[r.status] ? (
                      <details className="category-help">
                        <summary>{r.status}</summary>
                        <p>{guidance[r.status]}</p>
                      </details>
                    ) : (
                      r.status
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {matches.length > limit && (
            <Action className="outline" onClick={() => show(limit + 50)}>
              Show more
            </Action>
          )}
        </div>
      )}
    </details>
  );
}
