import { usd, sum, date } from "../../../workflow-format";
export function Terms({ terms, paid = 0 }: any) {
  return (
    <>
      <h3>
        {terms.length} months · Total interest{" "}
        {usd(sum(terms, (t) => t.interest))}
      </h3>
      <div className="scroll terms">
        <table>
          <thead>
            <tr>
              <th>Due</th>
              <th>Principal</th>
              <th>Interest</th>
              <th>Payment</th>
              <th>Balance</th>
            </tr>
          </thead>
          <tbody>
            {terms.map((t) => (
              <tr key={t.n}>
                <td>
                  {t.n <= paid ? "✓ " : ""}
                  {date(t.day)}
                </td>
                <td>{usd(t.principal)}</td>
                <td>{usd(t.interest)}</td>
                <td>{usd(t.total)}</td>
                <td>{usd(t.balance)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
