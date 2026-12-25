import { InlineAction, Action } from "../ui";
import React, { useState } from "react";

type Conflict = {
  kind: string;
  id: string;
  reason: string;
  record: number;
  original?: number;
  file: string;
  blocksImport: boolean;
};

type Check = {
  count: number;
  checked: number;
  unsupported?: Record<string, string>;
  requested: number;
  deleted: number;
  conflicts: Conflict[];
  since?: string;
  blocksImport: boolean;
  state: string;
};

export function RecentChanges({ check, inspect }: {
  check: Check;
  inspect: (file: string, record: number) => void;
}) {
  const [limit, setLimit] = useState(25);
  const conflicts = check.conflicts;
  const unsupported = Object.entries(check.unsupported ?? {});
  const file = "recent_changes.jsonl";
  return (
    <details className="backup-summary archive-fields" open={conflicts.length > 0}>
      <summary>
        Recent changes · {check.count.toLocaleString()} saved · {check.deleted.toLocaleString()} {check.deleted === 1 ? "deletion notice" : "deletion notices"}
        {conflicts.length > 0 && " · " + conflicts.length.toLocaleString() + " to review"}
        {check.state !== "saved" && " · Incomplete"}
        {unsupported.length > 0 && " · " + unsupported.length + " unavailable"}
      </summary>
      <p>
        {check.since && "Requested changes since " + new Date(check.since).toLocaleString() + ". "}
        {check.requested > 0 && check.checked + " of " + check.requested + " categories checked. "}
        {unsupported.length > 0 && <>Intuit excluded {unsupported.map(([name, code]) =>
          (name === "TaxPayment" ? "tax payments" : name === "ChangeOrder" ? "change orders" : name)
          + " (" + code + ")").join(", ")}. </>}
        {(check.state !== "saved" || unsupported.length > 0) && "See Backup coverage for missing results. "}
        A deletion notice can identify a deleted record without showing its previous contents.
        Changes are stored separately and never posted.
      </p>
      {check.count > 0 && (
        <InlineAction type="button" className="category-name" onClick={() => inspect(file, 0)}>
          Browse saved changes
        </InlineAction>
      )}
      {conflicts.length > 0 && <>
        <p className="coverage-notice">
          {check.blocksImport && "Import paused. "}
          The main lists and recent changes disagree. Keep this copy and run a new backup while nobody is editing QuickBooks.
        </p>
        <div className="coverage-table" role="region" tabIndex={0} aria-label="Records to compare">
          <table aria-label="Differences between recent changes and the main lists">
            <thead><tr><th scope="col">Recent change</th><th scope="col">What changed</th><th scope="col">Main list</th></tr></thead>
            <tbody>{conflicts.slice(0, limit).map((row) => {
              const title = row.kind + " · " + row.id;
              return <tr key={row.record}>
                <td><InlineAction type="button" className="category-name" onClick={() => inspect(file, row.record)}>{title}</InlineAction></td>
                <td>{row.reason}{row.blocksImport && <small>Blocks import</small>}</td>
                <td>{row.original ? (
                  <InlineAction type="button" className="category-name" aria-label={"Open original " + title}
                    onClick={() => inspect(row.file, row.original)}>View original</InlineAction>
                ) : "Missing"}</td>
              </tr>;
            })}</tbody>
          </table>
        </div>
        {conflicts.length > limit && <Action className="outline" onClick={() => setLimit(limit + 25)}>Show more differences</Action>}
      </>}
    </details>
  );
}
