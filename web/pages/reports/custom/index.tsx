import { countLabel, numberOf } from "../../../format";
import { Action, Picker, TextField } from "../../../ui";
import { entriesFor } from "../../../settings/custom-fields/values";
import { useState } from "react";
import { IconDownload as Download } from "twenty-ui/icon";
import {
  R,
  usd,
  sum,
  opts,
  name,
  date,
  csv,
  Empty,
} from "../../../workflow-format";
const groupNames = ["Account", "Month", "Contact", "Type"];

export function CustomReport({ b, open, companyId }: any) {
  const storage = "saved-report-" + companyId;
  const [initial] = useState(() => {
    const defaults = { group: "Account", kind: "", account: "", contact: "" };
    try {
      const raw = localStorage.getItem(storage);
      if (raw === null) return { config: defaults, warning: "" };
      const view = JSON.parse(raw);
      if (view && typeof view.group === "string" &&
          Object.values(view).every(value => typeof value === "string") &&
          (groupNames.includes(view.group) ||
            b.customFields.some(f => "field:" + f.id === view.group)) &&
          (!view.field || b.customFields.some(f => String(f.id) === view.field)))
        return { config: { ...defaults, ...view }, warning: "" };
    } catch {
      // Storage can be disabled or contain an incomplete saved view.
    }
    return { config: defaults, warning: "Saved view unavailable. Showing default filters." };
  });
  const [config, save] = useState<R>(initial.config);
  const [warning, warn] = useState(initial.warning);
  const [saved, note] = useState(false);
  function set(k, v) {
    save({ ...config, [k]: v });
    note(false);
  }
  const identity = (c: R) =>
    c.crm_id ? c.crm_source + ":" + c.crm_id : String(c.id);
  const people = new Map<string, R>(b.contacts.map((c: R) => [identity(c), c]));
  const keyFor = (id: any) => {
    const c = b.contacts.find((c: R) => c.id == id);
    return c ? identity(c) : id;
  };
  const fields = b.customFields;
  const byAccount = new Map<number, R>(
    b.accounts.map((a) => [a.id, a.custom || {}]),
  );
  const rows = b.acts
    .filter(
      (a) =>
        a.day >= b.reports.start &&
        a.day <= b.reports.end &&
        (!config.kind || a.kind === config.kind) &&
        (!config.contact || keyFor(a.contact) == keyFor(config.contact)),
    )
    .flatMap((a) =>
      a.lines
        .filter((l) => !config.account || l.account == config.account)
        .map((l) => ({
          a,
          account: name(b.accounts, l.account),
          fields: { ...byAccount.get(l.account), ...entriesFor(a) },
          value: l.value,
        })),
    );
  const selected = rows.filter(
    (r) =>
      !config.field ||
      (r.fields[config.field] &&
        r.fields[config.field].value
          .toLowerCase()
          .includes((config.term || "").trim().toLowerCase())),
  );
  const extra = fields.filter((f) => selected.some((r) => r.fields[f.id]));
  const groups = new Map<string, any[]>();
  for (const r of selected) {
    const k = config.group.startsWith("field:")
      ? r.fields[config.group.slice(6)]?.value || "No value"
      : {
          Account: r.account,
          Month: r.a.day.slice(0, 7),
          Contact: r.a.party || "No contact",
          Type: r.a.kind,
        }[config.group];
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(r);
  }
  return (
    <>
      <div className="filters">
        <label>
          Group by
          <Picker
            aria-label="Group by"
            value={config.group}
            onChange={(e) => set("group", e.target.value)}
          >
            {groupNames.map((x) => (
              <option key={x}>{x}</option>
            ))}
            {fields.map((f) => (
              <option key={f.id} value={"field:" + f.id}>
                {f.label}
              </option>
            ))}
          </Picker>
        </label>
        {fields.length > 0 && (
          <label>
            Custom field
            <Picker
              aria-label="Filter by custom field"
              value={config.field || ""}
              onChange={(e) => {
                save({ ...config, field: e.target.value, term: "" });
                note(false);
              }}
            >
              <option value="">Any field</option>
              {fields.map((f) => (
                <option key={f.id} value={f.id}>
                  {f.label}
                </option>
              ))}
            </Picker>
          </label>
        )}
        {config.field && (
          <label>
            Value contains
            <TextField
              aria-label="Value contains"
              placeholder="Any value"
              value={config.term || ""}
              onChange={(e) => set("term", e.target.value)}
            />
          </label>
        )}
        <label>
          Account
          <Picker
            value={config.account}
            onChange={(e) => set("account", e.target.value)}
          >
            <option value="">All accounts</option>
            {opts(b.accounts)}
          </Picker>
        </label>
        <label>
          Contact
          <Picker
            value={keyFor(config.contact)}
            onChange={(e) => set("contact", e.target.value)}
          >
            <option value="">All contacts</option>
            {opts(Array.from(people, ([id, c]) => ({ id, name: c.name })))}
          </Picker>
        </label>
        <label>
          Entry type
          <Picker
            value={config.kind}
            onChange={(e) => set("kind", e.target.value)}
          >
            <option value="">All types</option>
            {Array.from(new Set<string>(b.acts.map((x) => x.kind))).map((x) => (
              <option key={x}>{x}</option>
            ))}
          </Picker>
        </label>
        <Action
          className="outline"
          onClick={() => {
            try {
              localStorage.setItem(storage, JSON.stringify(config));
              note(true);
              warn("");
            } catch {
              note(false);
              warn("Could not save this view. Your filters still apply here.");
            }
          }}
        >
          {saved ? "View saved" : "Save view"}
        </Action>
        {warning && <span role="alert">{warning}</span>}
        <Action
          className="outline"
          onClick={() =>
            csv("ledger-detail", [
              [
                "Date",
                "Transaction",
                "Type",
                "Contact",
                "Memo",
                "Account",
                "Debit",
                "Credit",
                ...extra.map((f) => f.label),
              ],
              ...selected.map(({ a, account, value, fields }) => [
                a.day,
                numberOf(a),
                a.kind,
                a.party,
                a.detail.description,
                account,
                Math.max(0, value) / 100,
                Math.max(0, -value) / 100,
                ...extra.map((f) => fields[f.id]?.value ?? ""),
              ]),
            ])
          }
        >
          <Download />
          CSV
        </Action>
      </div>
      {Array.from(groups).map(([key, group]) => (
        <details key={key}>
          <summary>
            {key} · {countLabel(group.length, "line")} · Debit{" "}
            {usd(sum(group, (x) => Math.max(0, x.value)))} / Credit{" "}
            {usd(sum(group, (x) => Math.max(0, -x.value)))}
          </summary>
          {group.map(({ a, account, value }, i) => (
            <Action
              key={i}
              className="line"
              onClick={() => open("detail", { a })}
            >
              {date(a.day)} · {numberOf(a)} · {account} ·{" "}
              {a.party || a.detail.description}
              <span>
                {value > 0 ? "Dr" : "Cr"} {usd(Math.abs(value))}
              </span>
            </Action>
          ))}
        </details>
      ))}
      {!selected.length && <Empty>No postings match these filters.</Empty>}
    </>
  );
}
