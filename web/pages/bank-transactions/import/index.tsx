import { Action, Picker } from "../../../ui";
import { numberOf, SignedMoney } from "../../../format";
import { useState } from "react";
import { R, opts, date, banks } from "../../../workflow-format";
export function Import({ b, m, change, preview, action, busy }: any) {
  const [choices, choose] = useState<R>({});
  const rows = m.preview || [];
  const selected = rows.flatMap((r) => {
    const v = choices[r.fingerprint];
    if (!v) return [];
    return [
      {
        fingerprint: r.fingerprint,
        ...(v.startsWith("m")
          ? { match: +v.slice(1) }
          : { account: +v, distinct: !!(r.matches.length || r.linked.length) }),
      },
    ];
  });
  const eligible = b.accounts.filter(
    (a) =>
      a.id != m.bank &&
      !["RECEIVABLE", "PAYABLE"].includes(a.role) &&
      !b.holdings.some((h) => h.account === a.id) &&
      !b.loans.some((l) => l.account === a.id),
  );
  function reset(p: R) {
    choose({});
    change({ ...p, preview: null });
  }
  return (
    <>
      <p>
        Choose a USD statement in CSV, QIF, OFX or QFX. CSV needs Date,
        Description and a signed Amount, or separate Debit and Credit columns.
      </p>
      <div className="pair">
        <label>
          Bank account
          <Picker
            value={m.bank}
            onChange={(e) => reset({ bank: +e.target.value })}
          >
            {opts(banks(b))}
          </Picker>
        </label>
        <label>
          Date order
          <Picker
            value={m.format}
            onChange={(e) => reset({ format: e.target.value })}
          >
            <option value="ISO">YYYY-MM-DD</option>
            <option value="MDY">MM/DD/YYYY</option>
            <option value="DMY">DD/MM/YYYY</option>
          </Picker>
        </label>
      </div>
      <label>
        Statement file
        <input
          type="file"
          accept=".csv,.ofx,.qfx,.qif"
          onChange={async (e) => {
            const f = e.target.files?.[0];
            reset({ body: f ? await f.text() : "" });
          }}
        />
      </label>
      <Action
        className="outline gap"
        disabled={busy || !m.body}
        onClick={() => {
          choose({});
          preview({ format: m.format, body: m.body, bank: m.bank });
        }}
      >
        Preview rows
      </Action>
      {rows.length > 0 && (
        <>
          <h3>
            {rows.length} {rows.length === 1 ? "entry" : "entries"} ·{" "}
            {rows.filter((r) => r.existing).length} previously imported
          </h3>
          {rows.map((r) => (
            <div className="importRow" key={r.fingerprint}>
              <span>
                {r.description}
                <small>
                  {date(r.day)} · <SignedMoney value={r.amount} />
                </small>
              </span>
              {r.existing ? (
                <b>Already imported</b>
              ) : (
                <label>
                  {r.linked.length
                    ? "Already linked elsewhere · check for duplicates"
                    : r.matches.length
                      ? "Possible match · review"
                      : "Post against"}
                  <Picker
                    value={choices[r.fingerprint] || ""}
                    onChange={(e) =>
                      choose({ ...choices, [r.fingerprint]: e.target.value })
                    }
                  >
                    <option value="">Skip</option>
                    {r.matches.map((i) => {
                      const a = b.acts.find((a) => a.id === i);
                      return (
                        <option key={i} value={"m" + i}>
                          Match {numberOf(a)} · {a.party || a.detail.description}
                        </option>
                      );
                    })}
                    <optgroup
                      label={
                        r.matches.length || r.linked.length
                          ? "Create a separate entry"
                          : "Create entry"
                      }
                    >
                      {eligible.map((a) => (
                        <option key={a.id} value={a.id}>
                          {r.matches.length || r.linked.length
                            ? "Separate · "
                            : ""}
                          {a.name}
                        </option>
                      ))}
                    </optgroup>
                  </Picker>
                </label>
              )}
            </div>
          ))}
          <footer>
            <small>Skipped rows will stay out of the books.</small>
            <Action
              className="primary"
              disabled={!selected.length || busy}
              onClick={() =>
                action(
                  {
                    op: "import",
                    bank: m.bank,
                    body: m.body,
                    format: m.format,
                    choices: selected,
                  },
                  "Statement selection saved",
                )
              }
            >
              Confirm {selected.length}{" "}
              {selected.length === 1 ? "entry" : "entries"}
            </Action>
          </footer>
        </>
      )}
    </>
  );
}
