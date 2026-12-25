import { Row } from "../format";
export function AgingCheck({
  result,
  blocked,
}: {
  result: Row;
  blocked: boolean;
}) {
  const formatValue = (v: any) =>
    v == null
      ? "Missing"
      : typeof v === "string"
        ? "$" + v
        : [
            v.kind,
            "Party " + v.party,
            v.balance != null ? "$" + v.balance : "Amount unavailable",
          ].join(" · ");
  const limited = Object.values(result).some(
    (s) => s.summary.state !== "matched" || s.detail.state !== "matched",
  );
  return (
    <details className="backup-summary" open={limited}>
      <summary>
        Open balances ·{" "}
        {blocked
          ? "Import blocked"
          : limited
            ? "Some checks unavailable"
            : "Matched"}{" "}
        · {result.Customer.asOf}
      </summary>
      <p>
        Net balances include unused credits and unapplied payments.{" "}
        {blocked
          ? "Compare the IDs below with the aging reports in QuickBooks. Capture again after checking the differences. Your backup is still available."
          : limited
            ? "Review the unchecked reports before relying on this book."
            : ""}
      </p>
      <div className="coverage-table">
        <table>
          <thead>
            <tr>
              <th>Account</th>
              <th>Local net</th>
              <th>QuickBooks net</th>
              <th>By party</th>
              <th>Open documents</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(result).map(([role, s]) => (
              <tr key={role}>
                <td>
                  {role === "Customer"
                    ? "Accounts receivable"
                    : "Accounts payable"}
                </td>
                <td>${s.net}</td>
                <td>
                  {s.summary.reported != null ? "$" + s.summary.reported : "—"}
                </td>
                {[s.summary, s.detail].map((check, i) => (
                  <td key={i}>
                    {check.state === "matched"
                      ? "Matched · " + (check.parties ?? check.documents)
                      : check.state === "ids-only"
                        ? "IDs only · " + check.documents
                        : check.state === "mismatch"
                          ? "Mismatch"
                          : "Unchecked"}
                    {check.reason && <small> {check.reason}</small>}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {blocked && (
        <div className="coverage-table">
          <table>
            <thead>
              <tr>
                <th>Source ID</th>
                <th>From documents</th>
                <th>From aging report</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(result).flatMap(([role, s]) =>
                [s.summary, s.detail].flatMap((check, i) =>
                  (check.rows || []).map((row: Row) => (
                    <tr key={role + i + row.id}>
                      <td>
                        {role} {i ? "document " : ""}
                        {row.id}
                      </td>
                      <td>{formatValue(row.local)}</td>
                      <td>{formatValue(row.reported)}</td>
                    </tr>
                  )),
                ),
              )}
            </tbody>
          </table>
        </div>
      )}
    </details>
  );
}
