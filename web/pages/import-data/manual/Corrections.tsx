import { Checkbox, Action, Picker, TextField } from "../../../ui";
import { importFile } from "../../../shared/api";
import { useState } from "react";
import type { Row } from "../format";

export type Revision = {
  review: Row;
  busy: boolean;
  save: (data: Row) => Promise<void>;
};

function Submit({ busy, save, review, data }: Revision & { data: Row }) {
  const [error, fail] = useState("");
  return (
    <>
      <Action
        className="primary"
        disabled={busy}
        onClick={async () => {
          fail("");
          try {
            await save(data);
          } catch (e: any) {
            fail(e.message || "Could not save changes.");
          }
        }}
      >
        Save new version
      </Action>
      {error && <p role="alert">{error}</p>}
    </>
  );
}

export function MatchColumns(props: Revision & { index: number; table: Row }) {
  const { review, table, index } = props;
  const [header, setHeader] = useState(String(table.header + 1));
  const [columns, setColumns] = useState<string[]>(() =>
    table.fields.map((f: Row) => f.match),
  );
  const [native, setNative] = useState<string[]>(() =>
    table.fields.map(() => ""),
  );
  const [mode, accounting] = useState(false);
  const [remember, reuse] = useState(false);
  const changed = Number(header) !== table.header + 1;
  return (
    <details className="backup-summary">
      <summary>Choose headings and match columns</summary>
      <label>
        <Checkbox
          checked={mode}
          onCheckedChange={(checked) => accounting(checked)}
        />{" "}
        Map as an accounting report
      </label>
      <p>
        {mode
          ? "Choose the standard headings for this report. OwnBook will recheck it before creating any records. Keep each original heading that already matches."
          : "Choose columns that identify an existing record. Other values become private fields. Your original file stays unchanged."}
      </p>
      <div className="import-fields">
        <label>
          Heading row
          <TextField
            type="number"
            min={1}
            max={table.rows}
            value={header}
            onChange={(e) => setHeader(e.target.value)}
          />
        </label>
        {!changed &&
          table.fields.map((f: Row, i: number) => (
            <label key={f.id}>
              {f.column}. {f.label || "Untitled"}
              {mode ? (
                <Picker
                  aria-label={"Accounting heading " + f.column}
                  value={native[i] || "original"}
                  onChange={(e) =>
                    setNative(
                      native.map((k, j) =>
                        j === i
                          ? e.target.value === "original"
                            ? ""
                            : e.target.value
                          : k,
                      ),
                    )
                  }
                >
                  <option value="original">Keep original heading</option>
                  {review.nativeOptions.map((k: string) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </Picker>
              ) : (
                <Picker
                  aria-label={"Match column " + f.column}
                  value={columns[i]}
                  onChange={(e) =>
                    setColumns(
                      columns.map((k, j) => (j === i ? e.target.value : k)),
                    )
                  }
                >
                  <option value="Field">Custom field</option>
                  {review.matchOptions.map((k: string) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </Picker>
              )}
            </label>
          ))}
      </div>
      {changed && (
        <p>Save to read the new headings, then check the suggested matches.</p>
      )}
      <label>
        <Checkbox
          checked={remember}
          onCheckedChange={(checked) => reuse(checked)}
        />{" "}
        Reuse for this company and file layout
      </label>
      <Submit
        {...props}
        data={{
          report: index,
          native: mode && !changed ? native : undefined,
          columns: changed ? columns.map(() => "") : columns,
          header: Number(header) - 1,
          remember,
        }}
      />
    </details>
  );
}

export function EditRow(
  props: Revision & { index: number; row: Row; close: () => void },
) {
  const { review, index, row, close } = props;
  const report = review.reports[index];
  const fields: Row[] = report.table?.fields || [];
  const change = review.changes?.[row.id];
  const [values, edit] = useState<Row>(change?.values || {});
  const [remember, reuse] = useState(false);
  const [target, select] = useState(change?.target || "auto");
  const [query, search] = useState("");
  const allowed = report.attachment && review.attachmentTargets
    ? new Set<string>(review.attachmentTargets) : null;
  const targets = Object.entries<string>(review.targets || {})
    .filter(([key]) => !allowed || allowed.has(key));
  const hits = targets.filter(([key, label]) =>
    label.toLowerCase().includes(query.trim().toLowerCase()),
  );
  const choices = hits.slice(0, 80);
  if (review.targets?.[target] && !choices.some(([k]) => k === target))
    choices.unshift([target, review.targets[target]]);
  return (
    <section className="backup-summary" aria-label="Correct import">
      <h4>
        {report.file}
        {report.table ? " · Row " + row.row : ""}
      </h4>
      <p>
        {change?.needsReview
          ? "The matched record changed. Check the link again"
          : row.target ? "Matched to " + review.targets[row.target] : row.status}.
        Saving creates a separate version for review.
      </p>
      {(report.table?.inferred || report.attachment) && (
        <div className="import-fields">
          <label>
            Find a record
            <TextField
              type="search"
              value={query}
              placeholder="Name, number or ID"
              onChange={(e) => search(e.target.value)}
            />
          </label>
          <label>
            Link to
            <Picker
              aria-label="Link to"
              value={target}
              onChange={(e) => select(e.target.value)}
            >
              <option value="auto">Automatic match</option>
              <option value="skip">Keep in source only</option>
              {choices.map(([k, name]) => (
                <option key={k} value={k}>
                  {name}
                </option>
              ))}
            </Picker>
          </label>
          {hits.length > 80 && (
            <p>Showing the first 80 matches. Search to narrow the list.</p>
          )}
        </div>
      )}
      <div className="import-fields">
        {fields.map(
          (field, i) =>
            (field.editable || report.table.inferred) && (
              <label key={field.id}>
                {field.column}. {field.label || "Untitled"}
                <TextField
                  value={values[field.id] ?? row.values[i] ?? ""}
                  maxLength={4096}
                  onChange={(e) =>
                    edit({ ...values, [field.id]: e.target.value })
                  }
                />
              </label>
            ),
        )}
      </div>
      {report.table?.inferred &&
        review.targets?.[target] &&
        !Object.keys(values).length && (
          <label>
            <Checkbox
              checked={remember}
              onCheckedChange={(checked) => reuse(checked)}
            />{" "}
            Reuse for identical rows in this company
          </label>
        )}
      <Submit
        {...props}
        data={{
          report: index,
          remember:
            remember &&
            !!review.targets?.[target] &&
            !Object.keys(values).length,
          row: row.row - 1,
          values,
          target: target === "auto" ? "" : target,
        }}
      />
      <Action className="outline" onClick={close}>
        Cancel
      </Action>
    </section>
  );
}

export function Reconcile(
  props: Revision & {
    token: string;
    panel: React.RefObject<HTMLDetailsElement | null>;
  },
) {
  const { review, token } = props;
  const totals = review.reconciliation;
  const [active, set] = useState(-1);
  if (!totals) return null;
  const attachments = review.reports
    .map((r: Row, i: number) => ({ ...r, i }))
    .filter((r: Row) => r.attachment);
  return (
    <details ref={props.panel} className="backup-summary">
      <summary>
        Reconcile import · {totals.files} files ·{" "}
        {totals.values.toLocaleString()} populated cells
      </summary>
      <p>
        {totals.tables || 0} tables · {totals.rows || 0} rows including headings
        · {totals.columns || 0} columns
      </p>
      {review.blocked ? (
        <p>Resolve the accounting checks to run record matching.</p>
      ) : (
        <p>
          Supplementary rows and files · {totals.Linked || 0} linked ·{" "}
          {totals.Unmatched || 0} unmatched · {totals.Overlap || 0} overlapping
          · {totals["Source only"] || 0} kept separately
        </p>
      )}
      {!!totals.repeatedTables && (
        <p>
          {totals.repeatedTables} repeated tables were retained and counted only
          once.
        </p>
      )}
      <a download href={importFile("reconciliation", token)}>
        Download reconciliation and source rows (JSON)
      </a>
      {!!attachments.length && <h4>Attachments</h4>}
      {attachments.map((r: Row) => {
        const result = review.outcomes?.[r.i]?.[0];
        return (
          <div key={r.i}>
            <div className="between">
              <span>
                {r.file} ·{" "}
                {review.targets?.[result?.target] ||
                  result?.status ||
                  "Pending"}
              </span>
              <a
                download
                href={
                  importFile("originals", token, r.attachment.digest)
                }
              >
                Download original
              </a>
              {result && (
                <Action className="outline" onClick={() => set(r.i)}>
                  Review link
                </Action>
              )}
            </div>
            {active === r.i && (
              <EditRow
                {...props}
                index={r.i}
                row={{ ...result, row: 1 }}
                close={() => set(-1)}
              />
            )}
          </div>
        );
      })}
    </details>
  );
}
