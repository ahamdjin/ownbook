import { InlineAction, Action, Picker, TextField } from "../../../ui";
import { importFile } from "../../../shared/api";
import { useState } from "react";

import { Row, format } from "../format";
export function SourceFiles({
  rows,
  token,
  inspect,
}: {
  rows: Row[];
  token: string;
  inspect: (path: string, row: number) => void;
}) {
  const [search, setSearch] = useState("");
  const [limit, show] = useState(50);
  const [mode, pick] = useState("");
  const [kind, setKind] = useState("");
  if (!rows?.length) return null;
  const types = [...new Set<string>(rows.map((r) => r.entity))].sort();
  const missed = rows.filter((r) => r.notRequested).length;
  const matches = rows.filter(
    (r) =>
      (!mode || (mode === "missed" ? r.notRequested : mode === r.state)) &&
      (!kind || kind === r.entity) &&
      [
        r.name,
        r.sourceId,
        r.entity,
        ...r.links.flatMap((l: Row) => [l.group, l.title, l.id]),
      ]
        .join(" ")
        .toLowerCase()
        .includes(search.trim().toLowerCase()),
  );
  return (
    <details className="backup-summary">
      <summary>Attachments, PDFs and notes · {format(rows.length)}</summary>
      <p>
        Download saved files directly from this backup. QuickBooks generates
        PDFs at export time. They may differ from the copies originally sent.
      </p>
      {missed > 0 && (
        <p>
          No download request was recorded for {format(missed)}{" "}
          {missed === 1 ? "file" : "files"}. Retry missing files when available,
          or start a new backup.
        </p>
      )}
      <div className="between category-controls">
        <Picker
          value={kind}
          aria-label="Document type"
          onChange={(e) => {
            setKind(e.target.value);
            show(50);
          }}
        >
          <option value="">All document types</option>
          {types.map((name) => (
            <option key={name} value={name}>
              {name === "Attachable"
                ? "Attachments and notes"
                : name.replace(/([a-z])([A-Z])/g, "$1 $2") + " PDFs"}
            </option>
          ))}
        </Picker>
        <Picker
          value={mode}
          aria-label="File status"
          onChange={(e) => {
            pick(e.target.value);
            show(50);
          }}
        >
          <option value="">All files and notes</option>
          <option value="saved">Saved files</option>
          <option value="unavailable">Unavailable</option>
          {missed > 0 && <option value="missed">Never requested</option>}
          <option value="note">Notes</option>
        </Picker>
        <TextField
          type="search"
          value={search}
          aria-label="Search files"
          placeholder="File, contact or document"
          onChange={(e) => {
            setSearch(e.target.value);
            show(50);
          }}
        />
        <small>
          {format(matches.length)} of {format(rows.length)}
        </small>
      </div>
      {matches.length === 0 ? (
        <p>No matching files or notes.</p>
      ) : (
        <div className="coverage-table">
          <table>
            <thead>
              <tr>
                <th>File or note</th>
                <th>Linked records</th>
                <th>Recovery</th>
              </tr>
            </thead>
            <tbody>
              {matches.slice(0, limit).map((row) => (
                <tr key={row.index}>
                  <td>{row.name}</td>
                  <td>
                    {row.links.length
                      ? row.links.map((l: Row, i: number) => {
                          const title =
                            l.group + " · " + (l.title || "ID " + l.id);
                          return (
                            <div key={i}>
                              {l.record ? (
                                <InlineAction
                                  type="button"
                                  className="category-name"
                                  onClick={() => inspect(l.file, l.record)}
                                >
                                  {title}
                                </InlineAction>
                              ) : (
                                title
                              )}
                            </div>
                          );
                        })
                      : "No source link"}
                  </td>
                  <td>
                    {row.state === "saved" ? (
                      <>
                        <a
                          className="record-link"
                          download
                          href={
                            importFile("documents", token, row.index)
                          }
                        >
                          Download
                        </a>
                        <small>
                          {" "}
                          · {format(row.size)} bytes
                          {row.refreshed ? " · Link renewed" : ""}
                        </small>
                      </>
                    ) : row.state === "note" ? (
                      <InlineAction
                        className="category-name"
                        type="button"
                        onClick={() => inspect("attachable.jsonl", row.record)}
                      >
                        Read note
                      </InlineAction>
                    ) : (
                      <span>Unavailable · {row.reason}</span>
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
