import React from "react";

type Checkpoint = {
  source: string | null;
  posted: string;
  presentation: string;
  comparable: string;
};

type Proof = {
  currency: string;
  openingDate: string;
  closingDate: string;
  transactions: number;
  accounts: Array<{
    id: string;
    name: string;
    inBook: boolean;
    opening: Checkpoint;
    closing: Checkpoint;
  }>;
};

export function BalanceProof({ proof }: { proof: Proof }) {
  const adjusted = proof.accounts.some((row) =>
    [row.opening, row.closing].some((c) => c.presentation !== "0.00"),
  );
  return (
    <details className="backup-summary archive-fields">
      <summary>Opening and closing balances · {proof.transactions} transactions checked</summary>
      <p>
        The reopened book matched both QuickBooks trial balances at import.
        Amounts are in {proof.currency}. Credits are negative. A dash means
        QuickBooks omitted the account from that report.
      </p>
      {adjusted && <p>Comparable balances include the QuickBooks year-end transfer to retained earnings for display only. No extra entries were posted.</p>}
      <div className="coverage-table" role="region" aria-label="Balances by account" tabIndex={0}>
        <table>
          <thead>
            <tr>
              <th scope="col">Account</th>
              <th scope="col">As of</th>
              <th scope="col">QuickBooks</th>
              <th scope="col">Posted</th>
              {adjusted && <th scope="col">Year-end</th>}
              {adjusted && <th scope="col">Comparable</th>}
            </tr>
          </thead>
          <tbody>
            {proof.accounts.map((row) => (["opening", "closing"] as const).map((key) => (
              <tr key={row.id + key}>
                <th scope="row">{row.name}<small>ID {row.id}{!row.inBook && " · Archive only"}</small></th>
                <td>{key === "opening" ? proof.openingDate : proof.closingDate}</td>
                <td>{row[key].source ?? "—"}</td>
                <td>{row.inBook ? row[key].posted : "—"}</td>
                {adjusted && <td>{row[key].presentation}</td>}
                {adjusted && <td>{row[key].comparable}</td>}
              </tr>
            )))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
