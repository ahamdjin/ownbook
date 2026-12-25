import { InputGroup, Action, Picker, TextField } from "../../../ui";
import { ProviderMark } from "./ProviderMark";
import { useId } from "react";
import {
  IconArchive,
  IconBuildingSkyscraper,
  IconUsers,
  IconBox,
  IconChevronRight,
  IconCloud,
  IconFileUpload,
  IconHistory,
  IconSearch,
} from "twenty-ui/icon";
import { params, embedded, sendHost } from "../../../host";
import { importStatus, type Row } from "../format";

export type Stage =
  | "start"
  | "connected"
  | "xero"
  | "files"
  | "more"
  | "restore"
  | "catalog"
  | "review";
const sources = [
  ["files", IconFileUpload, "Import QuickBooks files"],
  ["connected", IconCloud, "QuickBooks Online"],
  ["xero", IconCloud, "Xero"],
  ["restore", IconArchive, "Restore a backup ZIP"],
  ["catalog", IconBox, "Products and services"],
] as const;

const spreadsheets = [
  ["people", IconUsers, "Import contacts"],
  ["companies", IconBuildingSkyscraper, "Import companies"],
] as const;

export type HistoryView = { all: boolean; query: string; status: string };
export const recentView: HistoryView = { all: false, query: "", status: "" };

function method(c: Row) {
  if (c.xeroUpload) return "Xero files";
  if (c.fileImport) return "QuickBooks files";
  return c.provider;
}

function savedDate(stamp: string) {
  const d = new Date(
    stamp.replace(" ", "T") + (/Z|[+-]\d\d:\d\d$/.test(stamp) ? "" : "Z"),
  );
  return isNaN(d.getTime())
    ? stamp
    : d.toLocaleString("en-US", {
        month: "short",
        day: "numeric",
        year: "numeric",
        hour: "numeric",
        minute: "2-digit",
      });
}
export function Start({
  catalog,
  loading,
  ready,
  environment,
  hint,
  choose,
  review,
  bookName,
  history,
  setHistory,
  connectionError,
}: {
  catalog: Row[];
  loading: boolean;
  ready: boolean | null;
  environment: string;
  hint: string;
  choose: (s: Stage) => void;
  review: (id: string) => void;
  bookName?: string;
  history: HistoryView;
  setHistory: (view: HistoryView) => void;
  connectionError: boolean;
}) {
  const prefix = useId();
  const { all, query, status } = history;
  const sorted = [...catalog].sort(
    (a, b) =>
      Number(a.demo) - Number(b.demo) || b.captured.localeCompare(a.captured),
  );
  const recent = sorted.filter((x) => !x.demo).slice(0, 3);
  const statuses = [...new Set(sorted.map(importStatus))].sort();
  const rows = all
    ? sorted.filter(
        (x) =>
          (!status || importStatus(x) === status) &&
          [
            x.name,
            x.provider,
            method(x),
            x.captured,
            savedDate(x.captured),
            x.id,
          ]
            .join(" ")
            .toLowerCase()
            .includes(query.trim().toLowerCase()),
      )
    : recent;
  const captions = {
    connected: ready
      ? `Import from the ${environment === "sandbox" ? "test company" : "company"}${hint ? " ending in " + hint : ""}.`
      : connectionError
        ? "Connection unavailable. Check setup or use files."
        : ready === null
          ? "Checking connection…"
          : "No company connected. View import options.",
    files: "Upload ZIP, Excel or CSV files.",
    xero: "Upload files or use a connection.",
    people: "Map columns to People.",
    companies: "Map company details.",
    restore: "Use your OwnBook backup and its ID.",
    catalog: "Upload a product CSV.",
  };
  function choice([key, Icon, label]:
    (typeof sources)[number] | (typeof spreadsheets)[number]) {
    const description = prefix + key;
    const provider = key === "files" || key === "xero";
    return (
      <Action
        key={key}
        className={"import-choice " + (provider ? "provider-choice" : key)}
        onClick={() => {
          if (key === "people" || key === "companies") {
            sendHost({ type: "ledger:spreadsheet", list: key });
          } else choose(key);
        }}
        aria-label={label}
        aria-describedby={description}
      >
        <span className="choice-line">
          {provider ? (
            <ProviderMark xero={key === "xero"} />
          ) : (
            <span className={"source-icon " + key}>
              <Icon size={20} />
            </span>
          )}
          <span className="choice-content">
            <strong>
              {key === "files" ? "QuickBooks files" : label}
              {key === "connected" && ready && (
                <span className="connection-chip">
                  {environment === "sandbox" ? "Sandbox" : "Connected"}
                </span>
              )}
            </strong>
            <span id={description}>{captions[key]}</span>
          </span>
          <IconChevronRight size={16} />
        </span>
      </Action>
    );
  }
  const contactsFirst =
    params.get("section") === "contacts";
  const workspaceImports = bookName && (
    <section className="workspace-imports" aria-labelledby={prefix + "crm"}>
      <h3 id={prefix + "crm"}>Import into {bookName}</h3>
      <p className="destination-note">
        Add spreadsheet records to this workspace.
      </p>
      <div className="import-utilities">
        {embedded && spreadsheets.map(choice)}
        {choice(sources[4])}
      </div>
    </section>
  );
  return (
    <>
      {contactsFirst && workspaceImports}
      <div className="import-heading">
        <h2>Where is your data?</h2>
        <p>
          Import one company into a new workspace. You’ll review its balances
          first.
        </p>
      </div>
      <div className="company-sources">
        <section aria-label="Import a company">
          <div className="import-providers">
            {choice(sources[0])}
            {choice(sources[2])}
          </div>
          {choice(sources[1])}
        </section>
        {choice(sources[3])}
      </div>
      {!contactsFirst && workspaceImports}
      {loading && !catalog.length ? (
        <p role="status">Checking saved imports…</p>
      ) : (
        catalog.length > 0 && (
          <section aria-label="Saved imports" className="recent-imports">
            <div className="between">
              <h3>{all ? "All imports" : "Recent imports"}</h3>
              {catalog.length > recent.length && (
                <Action
                  className="link"
                  aria-expanded={all}
                  onClick={() => {
                    setHistory({ ...recentView, all: !all });
                  }}
                >
                  {all ? "Show recent" : "View all (" + catalog.length + ")"}
                </Action>
              )}
            </div>
            {all && (
              <div className="history-tools">
                <InputGroup startElement={<IconSearch size={14} />} size="md">
                  <TextField
                    placeholder="Search company or backup ID"
                    aria-label="Search imports"
                    value={query}
                    onChange={(e) =>
                      setHistory({ ...history, query: e.target.value })
                    }
                  />
                </InputGroup>
                <Picker
                  aria-label="Import status"
                  value={status}
                  onChange={(e) =>
                    setHistory({ ...history, status: e.target.value })
                  }
                >
                  <option value="">All statuses</option>
                  {statuses.map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </Picker>
                {(query || status) && (
                  <Action
                    className="link"
                    onClick={() => setHistory({ ...recentView, all: true })}
                  >
                    Clear filters
                  </Action>
                )}
              </div>
            )}
            {all && (
              <div className="history-count" role="status">
                {rows.length} of {catalog.length} imports
              </div>
            )}
            {!rows.length && (
              <p>
                {all
                  ? "No imports match these filters."
                  : "Only sample backups are available. Choose View all to explore them."}
              </p>
            )}
            <div className="import-history-list">
              {rows.map((c) => (
                <Action
                  key={c.id}
                  className="import-choice"
                  onClick={() => review(c.id)}
                >
                  <span className="choice-line">
                    <span className="history-mark">
                      {c.provider === "Xero" ||
                      c.provider?.startsWith("QuickBooks") ? (
                        <ProviderMark xero={c.provider === "Xero"} />
                      ) : (
                        <IconHistory size={16} />
                      )}
                    </span>
                    <span className="choice-content">
                      <strong>{c.name}</strong>
                      <span>
                        {method(c)}
                        <span className="capture-id" title={c.id}>
                          {" "}
                          · {c.id.slice(-8)}
                        </span>
                      </span>
                    </span>
                    <span className="saved-when">{savedDate(c.captured)}</span>
                    <span
                      className="import-state"
                      data-status={importStatus(c)}
                    >
                      {importStatus(c)}
                    </span>
                    <IconChevronRight size={15} />
                  </span>
                </Action>
              ))}
            </div>
          </section>
        )
      )}
    </>
  );
}
