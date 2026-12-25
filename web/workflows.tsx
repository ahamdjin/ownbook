import { bankAmountCents, numberOf } from "./format";
import { Checkbox, Action, Picker, TextField } from "./ui";
import { FieldInputs } from "./settings/custom-fields/values";
import { parties } from "./directory";
import { IconPrinter as Printer } from "twenty-ui/icon";
import { usd, opts, date, banks, frequencies } from "./workflow-format";
import { Import } from "./pages/bank-transactions/import";
import { Terms } from "./pages/planning/terms";
function words(value: number): string {
  const ones =
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(
      " ",
    );
  if (value < 20) return ones[value];
  if (value < 100)
    return (
      "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split(
        " ",
      )[Math.floor(value / 10)] + (value % 10 ? "-" + ones[value % 10] : "")
    );
  for (const [n, label] of [
    [1e12, "trillion"],
    [1e9, "billion"],
    [1e6, "million"],
    [1e3, "thousand"],
    [100, "hundred"],
  ] as [number, string][])
    if (value >= n)
      return (
        words(Math.floor(value / n)) +
        " " +
        label +
        (value % n ? " " + words(value % n) : "")
      );
  return "";
}
export function ExtraForm({ b, m, action, change, close, busy, preview }: any) {
  const type = m.type,
    a = m.a;
  function field(
    label: string,
    k: string,
    kind = "text",
    step = "0.01",
    min = 0,
  ) {
    return (
      <label>
        {label}
        <TextField
          required
          type={kind}
          value={m[k] ?? ""}
          min={kind === "number" ? min : undefined}
          step={kind === "number" ? step : undefined}
          onChange={(e) => change({ [k]: e.target.value, preview: null })}
        />
      </label>
    );
  }
  function select(label: string, k: string, xs: any[]) {
    return (
      <label>
        {label}
        <Picker
          required
          value={m[k]}
          onChange={(e) => change({ [k]: e.target.value, preview: null })}
        >
          {opts(
            xs.map((x) => (typeof x === "string" ? { name: x, id: x } : x)),
          )}
        </Picker>
      </label>
    );
  }
  if (type === "import")
    return <Import {...{ b, m, action, change, busy, preview }} />;
  if (type === "terms")
    return <Terms terms={m.loan.terms} paid={m.loan.paid} />;
  if (type === "check")
    return (
      <>
        <p className="noPrint">
          For preprinted US check stock. Test the position on plain paper first.
          No signature or bank routing details are printed.
        </p>
        <div className="checkprint">
          <p>
            {b.company.name}
            <span>{date(a.day)}</span>
          </p>
          <div>
            {a.party}
            <b>{usd(a.total)}</b>
          </div>
          <p>
            {words(Math.floor(a.total / 100))} and{" "}
            {String(a.total % 100).padStart(2, "0")}/100 dollars
          </p>
          <small>Memo · {a.ref || numberOf(a)}</small>
        </div>
        <footer>
          <Action onClick={() => window.print()}>
            <Printer />
            Print check
          </Action>
        </footer>
      </>
    );
  const button = {
    settle: "Record settlement",
    correct: m.mode === "Void" ? "Void entry" : "Post reversal",
    job: "Create job",
    loan: m.preview ? "Record loan proceeds" : "Preview schedule",
    schedule: "Save schedule",
    reopen: "Reopen statement",
    trade: "Post " + m.side?.toLowerCase(),
    quote: "Update quote",
  }[type];
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        const { a, preview: result, type, ...data } = m;
        const payload = { ...data, op: type };
        if (type === "loan" && !result) preview(payload);
        else action(payload);
      }}
    >
      {type === "settle" ? (
        <>
          <div className="pair">
            {field("Settlement date", "day", "date")}
            {select("Bank account", "bank", banks(b))}
          </div>
          <div className="pair">
            {field(m.currency + " amount", "units", "number", "0.01", 0.01)}
            {field(
              "USD per " + m.currency,
              "rate",
              "number",
              "0.000001",
              0.000001,
            )}
          </div>
          <p>
            Bank amount · {usd(bankAmountCents(m.units, m.rate))}
          </p>
          <FieldInputs b={b} doc={m} change={change} />
        </>
      ) : type === "correct" ? (
        <>
          <p>
            {numberOf(a)} · {a.party || a.detail.description} · {usd(a.total)}
          </p>
          {select("Correction", "mode", ["Reverse", "Void"])}
          {m.mode === "Reverse" ? (
            field("Reversal date", "day", "date")
          ) : (
            <p>
              A void offsets the original amount on {date(a.day)}. Both entries
              remain in the register.
            </p>
          )}
          {field("Reason", "reason")}
        </>
      ) : type === "reopen" ? (
        <>
          <p>
            This releases the cleared entries and date lock for the latest
            statement. Its history will be preserved.
          </p>
          {field("Reason", "reason")}
        </>
      ) : type === "job" ? (
        <>
          {select("Customer or vendor", "contact", parties(b))}
          {field("Job name", "name")}
        </>
      ) : type === "schedule" ? (
        <>
          {select("Frequency", "frequency", frequencies)}
          {field("Next occurrence", "day", "date")}
          <FieldInputs b={b} doc={m} change={change} />
          <label className="inline">
            <Checkbox
              checked={!!m.resetAnchor}
              onCheckedChange={(checked) => change({ resetAnchor: checked })}
            />
            Use this day of the month for future occurrences
          </label>
        </>
      ) : type === "loan" ? (
        <>
          {field("Loan name", "name")}
          <div className="pair">
            {select("Deposit account", "bank", banks(b))}
            {field("Principal in USD", "principal", "number", "0.01", 0.01)}
          </div>
          <div className="pair">
            {field("Funding date", "day", "date")}
            {field("First payment", "first", "date")}
          </div>
          <div className="pair">
            {field("Annual interest %", "rate", "number", "0.0001")}
            {field("Term in months", "months", "number", "1", 1)}
          </div>
          {m.preview && <Terms terms={m.preview} />}
        </>
      ) : (
        <>
          {type === "trade" ? (
            <>
              <div className="pair">
                {field(
                  m.kind === "Currency" ? "Currency code" : "Ticker symbol",
                  "symbol",
                )}
                {select("Bank account", "bank", banks(b))}
              </div>
              <div className="pair">
                {select("Action", "side", ["Buy", "Sell"])}
                {field("Units", "units", "number", "0.000001", 0.000001)}
              </div>
            </>
          ) : (
            <h3>{m.symbol}</h3>
          )}
          <div className="pair">
            {field("Date", "day", "date")}
            {field("USD per unit", "price", "number", "0.000001", 0.000001)}
          </div>
          {type === "trade" && (
            <p>
              Bank {m.side === "Buy" ? "outflow" : "inflow"} ·{" "}
              {usd(bankAmountCents(m.units, m.price))}
            </p>
          )}
        </>
      )}
      <footer>
        <Action type="button" onClick={close}>
          Cancel
        </Action>
        <Action disabled={busy} className="primary">
          {button}
        </Action>
      </footer>
    </form>
  );
}
