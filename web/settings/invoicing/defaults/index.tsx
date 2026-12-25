import { dueLabel } from "../../../pages/invoices/preview";
import { Choice, fieldsFor, terms } from "../controls";
export function Defaults({ settings, configure }: any) {
  const pref = fieldsFor(settings, (changes) =>
    configure({ ...settings, ...changes }),
  );
  return (
    <>
      <section>
        <h3>Defaults for new invoices</h3>
        <div className="inv-grid">
          <Choice
            label="Default terms"
            value={settings.terms}
            set={(terms) => configure({ ...settings, terms })}
          >
            {terms.map((x) => (
              <option key={x} value={x}>
                {dueLabel(x)}
              </option>
            ))}
          </Choice>
          {pref("taxRate", "Default sales tax %", {
            type: "number",
            min: 0,
            max: 100,
            step: "0.0001",
            placeholder: "0",
          })}
        </div>
        {pref("notes", "Message to customer", {
          multiline: true,
          maxLength: 2000,
        })}
        {pref("instructions", "Payment instructions", {
          multiline: true,
          maxLength: 2000,
        })}
      </section>
    </>
  );
}
