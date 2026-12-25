import { Checkbox, Action, TextField } from "../../../ui";
import { SignedMoney } from "../../../format";
import { useState, useEffect } from "react";
import {
  R,
  usd,
  dec,
  sum,
  total,
  roles,
  numeric,
} from "../../../workflow-format";
export function Budget({ b, action, busy }: any) {
  const [month, select] = useState(b.today.slice(0, 7)),
    [amounts, edit] = useState<R>({}),
    [throughYear, repeat] = useState(false);
  useEffect(() => {
    edit({});
    repeat(false);
  }, [month, b.company.version]);
  const accounts = [...roles(b, "Income"), ...roles(b, "Expenses")];
  const values = accounts.map((a) => {
    const sign = b.roles[a.role] === "Income" ? -1 : 1;
    const saved = b.budgets.find(
      (x) => x.month === month && x.account === a.id,
    );
    const plan = amounts[a.id] ?? (saved ? dec(saved.amount) : "");
    const actual =
      sign *
      sum(
        b.acts.filter((x) => x.day.startsWith(month)),
        (x) => total(x, a.id),
      );
    return { a, plan, actual, variance: sign * (numeric(plan) - actual), sign };
  });
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        action(
          {
            op: "budget",
            amounts: Object.fromEntries(values.map((v) => [v.a.id, v.plan])),
            month,
            throughYear,
          },
          "Budget saved",
        );
      }}
    >
      <div className="between">
        <label>
          Budget month
          <TextField
            type="month"
            required
            value={month}
            onChange={(e) => select(e.target.value)}
          />
        </label>
        <label className="inline">
          <Checkbox checked={throughYear} onCheckedChange={repeat} />
          Copy through December, replacing later plans
        </label>
      </div>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Account</th>
              <th>Planned</th>
              <th className="right">Actual</th>
              <th className="right">Favorable / (unfavorable)</th>
            </tr>
          </thead>
          <tbody>
            {values.map(({ a, plan, actual, variance }) => (
              <tr key={a.id}>
                <td>
                  {a.name}
                  <small>{b.roles[a.role]}</small>
                </td>
                <td>
                  <TextField
                    aria-label={"Budget " + a.name}
                    className="smallInput"
                    type="number"
                    min="0"
                    step=".01"
                    placeholder="0.00"
                    value={plan}
                    onChange={(e) =>
                      edit({ ...amounts, [a.id]: e.target.value })
                    }
                  />
                </td>
                <td className="right">{usd(actual)}</td>
                <td className={"right " + (variance < 0 ? "Overdue" : "")}>
                  <SignedMoney value={variance} />
                </td>
              </tr>
            ))}
            <tr className="strong">
              <td>Net profit</td>
              <td>
                <SignedMoney
                  value={sum(values, (x) => -x.sign * numeric(x.plan))}
                />
              </td>
              <td className="right">
                <SignedMoney value={sum(values, (x) => -x.sign * x.actual)} />
              </td>
              <td className="right">
                <SignedMoney value={sum(values, (x) => x.variance)} />
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <footer>
        <Action className="primary" disabled={busy}>
          Save budget
        </Action>
      </footer>
    </form>
  );
}
