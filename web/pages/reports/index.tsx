import { Action, Picker, TextField } from "../../ui";
import { CustomReport } from "./custom";
import { IconCheck as Check, IconPrinter as Printer } from "twenty-ui/icon";
import { numberOf, SignedMoney, dt, pretty, usd, sum } from "../../format";

export function Reports({
  id,
  range,
  runReport,
  report,
  rpt,
  dates,
  busy,
  checkBook,
  company,
  reports,
  b,
  open,
  group,
  row,
  profit,
  bs,
  cash,
  A,
  acts,
}: any) {
  return (
    <section className="panel report report-paper">
      <form
        className="filters"
        onSubmit={(e) => {
          e.preventDefault();
          runReport();
        }}
      >
        <label>
          Report
          <Picker value={report} onChange={(e) => rpt(e.target.value)}>
            {b.reportRows.map(({ recordId, title }) => (
              <option key={recordId}>{title}</option>
            ))}
          </Picker>
        </label>
        {["start", "end"].map((k) => (
          <label key={k}>
            {k === "start" ? "From" : "Through"}
            <TextField
              type="date"
              required
              value={range[k]}
              onChange={(e) => dates({ ...range, [k]: e.target.value })}
            />
          </label>
        ))}
        <Action className="primary">Run report</Action>
        <Action type="button" onClick={() => window.print()}>
          <Printer />
          Print
        </Action>
        <Action type="button" disabled={busy} onClick={checkBook}>
          <Check />
          {busy ? "Checking…" : "Check books"}
        </Action>
      </form>
      <div className="report-company">{company.name}</div>
      <h2>{report}</h2>
      <p>
        {["Balance sheet", "Trial balance"].includes(report)
          ? "As of "
          : dt(reports.start) + " – "}
        {dt(reports.end)} · USD
      </p>
      {report === "Custom detail" ? (
        <CustomReport key={id} b={b} open={open} companyId={id} />
      ) : report === "Profit & loss" ? (
        <>
          {group("Income")}
          {group("Expenses")}
          {row("Net profit", profit, true)}
        </>
      ) : report === "Balance sheet" ? (
        <>
          {group("Assets")}
          {group("Liabilities")}
          {group("Equity")}
          {row("Accumulated earnings", bs.Earnings)}
          {row(
            "Liabilities and equity",
            (bs.Liabilities || 0) + (bs.Equity || 0) + (bs.Earnings || 0),
            true,
          )}
        </>
      ) : report === "Cash flow" ? (
        <>
          {["opening", "operating", "investing", "financing", "closing"].map(
            (k) => row(pretty(k), cash[k], k === "closing"),
          )}
          <p>
            Based on bank movements. Mixed equipment bills are split
            proportionally as payments are applied.
          </p>
        </>
      ) : report === "Trial balance" ? (
        <table>
          <thead>
            <tr>
              <th>Account</th>
              <th>Debit</th>
              <th>Credit</th>
            </tr>
          </thead>
          <tbody>
            {A.map((a) => (
              <tr key={a.id}>
                <td>{a.name}</td>
                <td>{usd(Math.max(0, a.net))}</td>
                <td>{usd(Math.max(0, -a.net))}</td>
              </tr>
            ))}
            <tr>
              <td>Total</td>
              <td>{usd(sum(A, (a) => Math.max(0, a.net)))}</td>
              <td>{usd(sum(A, (a) => Math.max(0, -a.net)))}</td>
            </tr>
          </tbody>
        </table>
      ) : (
        <>
          {A.map((a) => {
            // Fiscal carry changes the trial balance, never the original postings.
            const closing = a.journalNet ?? a.net;
            return (
              <details key={a.id}>
                <summary>
                  {a.name} · <SignedMoney value={closing} />
                </summary>
                {row("Opening debit less credit", closing - a.change)}
                {acts
                  .filter((x) => x.day >= reports.start && x.day <= reports.end)
                  .slice()
                  .reverse()
                  .map((x) =>
                    x.lines
                      .filter((l) => l.account === a.id)
                      .map((l, i) => (
                        <Action
                          className="line"
                          key={x.id + "-" + i}
                          onClick={() => open("detail", { a: x })}
                        >
                          {dt(x.day)} · {numberOf(x)} ·{" "}
                          {x.party || x.detail.description}
                          <SignedMoney value={l.value} />
                        </Action>
                      )),
                  )}
                {row("Closing debit less credit", closing, true)}
              </details>
            );
          })}
        </>
      )}
    </section>
  );
}
