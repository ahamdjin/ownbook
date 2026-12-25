import { Checkbox, Action, Picker, TextField } from "../../ui";
import { numberOf } from "../../format";
import { SignedMoney, sum, dt } from "../../format";

export function Reconcile({
  action,
  re,
  bankId,
  endDay,
  rec,
  options,
  bank,
  today,
  open,
  available,
  last,
  opening,
  net,
  diff,
  busy,
  statements,
  row,
}: any) {
  return (
    <section className="panel report reconcile-sheet">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          action(
            { ...re, op: "reconcile", bank: bankId, day: endDay },
            "Statement reconciled",
          );
        }}
      >
        <div className="filters">
          <label>
            Bank account
            <Picker
              value={bankId}
              onChange={(e) => rec({ bank: e.target.value, selected: [] })}
            >
              {options(bank)}
            </Picker>
          </label>
          <label>
            Statement date
            <TextField
              type="date"
              value={endDay}
              max={today}
              required
              onChange={(e) =>
                rec({ ...re, day: e.target.value, selected: [] })
              }
            />
          </label>
          <label>
            Closing balance
            <TextField
              type="number"
              step=".01"
              required
              value={re.closing ?? ""}
              onChange={(e) => rec({ ...re, closing: e.target.value })}
            />
          </label>
        </div>
        <div className="between tools">
          <Action
            type="button"
            className="link"
            onClick={() => open("import", { bank: bankId, format: "ISO" })}
          >
            Import statement
          </Action>
          <Action
            type="button"
            disabled={!available.some((a) => a.marked?.includes(bankId))}
            onClick={() =>
              rec({
                ...re,
                selected: available
                  .filter((a) => a.marked?.includes(bankId))
                  .map((a) => a.id),
              })
            }
          >
            Select cleared entries
          </Action>
          {last && (
            <Action
              type="button"
              onClick={() => open("reopen", { id: last.id })}
            >
              Reopen last statement
            </Action>
          )}
        </div>
        <div className="reconcile-totals">
          {[
            ["Beginning balance", opening],
            [
              "Payments",
              sum(
                available.filter(
                  (a) => re.selected.includes(a.id) && net(a) < 0,
                ),
                net,
              ),
            ],
            [
              "Deposits",
              sum(
                available.filter(
                  (a) => re.selected.includes(a.id) && net(a) > 0,
                ),
                net,
              ),
            ],
            [
              "Cleared balance",
              opening +
                sum(
                  available.filter((a) => re.selected.includes(a.id)),
                  net,
                ),
            ],
            ["Difference", re.closing ? diff : null],
          ].map(([name, value]) => (
            <div key={name}>
              <strong>
                {value == null ? (
                  "—"
                ) : (
                  <SignedMoney value={Number(value) || 0} />
                )}
              </strong>
              <small>{name}</small>
            </div>
          ))}
        </div>
        {last && <p>Last reconciled {dt(last.day)}</p>}
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Date</th>
                <th>Ref no.</th>
                <th>Payee or memo</th>
                <th className="right">Payment</th>
                <th className="right">Deposit</th>
                <th className="right">Cleared</th>
              </tr>
            </thead>
            <tbody>
              {available.map((a) => (
                <tr key={a.id}>
                  <td>{dt(a.day)}</td>
                  <td>{numberOf(a)}</td>
                  <td>{a.party || a.detail.description}</td>
                  <td className="right">
                    {net(a) < 0 ? <SignedMoney value={net(a)} /> : ""}
                  </td>
                  <td className="right">
                    {net(a) > 0 ? <SignedMoney value={net(a)} /> : ""}
                  </td>
                  <td className="right">
                    <Checkbox
                      aria-label={"Clear " + numberOf(a)}
                      checked={re.selected.includes(a.id)}
                      onCheckedChange={(checked) =>
                        rec({
                          ...re,
                          selected: checked
                            ? [...re.selected, a.id]
                            : re.selected.filter((i) => i !== a.id),
                        })
                      }
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <footer>
          Difference {re.closing ? <SignedMoney value={diff} /> : "—"}
          <Action
            className="primary"
            disabled={diff !== 0 || busy || !re.closing}
          >
            Reconcile statement
          </Action>
        </footer>
      </form>
      <h3>Reconciled statements</h3>
      {statements
        .filter((x) => x.account === bankId)
        .map((x) => row(dt(x.day), x.closing))}
    </section>
  );
}
