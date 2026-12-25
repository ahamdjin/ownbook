import { bankState } from "../../movement";
import { numberOf } from "../../format";
import { Action, Picker, TextField, Tabs } from "../../ui";
import { SignedMoney } from "../../format";
import "./style.css";
import {
  exportFields,
  searchFields,
} from "../../settings/custom-fields/values";
import { useState } from "react";
import {
  IconUpload as ArrowUpFromLine,
  IconDownload as Download,
} from "twenty-ui/icon";
import {
  usd,
  sum,
  total,
  opts,
  date,
  banks,
  csv,
  Empty,
} from "../../workflow-format";
export function Register({ b, open, action, busy }: any) {
  const [id, setId] = useState(banks(b)[0].id),
    [tab, setTab] = useState("All"),
    [q, query] = useState(""),
    [from, setFrom] = useState(""),
    [to, setTo] = useState(b.today);
  const bank = banks(b).some((a) => a.id == id);
  let balance = 0;
  const rows = b.acts
    .slice()
    .reverse()
    .flatMap((a) => {
      const amount = total(a, id);
      if (!amount || a.day > to || (bank && a.day > b.today)) return [];
      if (!bank || !a.voided) balance += amount;
      const state = bankState(a, id, b.today);
      if (
        a.day < from ||
        (tab !== "All" && state !== tab) ||
        ![
          a.bankDescriptions?.[id],
          a.detail.description,
          a.ref,
          a.num,
          numberOf(a),
          a.party,
          ...searchFields(a),
        ]
          .join(" ")
          .toLowerCase()
          .includes(q.toLowerCase())
      )
        return [];
      return [{ a, amount, balance, state }];
    })
    .reverse();
  const extra = exportFields(
    rows.map((r) => r.a),
    b.customFields,
  );
  return (
    <section className="panel work bank-register">
      <div className="between">
        <label>
          Account
          <Picker
            value={id}
            onChange={(e) => {
              setId(+e.target.value);
              if (to > b.today) setTo(b.today);
              setTab("All");
            }}
          >
            {opts(b.accounts)}
          </Picker>
        </label>
        {bank && (
          <div className="bank-activity">
            <div>
              <small>
                Money in ·{" "}
                {rows.filter((r) => !r.a.voided && r.amount > 0).length}
              </small>
              <strong>
                <SignedMoney
                  value={sum(rows, (r) =>
                    r.a.voided ? 0 : Math.max(0, r.amount),
                  )}
                />
              </strong>
            </div>
            <div>
              <small>
                Money out ·{" "}
                {rows.filter((r) => !r.a.voided && r.amount < 0).length}
              </small>
              <strong>
                <SignedMoney
                  value={sum(rows, (r) =>
                    r.a.voided ? 0 : Math.min(0, r.amount),
                  )}
                />
              </strong>
            </div>
          </div>
        )}
        <div className="balance">
          <small>Balance through {date(to || b.today)}</small>
          <h2>
            <SignedMoney value={balance} />
          </h2>
        </div>
      </div>
      <div className="filters">
        <label>
          From
          <TextField
            type="date"
            value={from}
            onChange={(e) => setFrom(e.target.value)}
          />
        </label>
        <label>
          Through
          <TextField
            type="date"
            value={to}
            max={bank ? b.today : undefined}
            onChange={(e) =>
              setTo(
                bank && e.target.value > b.today
                  ? b.today
                  : e.target.value || b.today,
              )
            }
          />
        </label>
        <label>
          Search register
          <TextField
            type="search"
            placeholder="Name, memo, reference"
            value={q}
            onChange={(e) => query(e.target.value)}
          />
        </label>
        <Action
          className="outline"
          onClick={() =>
            csv("register", [
              [
                "Date",
                "Number",
                "Contact",
                "Description",
                "Memo",
                "Amount",
                "Running balance",
                "Status",
                ...extra.headers,
              ],
              ...rows.map(({ a, amount, balance, state }) => [
                a.day,
                numberOf(a),
                a.party,
                a.bankDescriptions?.[id] || a.detail.description || a.ref,
                a.detail.description,
                amount / 100,
                balance / 100,
                bank ? state : "",
                ...extra.values(a),
              ]),
            ])
          }
        >
          <Download />
          CSV
        </Action>
      </div>
      {bank && (
        <div className="between tools">
          <Tabs
            tab={tab}
            set={setTab}
            items={["All", "Open", "Cleared", "Reconciled", "Voided"]}
          />
          <Action
            className="outline"
            onClick={() => open("import", { bank: id, format: "ISO" })}
          >
            <ArrowUpFromLine />
            Import statement
          </Action>
        </div>
      )}
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Date</th>
              <th>Description</th>
              <th>From/To</th>
              {bank && <th>Status</th>}
              <th className="right">{bank ? "Spent" : "Debit"}</th>
              <th className="right">{bank ? "Received" : "Credit"}</th>
              <th className="right">Balance</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ a, amount, balance, state }) => (
              <tr key={a.id} onClick={() => open("detail", { a })}>
                <td>{date(a.day)}</td>
                <td>
                  <Action className="link">
                    {a.bankDescriptions?.[id] ||
                      a.detail.description ||
                      a.ref ||
                      numberOf(a)}
                  </Action>
                  <small>{numberOf(a)}</small>
                </td>
                <td>
                  {a.party || "—"}
                  {a.ref && <small>{a.ref}</small>}
                </td>
                {bank && (
                  <td>
                    {state === "Voided" || state === "Reconciled" ? (
                      <span className={state === "Voided" ? "tag" : "tag Paid"}>{state}</span>
                    ) : (
                      <Action
                        disabled={busy}
                        title="Toggle cleared status"
                        className={"tag " + state}
                        onClick={(e) => {
                          e.stopPropagation();
                          action(
                            { op: "mark", id: a.id, bank: id },
                            state === "Open"
                              ? "Marked cleared"
                              : "Cleared mark removed",
                          );
                        }}
                      >
                        {state}
                      </Action>
                    )}
                  </td>
                )}
                <td className="right">
                  {bank ? (
                    !a.voided && amount < 0 ? (
                      <SignedMoney value={amount} />
                    ) : (
                      "—"
                    )
                  ) : amount > 0 ? (
                    usd(amount)
                  ) : (
                    "—"
                  )}
                </td>
                <td className="right">
                  {bank ? (
                    !a.voided && amount > 0 ? (
                      <SignedMoney value={amount} />
                    ) : (
                      "—"
                    )
                  ) : amount < 0 ? (
                    usd(-amount)
                  ) : (
                    "—"
                  )}
                </td>
                <td className="right strong">
                  <SignedMoney value={balance} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!rows.length && <Empty>No entries match this view.</Empty>}
      <p className="hint">
        Balances include earlier and filtered entries. Debits increase this
        column.{" "}
        {bank
          ? "Select an open status to mark it cleared before reconciliation."
          : ""}
      </p>
    </section>
  );
}
