import { Action, Tabs } from "../../ui";
import { countLabel, numberOf, SignedMoney } from "../../format";
import { Budget } from "./budget";
import { parties } from "../../directory";
import { useState } from "react";
import {
  IconPlus as Plus,
  IconChevronRight as ChevronRight,
} from "twenty-ui/icon";
import { usd, sum, name, date, banks, Empty } from "../../workflow-format";
export function Planning({ b, open, action, busy }: any) {
  const [tab, set] = useState("Budgets");
  return (
    <section className="panel work">
      <div className="tools">
        <Tabs items={["Budgets", "Jobs", "Loans"]} tab={tab} set={set} />
      </div>
      {tab === "Budgets" ? (
        <Budget b={b} action={action} busy={busy} />
      ) : tab === "Jobs" ? (
        <>
          <div className="between">
            <h2>Customer and vendor jobs</h2>
            <Action
              className="outline"
              disabled={!parties(b).length}
              onClick={() => open("job", { contact: parties(b)[0]?.id })}
            >
              <Plus />
              New job
            </Action>
          </div>
          {!b.jobs.length && (
            <Empty>
              {parties(b).length
                ? "Create a job, then select it when entering a sale, invoice, bill or expense."
                : "Add a person or company first."}
            </Empty>
          )}
          {b.jobs.map((j) => {
            const entries = b.acts.filter((a) => a.detail.job === j.id);
            const net = sum(
              entries,
              (a) =>
                -sum(a.lines, (l) =>
                  ["Income", "Expenses"].includes(
                    b.roles[b.accounts.find((x) => x.id === l.account).role],
                  )
                    ? l.value
                    : 0,
                ),
            );
            return (
              <details key={j.id}>
                <summary>
                  {j.name} · {name(b.contacts, j.contact)} · {countLabel(entries.length, "entry", "entries")} · Net <SignedMoney value={net} />
                </summary>
                {entries.map((a) => (
                  <Action
                    className="line"
                    key={a.id}
                    onClick={() => open("detail", { a })}
                  >
                    {numberOf(a)} · {a.detail.description}
                    <span>
                      <SignedMoney value={a.displayTotal ?? a.total} kind={a.kind} />
                    </span>
                  </Action>
                ))}
              </details>
            );
          })}
        </>
      ) : (
        <>
          <div className="between">
            <h2>Fixed-rate loans</h2>
            <Action
              className="outline"
              onClick={() =>
                open("loan", {
                  bank: banks(b)[0].id,
                  day: b.today,
                  months: 36,
                  rate: "",
                  first: "",
                })
              }
            >
              <Plus />
              New loan
            </Action>
          </div>
          {!b.loans.length && (
            <Empty>
              Preview a monthly repayment plan before recording the loan
              proceeds.
            </Empty>
          )}
          {b.loans.map((l) => {
            const t = l.terms[l.paid];
            return (
              <div className="row" key={l.id}>
                <span>
                  {l.name}
                  <small>
                    {t
                      ? "Next payment " + date(t.day) + " · " + usd(t.total)
                      : "Paid off"}{" "}
                    · {l.paid} of {l.terms.length} paid
                  </small>
                </span>
                <Action onClick={() => open("terms", { loan: l })}>
                  View schedule
                  <ChevronRight />
                </Action>
                {t && (
                  <Action
                    className="primary"
                    disabled={busy || t.day > b.today}
                    onClick={() =>
                      action(
                        { op: "instalment", id: l.id, n: t.n },
                        "Payment posted",
                      )
                    }
                  >
                    Record payment
                  </Action>
                )}
              </div>
            );
          })}
        </>
      )}
    </section>
  );
}
