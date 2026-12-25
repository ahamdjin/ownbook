import { Action, TextField } from "../../../ui";
import { useState } from "react";
import { encode } from "../../../preservation/AdditionalExports";
import { Row } from "../format";

function toCents(value: string) {
  if (!/^\d{1,13}(\.\d{1,2})?$/.test(value)) return NaN;
  const [whole, fraction = ""] = value.split(".");
  return Number(whole) * 100 + Number(fraction.padEnd(2, "0"));
}

export function PaymentMatches({
  pending,
  company,
  capture,
  busy,
  save,
}: {
  pending: Row[];
  company: string;
  capture: string;
  busy: boolean;
  save: (p: Row) => Promise<void>;
}) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [error, fail] = useState("");
  const rows: string[][] = [];
  let valid = true;
  const used = new Map<string, number>();
  const fields = pending.map((payment, i) => {
    let sum = 0;
    const controls = payment.options.map((doc: Row, j: number) => {
      const key = i + "-" + j;
      const value = values[key] || "";
      const amount = toCents(value || "0");
      sum += amount;
      const total = (used.get(doc.id) || 0) + amount;
      used.set(doc.id, total);
      const invalid =
        !!value &&
        (!Number.isFinite(amount) ||
          amount <= 0 ||
          total > toCents(doc.balance));
      if (invalid) valid = false;
      if (amount > 0) rows.push([payment.id, doc.id, value]);
      return (
        <label key={key}>
          {payment.kind} {doc.number || doc.id} · {doc.day} · ${doc.balance}{" "}
          open
          <TextField
            value={value}
            disabled={busy}
            inputMode="decimal"
            placeholder="0.00"
            onChange={(e) =>
              setValues({ ...values, [key]: e.target.value.trim() })
            }
          />
          {invalid && (
            <span role="alert">
              Check the amount and the available balance.
            </span>
          )}
        </label>
      );
    });
    const unmatched = toCents(payment.remaining) - sum;
    if (unmatched !== 0) valid = false;
    return (
      <div key={i}>
        <p>
          <strong>{payment.party}</strong> · {payment.number || payment.id} ·{" "}
          {payment.day} · ${payment.remaining} to apply
        </p>
        <div className="backup-dates">{controls}</div>
        {Number.isFinite(unmatched) && (
          <p>
            {unmatched === 0
              ? "Matched"
              : unmatched > 0
                ? "Remaining $" + (unmatched / 100).toFixed(2)
                : "Over by $" + (-unmatched / 100).toFixed(2)}
          </p>
        )}
      </div>
    );
  });
  async function submit() {
    fail("");
    try {
      const csv = [
        "Payment ID,Target ID,Amount Applied",
        ...rows.map((r) =>
          r.map((v) => '"' + v.replaceAll('"', '""') + '"').join(","),
        ),
      ].join("\r\n");
      const file = new File([csv], "payment-links.csv");
      await save({
        capture,
        company,
        confirmed: true,
        files: [{ name: file.name, data: await encode(file) }],
      });
    } catch (e: any) {
      fail(e.message);
    }
  }
  return (
    <section aria-label="Match payments">
      <p>
        Apply each payment to the correct invoices or bills. Leave unrelated
        amounts empty. Review up to 20 payments at a time.
      </p>
      <details className="backup-summary">
        <summary>Match by CSV instead</summary>
        <p>
          Use one row per allocation. Enter the payment number, invoice or bill
          number and the amount applied. Use Add files to backup to upload your
          CSV.
        </p>
        <a
          download="payment-matches.csv"
          href="data:text/csv;charset=utf-8,Payment%20No%2CApplied%20To%2CAmount%20Applied%0D%0A"
        >
          Download CSV template
        </a>
      </details>
      {fields}
      <Action
        className="primary"
        disabled={busy || !valid || !rows.length}
        onClick={submit}
      >
        Save payment matches
      </Action>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
