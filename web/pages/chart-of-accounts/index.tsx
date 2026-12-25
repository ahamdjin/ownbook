import { Checkbox, InlineAction, Action, Picker } from "../../ui";
import { SignedMoney, dt } from "../../format";
import { useState } from "react";
import { IconColumns, IconChevronDown } from "twenty-ui/icon";
const standard = [
  "Number",
  "Group",
  "Type",
  "Debit",
  "Credit",
  "Balance",
  "Change",
];
const defaults = ["Number", "Group", "Type", "Balance"];
export function Chart({
  id,
  accounts,
  fields,
  search,
  find,
  edit,
  usd,
  pretty,
  reports,
}: any) {
  const optional = [...standard, ...fields.map((f) => "field:" + f.id)];
  const label = (k: string) =>
    k.startsWith("field:") ? fields.find((f) => f.id === k.slice(6))?.label : k;
  const storage = "ledger.columns.v1." + id;
  const [columns, setColumns] = useState<string[]>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(storage) || "null");
      return Array.isArray(saved) ? saved : defaults;
    } catch {
      return defaults;
    }
  });
  const [group, setGroup] = useState("All groups");
  const [hide, setHide] = useState(false);
  const [sort, order] = useState({ key: "Number", dir: 1 });
  const [error, fail] = useState(false);
  const visible = ["Account", ...optional.filter((k) => columns.includes(k))];
  const update = (value: string[]) => {
    setColumns(value);
    if (!value.includes(sort.key)) order({ key: "Account", dir: 1 });
    try {
      localStorage.setItem(storage, JSON.stringify(value));
      fail(false);
    } catch {
      fail(true);
    }
  };
  const groups = Array.from(
    new Set<string>(accounts.map((a) => a.group)),
  ).sort();
  const values = (a: any) => ({
    ...Object.fromEntries(
      fields.map((f) => ["field:" + f.id, a.custom?.[f.id]?.value || ""]),
    ),
    Account: a.name,
    Number: a.code,
    Group: a.group,
    Type: pretty(a.role),
    Debit: Math.max(a.net, 0),
    Credit: Math.max(-a.net, 0),
    Balance: a.net,
    Change: a.change,
  });
  const rows = accounts
    .filter(
      (a) =>
        (!hide || a.net) &&
        (group === "All groups" || a.group === group) &&
        find([
          a.name,
          pretty(a.role),
          a.code,
          a.group,
          ...Object.values<any>(a.custom || {}).map((f) => f.value),
        ]),
    )
    .map((a) => ({ a, cells: values(a) }));
  rows.sort((a, b) => {
    const x = a.cells[sort.key],
      y = b.cells[sort.key];
    return (
      sort.dir *
      (typeof x === "number" && typeof y === "number"
        ? x - y
        : String(x).localeCompare(String(y), "en", { numeric: true }))
    );
  });
  const money = (k: string) =>
    ["Balance", "Debit", "Credit", "Change"].includes(k);
  return (
    <section className="panel account-view">
      <div className="account-toolbar">
        <Picker
          aria-label="Account group"
          value={group}
          onChange={(e) => setGroup(e.target.value)}
        >
          {["All groups", ...groups].map((g) => (
            <option key={g} value={g}>
              {g}
            </option>
          ))}
        </Picker>
        <label>
          <Checkbox checked={hide} onCheckedChange={setHide} />
          Hide zero balances
        </label>
        {search}
        <details
          className="column-options"
          onKeyDown={(e) => {
            if (e.key === "Escape") e.currentTarget.open = false;
          }}
          onBlur={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget))
              e.currentTarget.open = false;
          }}
        >
          <summary>
            <IconColumns />
            Columns
            <IconChevronDown />
          </summary>
          <div
            onMouseDown={(e) => {
              if (
                !(e.target as Element).closest('button,input,[role="checkbox"]')
              )
                e.preventDefault();
            }}
          >
            {optional.map((k) => (
              <label key={k}>
                <Checkbox
                  checked={columns.includes(k)}
                  onCheckedChange={() =>
                    update(
                      columns.includes(k)
                        ? columns.filter((x) => x !== k)
                        : [...columns, k],
                    )
                  }
                />
                {label(k)}
              </label>
            ))}
            <Action onClick={() => update(defaults)}>Reset columns</Action>
          </div>
        </details>
      </div>
      {error && (
        <p role="alert">
          Columns changed for this session only. Browser storage is unavailable.
        </p>
      )}
      <div className="scroll">
        <table>
          <thead>
            <tr>
              {visible.map((k) => (
                <th
                  key={k}
                  className={money(k) ? "right" : ""}
                  aria-sort={
                    sort.key !== k
                      ? "none"
                      : sort.dir === 1
                        ? "ascending"
                        : "descending"
                  }
                >
                  <InlineAction
                    aria-label={label(k)}
                    onClick={() =>
                      order({ key: k, dir: sort.key === k ? -sort.dir : 1 })
                    }
                  >
                    {label(k)}
                    {sort.key === k ? (sort.dir === 1 ? " ↑" : " ↓") : ""}
                  </InlineAction>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(({ a, cells }) => (
              <tr key={a.id} onClick={() => edit(a)}>
                {visible.map((k) => (
                  <td key={k} className={money(k) ? "right" : ""}>
                    {k === "Account" ? (
                      <InlineAction>{a.name}</InlineAction>
                    ) : k === "Balance" || k === "Change" ? (
                      <SignedMoney value={cells[k]} />
                    ) : money(k) ? (
                      usd(cells[k])
                    ) : (
                      cells[k]
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length && (
        <p className="empty">No accounts match these filters.</p>
      )}
      <p className="chart-note">
        {rows.length} of {accounts.length} accounts · Through {dt(reports.end)}{" "}
        · Balances show debits as positive and credits as negative.
        {columns.includes("Change")
          ? " Change since " + dt(reports.start) + "."
          : ""}
      </p>
    </section>
  );
}
