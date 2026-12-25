import { InlineAction, Action, Picker, TextField } from "../ui";
import React, { useState } from "react";
import "./archive.css";

type Row = Record<string, any>;

function display(entry: Row) {
  const values = Object.values(entry.values);
  if (values.length !== 1)
    return values.length ? JSON.stringify(entry.values) : "See original";
  const v = values[0];
  if (v == null) return "Null";
  if (v === "") return "Empty text";
  return typeof v === "object" ? JSON.stringify(v) : String(v);
}

export function ArchiveFields({
  summary, token, api, inspect,
}: {
  summary: Row;
  token: string;
  api: (path: string) => Promise<Row[]>;
  inspect: (file: string, pos: number) => void;
}) {
  const [values, setValues] = useState<Row[] | null>(null);
  const [selected, select] = useState("");
  const [query, search] = useState("");
  const [limit, show] = useState(50);
  const [error, fail] = useState("");
  const defs: Row[] = summary.definitions;
  const matching = (values || []).filter((row) => {
    if (selected && String(row.field) !== selected) return false;
    const field = defs[row.field - 1];
    return [field.label, ...field.names, field.definitionId, field.scope,
      row.category, row.reference, row.sourceId, display(row), row.pointer]
      .join(" ").toLowerCase().includes(query.trim().toLowerCase());
  });
  const setting = defs.find((f) => String(f.index) === selected)?.settings[0];
  function load() {
    fail("");
    api("/imports/fields/" + token)
      .then(setValues)
      .catch(() => fail("Could not read the field values. The originals remain in the ZIP."));
  }
  return (
    <details className="backup-summary archive-fields"
      onToggle={(e) => {if (e.currentTarget.open && !values && summary.occurrences) load();}}>
      <summary>Custom fields · {defs.length} {defs.length === 1 ? "field" : "fields"} · {summary.values.toLocaleString()} populated {summary.values === 1 ? "entry" : "entries"}</summary>
      <p>{summary.notice}</p>
      {!!summary.fallback.length && <p>Standard fields only for {summary.fallback.join(", ")}.</p>}
      {!!summary.unidentified && <p>{summary.unidentified === 1 ? "One entry has" : summary.unidentified + " entries have"} no field ID or name. Each was kept separately.</p>}
      {!!defs.length && <>
        <div className="between category-controls">
          <Picker aria-label="Saved custom field" value={selected}
            onChange={(e) => { select(e.target.value); show(50); }}>
            <option value="">All saved fields</option>
            {defs.map(f => <option key={f.index} value={f.index}>
              {f.label} · {f.scope} · {f.definitionId ? "ID " + f.definitionId : "No ID"} · {f.occurrences} entries
            </option>)}
          </Picker>
          <TextField aria-label="Search saved custom fields" type="search"
            placeholder="Field, value or record" value={query}
            onChange={(e) => {search(e.target.value); show(50);}} />
          {setting && <Action className="outline" onClick={() => inspect(setting.file,setting.record)}>View source settings</Action>}
        </div>
        {error ? <div role="alert">{error} <Action className="outline" onClick={load}>Retry</Action></div>
          : !values && summary.occurrences ? <p role="status">Reading saved values…</p> : <>
          <p role="status">{matching.length.toLocaleString()} {matching.length === 1 ? "entry" : "entries"} · Select a record to see the original.</p>
          {!!matching.length && <div className="coverage-table" role="region" tabIndex={0} aria-label="Saved field values">
            <table aria-label="Custom fields in this backup">
              <thead><tr><th scope="col">Field</th><th scope="col">Value</th><th scope="col">Source record</th></tr></thead>
              <tbody>{matching.slice(0,limit).map((row, i) => {
                const f = defs[row.field - 1];
                return <tr key={i}>
                  <td>{String(row.raw?.Name || f.label)}<small>{f.scope} · {f.definitionId ? "ID "+f.definitionId : "No ID"}</small></td>
                  <td className="saved-field-value">{display(row)}</td>
                  <td><InlineAction className="category-name" onClick={() => inspect(row.file,row.record)}>{row.category} · {row.reference}</InlineAction>
                    <small>{row.pointer}</small></td>
                </tr>;
              })}</tbody>
            </table>
          </div>}
          {matching.length > limit && <Action className="outline" onClick={() => show(limit + 50)}>Show more entries</Action>}
        </>}
      </>}
    </details>
  );
}

export function RecoveryId({ id }: {id:string}) {
  const [notice, setNotice] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(id);
      setNotice("Copied");
    } catch { setNotice("Select the ID above and copy it manually."); }
  }
  return <details className="backup-summary recovery-id">
    <summary>Save your capture ID</summary>
    <p>Store this ID separately from the ZIP. You’ll need it to restore the originals. Keep both private.</p>
    <code>{id}</code>
    <Action className="outline" onClick={copy}>Copy ID</Action>
    <span role="status">{notice}</span>
  </details>;
}
