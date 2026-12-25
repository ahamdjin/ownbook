import { Action } from "../../../ui";
import { fileUrl } from "../../../pages/invoices/preview";
import { Choice, fieldsFor, Uploader } from "../controls";
import { IconX } from "twenty-ui/icon";
export function Branding({
  b,
  bookId,
  manage,
  setReading,
  settings,
  configure,
}: any) {
  const pref = fieldsFor(settings, (changes) =>
    configure({ ...settings, ...changes }),
  );
  return (
    <>
      <section>
        <div className="inv-between">
          <h3>Business details</h3>
          {manage && (
            <Action className="link" onClick={manage}>
              Custom fields
            </Action>
          )}
        </div>
        <div className="inv-logo">
          {settings.logo && (
            <>
              <img src={fileUrl(bookId, settings.logo)} alt="Logo preview" />
              <Action
                aria-label="Remove logo"
                onClick={() => configure({ ...settings, logo: null })}
              >
                <IconX />
              </Action>
            </>
          )}
          <Uploader
            reading={setReading}
            logo
            add={(logo) => configure({ ...settings, logo })}
          />
        </div>
        {pref("business", "Business name", {
          placeholder: b.company.name,
          maxLength: 200,
        })}
        {pref("address", "Business address", {
          multiline: true,
          maxLength: 500,
        })}
        <div className="inv-grid">
          {pref("email", "Business email", { type: "email" })}
          {pref("phone", "Phone")}
        </div>
      </section>
      <section>
        <h3>Design</h3>
        <div className="inv-grid">
          <Choice
            label="Template"
            value={settings.template}
            set={(template) => configure({ ...settings, template })}
          >
            {["Classic", "Modern", "Compact"].map((x) => (
              <option key={x}>{x}</option>
            ))}
          </Choice>
          <label>
            Brand color
            <div className="inv-swatch">
              <input
                type="color"
                aria-label="Brand color"
                value={settings.color}
                onChange={(e) =>
                  configure({ ...settings, color: e.target.value })
                }
              />
              {settings.color}
            </div>
          </label>
        </div>
      </section>
    </>
  );
}
