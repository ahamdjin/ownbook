import { Checkbox, Action, Picker, TextField } from "../../../ui";
import { bookUrl } from "../../../shared/api";
import { EditRow, MatchColumns, type Revision } from "./Corrections";
import { useEffect, useState } from "react";
import type { Row } from "../format";

type Props = {
  matchRequest: number;
  panel: React.RefObject<HTMLDetailsElement | null>;
  revision: Revision;
  api: (path: string) => Promise<Row>;
  token: string;
  reports: Row[];
  links: Row[];
};

export function ReportFields({
  matchRequest,
  panel,
  api,
  token,
  reports,
  links,
  revision,
}: Props) {
  const choices = reports
    .map((r, index) => ({ table: r.table, file: r.file, index }))
    .filter((r) => r.table);
  const [open, expand] = useState(false);
  const [index, select] = useState(
    () =>
      links.find((link) => link.unmatched > 0 && reports[link.report]?.table)
        ?.report ??
      choices.find((r) => r.table.inferred)?.index ??
      choices[0]?.index,
  );
  const [filterRequest, setFilterRequest] = useState(0);
  const firstUnmatched = links.find(
    (link) => link.unmatched > 0 && reports[link.report]?.table?.inferred,
  )?.report;
  useEffect(() => {
    if (matchRequest && firstUnmatched !== undefined) {
      select(firstUnmatched);
      setFilterRequest(matchRequest);
    }
  }, [matchRequest, firstUnmatched]);
  if (!choices.length) return null;
  return (
    <details
      ref={panel}
      className="backup-summary archive-fields"
      onToggle={(e) => {
        expand(e.currentTarget.open);
        if (!e.currentTarget.open) setFilterRequest(0);
      }}
    >
      <summary>
        Browse report fields · {choices.length}{" "}
        {choices.length === 1 ? "table" : "tables"}
      </summary>
      {open && (
        <>
          <Picker
            aria-label="Source report"
            value={String(index)}
            onChange={(e) => {
              setFilterRequest(0);
              select(Number(e.target.value));
            }}
          >
            {choices.map((r) => (
              <option key={r.index} value={String(r.index)}>
                {r.index + 1}. {r.file} · {r.table.columns} columns
                {links.find((l) => l.report === r.index)?.unmatched
                  ? " · " +
                    links.find((l) => l.report === r.index)?.unmatched +
                    " unmatched"
                  : ""}
              </option>
            ))}
          </Picker>
          {links
            .filter((link) => link.report === index)
            .map((link) => (
              <p key={link.report}>
                {link.linked} linked · {link.unmatched} unmatched. Review each
                row or change how columns match.
              </p>
            ))}
          {reports[index].table.inferred && revision.review.matchOptions && (
            <MatchColumns
              key={"map" + index}
              index={index}
              table={reports[index].table}
              {...revision}
            />
          )}
          <TableFields
            revision={revision}
            index={index}
            key={index + "-" + filterRequest}
            initialUnmatched={!!filterRequest && !!revision.review.outcomes}
            path={"/imports/report-fields/" + token + "/" + index}
            api={api}
            report={reports[index]}
          />
        </>
      )}
    </details>
  );
}

function TableFields({
  initialUnmatched,
  revision,
  index,
  path,
  api,
  report,
}: {
  initialUnmatched: boolean;
  revision: Revision;
  index: number;
  path: string;
  api: Props["api"];
  report: Row;
}) {
  const [active, correct] = useState<Row>();
  const [result, set] = useState<Row>();
  const [query, search] = useState("");
  const [column, filter] = useState("0");
  const [unmatched, only] = useState(initialUnmatched);
  const [page, go] = useState(0);
  const [error, fail] = useState("");
  const [retry, refresh] = useState(0);
  const [loading, wait] = useState(true);
  useEffect(() => {
    let current = true;
    wait(true);
    fail("");
    const timer = setTimeout(
      () => {
        api(
          path +
            "?" +
            new URLSearchParams({
              search: query,
              page: String(page),
              column,
              unmatched: String(unmatched),
            }),
        )
          .then((r) => {
            if (current) set(r);
          })
          .catch(() => {
            if (current)
              fail(
                "Couldn’t read this report. You can still download the original file.",
              );
          })
          .finally(() => {
            if (current) wait(false);
          });
      },
      query ? 300 : 0,
    );
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [api, path, query, page, column, retry, unmatched]);
  const fields: Row[] = result?.fields || [];
  const shown = fields.filter(
    (f) => column === "0" || String(f.column) === column,
  );
  const label = (f: Row) =>
    (f.label || "Column " + f.column) +
    (f.occurrence > 1 ? " (" + f.occurrence + ")" : "");
  return (
    <>
      <p>
        {report.table.upload} · {report.table.populated.toLocaleString()}{" "}
        populated cells
      </p>
      {report.table.inferred && (
        <p>
          Check the suggested headings from row {report.table.header + 1}. All
          rows are in the download. No transactions were created from this
          table.
        </p>
      )}
      <div className="between category-controls">
        <Picker
          aria-label="Report field"
          value={column}
          onChange={(e) => {
            filter(e.target.value);
            go(0);
          }}
        >
          <option value="0">All fields</option>
          {fields.map((f) => (
            <option value={String(f.column)} key={f.id}>
              {label(f)} · {f.populated}
            </option>
          ))}
        </Picker>
        <TextField
          aria-label="Search report values"
          type="search"
          placeholder="Search values"
          maxLength={256}
          value={query}
          onChange={(e) => {
            search(e.target.value);
            go(0);
          }}
        />
        {report.table.inferred && revision.review.outcomes && (
          <label>
            <Checkbox
              checked={unmatched}
              onCheckedChange={(checked) => {
                only(checked);
                go(0);
                correct(undefined);
              }}
            />{" "}
            Unmatched only
          </label>
        )}
        <a download href={bookUrl(path) + "?export=true"}>
          Download all rows (JSON)
        </a>
      </div>
      {error ? (
        <p role="alert">
          {error}{" "}
          <Action className="outline" onClick={() => refresh((n) => n + 1)}>
            Retry
          </Action>
        </p>
      ) : loading || !result ? (
        <p role="status">Reading report…</p>
      ) : (
        <>
          <div className="between">
            <span role="status">
              {result.matches.toLocaleString()} matching{" "}
              {result.matches === 1 ? "row" : "rows"} · Page {page + 1}
            </span>
            <Action
              className="outline"
              disabled={!page}
              onClick={() => go(page - 1)}
            >
              Previous rows
            </Action>
            <Action
              className="outline"
              disabled={(page + 1) * result.pageSize >= result.matches}
              onClick={() => go(page + 1)}
            >
              Next rows
            </Action>
          </div>
          {active && (
            <EditRow
              {...revision}
              key={active.id}
              index={index}
              row={active}
              close={() => correct(undefined)}
            />
          )}
          <div
            className="coverage-table"
            role="region"
            tabIndex={0}
            aria-label="Source report rows"
          >
            <table>
              <thead>
                <tr>
                  <th scope="col">Row</th>
                  {revision.review.matchOptions && (
                    <th scope="col">Destination</th>
                  )}
                  {shown.map((f) => (
                    <th key={f.id} scope="col" title={f.id}>
                      {label(f)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {result.records.map((r: Row) => (
                  <tr key={r.id}>
                    <th scope="row">{r.row}</th>
                    {revision.review.matchOptions && (
                      <td>
                        {revision.review.targets?.[r.target] || r.status}
                        {((report.table.inferred &&
                          r.row > report.table.header + 1) ||
                          (r.status === "Parsed" &&
                            fields.some((f) => f.editable))) && (
                          <Action className="link" onClick={() => correct(r)}>
                            Review row {r.row}
                          </Action>
                        )}
                      </td>
                    )}
                    {shown.map((f) => (
                      <td key={f.id} className="saved-field-value">
                        {revision.review.changes?.[r.id]?.values?.[f.id] ??
                          r.values[f.column - 1] ??
                          ""}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
