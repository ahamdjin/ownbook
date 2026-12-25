import { InlineAction, Action, Picker, TextField } from "../ui";
import React, { useState } from "react";

type Row = Record<string, any>;
const states: Record<string, string> = {
  missing: "Missing record",
  ambiguous: "Duplicate ID",
  unidentified: "Check type or ID",
  recovered: "Recovered by ID",
  matched: "In main list",
  builtin: "US line tax code",
  unsupported: "Details unavailable from QuickBooks",
};

function title(row: Row) {
  return [row.type === "Attachable" ? "Attachment" : row.type || "Unknown type", row.title, row.id ? "ID " + row.id : ""]
    .filter(Boolean).join(" · ");
}

export function ArchiveLinks({ summary, token, api, inspect }: {
  summary: Row;
  token: string;
  api: (path: string) => Promise<Row[]>;
  inspect: (file: string, pos: number) => void;
}) {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [query, search] = useState("");
  const [limit, show] = useState(40);
  const [mode, filter] = useState(summary.unresolved ? "review" : summary.recovered ? "recovered" : "");
  const [error, fail] = useState(false);
  function load() {
    fail(false);
    api("/imports/links/" + token).then(setRows).catch(() => fail(true));
  }
  const term = query.trim().toLowerCase();
  const matches = (rows || []).filter(({ state, source, target, pointer }) => {
    if (mode === "review" ? !!target.record || state === "builtin" : mode && mode !== state) return false;
    return !term || [title(source), title(target), pointer, source.file, target.file]
      .join(" ").toLowerCase().includes(term);
  });
  function record(row: Row) {
    if (!row.record) return title(row);
    return <InlineAction type="button" className="category-name" onClick={() => inspect(row.file, row.record)}>
      {title(row)}
    </InlineAction>;
  }
  return <>
    {summary.blocksImport && <p role="alert" className="coverage-notice">
      Import paused. A financial record was recovered by ID but is missing from the main lists.
      Keep this ZIP and run a new backup before importing.
    </p>}
    <details className="backup-summary archive-fields"
      onToggle={e => { if (e.currentTarget.open && !rows) load(); }}>
      <summary>Record links · {summary.total.toLocaleString()} checked · {summary.recovered.toLocaleString()} {summary.recovered === 1 ? "record" : "records"} recovered · {summary.unresolved.toLocaleString()} unresolved</summary>
      <p>Open either record to see the source. Records recovered by ID stay in the archive.
        If a link is missing, check inactive records and permissions in QuickBooks.</p>
      <div className="between category-controls">
        <Picker aria-label="Record link status" value={mode}
          onChange={e => {filter(e.target.value); show(40);}}>
          <option value="">All links</option>
          <option value="review">Unresolved links</option>
          <option value="recovered">Recovered by ID</option>
          <option value="matched">In main list</option>
          {summary.builtin > 0 && <option value="builtin">US line tax codes</option>}
        </Picker>
        <TextField aria-label="Search record links" type="search" placeholder="Name, number or ID"
          value={query} onChange={e => {search(e.target.value); show(40);}}/>
      </div>
      {error ? <p role="alert">Could not load links. <Action className="outline" onClick={load}>Retry</Action></p>
        : !rows ? <p role="status">Reading links…</p> : <>
        <p role="status">{matches.length.toLocaleString()} {matches.length === 1 ? "link" : "links"}</p>
        {matches.length > 0 && <div className="coverage-table" role="region" aria-label="Matching record links" tabIndex={0}>
          <table aria-label="Source records and references">
            <thead><tr><th scope="col">Source</th><th scope="col">Linked record</th><th scope="col">Status</th></tr></thead>
            <tbody>{matches.slice(0,limit).map(({ source, target, pointer, state },i) =>
              <tr key={i}><td>{record(source)}<small>{pointer}</small></td>
                <td>{record(target)}</td><td>{states[state]}</td></tr>)}</tbody>
          </table>
        </div>}
        {matches.length > limit && <Action className="outline" onClick={() => show(limit+40)}>Show more links</Action>}
      </>}
    </details>
  </>;
}
