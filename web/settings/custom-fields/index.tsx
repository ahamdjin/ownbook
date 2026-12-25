import { Modal, Action, Picker, TextField, Checkbox } from "../../ui";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { scopes, objects } from "./definitions";
import { IconX, IconPlus } from "twenty-ui/icon";

type Row = Record<string, any>;
export function FieldManager({
  b,
  kind,
  saveAux,
  api,
  inline = false,
  close,
  busy,
  error,
  err,
}: any) {
  const [form, edit] = useState<Row>(null);
  const [catalog, set] = useState<Row[]>([]);
  const [notice, warn] = useState("");
  const fields: Row[] = b.customFields;
  useEffect(() => {
    let active = true;
    api("/crm/fields")
      .then((data: Row[]) => {
        if (active) set(data);
      })
      .catch(() => {
        if (active)
          warn("The CRM is offline. You can still create a local field.");
      });
    return () => {
      active = false;
    };
  }, []);
  const patch = (p: Row) => edit((prev) => ({ ...prev, ...p }));
  const start = (f?: Row) => {
    err("");
    edit(
      f
        ? { ...f, choices: f.options.join("\n") }
        : {
            label: "",
            type: "Text",
            kinds: [kind],
            active: true,
            required: false,
            print: false,
            choices: "",
          },
    );
  };
  const cancel = () => {
    if (!busy) {
      err("");
      form ? edit(null) : close();
    }
  };
  const save = async (e: any) => {
    e.preventDefault();
    const field = {
      ...form,
      options: form.choices
        .split("\n")
        .map((s: string) => s.trim())
        .filter(Boolean),
    };
    const res = await saveAux({ op: "customField", field });
    if (res) edit(null);
  };
  const content = (
    <>
      {(!inline || form) && (
        <div className="cf-line cf-head">
          <h2>
            {form
              ? form.id
                ? "Edit field"
                : "New custom field"
              : "Custom fields"}
          </h2>
          {!inline && (
            <Action
              disabled={busy}
              onClick={cancel}
              aria-label="Close custom fields"
            >
              <IconX />
            </Action>
          )}
        </div>
      )}
      {!form ? (
        <>
          <div className="cf-line cf-intro">
            <span>
              {b.company.name} · {fields.length}{" "}
              {fields.length === 1 ? "field" : "fields"}
            </span>
            <Action onClick={() => start()} className="primary">
              <IconPlus />
              New field
            </Action>
          </div>
          {fields.length === 0 && (
            <div className="cf-empty">
              <h3>Add details to your transactions</h3>
              <p>
                Use a project name, purchase order number or sales rep. Choose
                which forms and PDFs include each field.
              </p>
            </div>
          )}
          {fields.map((f) => (
            <div key={f.id} className="cf-line cf-record">
              <div>
                <strong>{f.label}</strong>{" "}
                {!f.active && <small>Inactive</small>}
                <p>
                  {f.type} ·{" "}
                  {f.kinds.map((k: string) => scopes[k] || k).join(", ")}
                </p>
                <small>
                  {[
                    f.fileSource
                      ? f.fileSource.provider + " file"
                      : f.qbo
                        ? "QuickBooks"
                        : f.sourceId
                          ? "CRM · " + objects[f.sourceObject]
                          : "",
                    f.required ? "Required" : "",
                    f.column ? "List column" : "",
                    f.print ? "On PDF" : "Internal",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </div>
              <Action
                className="link"
                aria-label={"Edit " + f.label}
                onClick={() => start(f)}
              >
                Edit
              </Action>
            </div>
          ))}
          {!inline && (
            <footer>
              <Action className="outline" onClick={close}>
                Done
              </Action>
            </footer>
          )}
        </>
      ) : (
        <form onSubmit={save}>
          {!form.id && catalog.length > 0 && (
            <label>
              Field source
              <Picker
                aria-label="Field source"
                value={form.sourceId || ""}
                onChange={(e) => {
                  const src = catalog.find((f) => f.id === e.target.value);
                  patch({
                    sourceId: src?.id,
                    sourceObject: src?.object,
                    label: src?.label || "",
                    type: src?.type || "Text",
                  });
                }}
              >
                <option value="">New field in this book</option>
                {catalog
                  .filter((f) => !fields.some((x) => x.sourceId === f.id))
                  .map((f) => (
                    <option key={f.id} value={f.id}>
                      {objects[f.object] +
                        " · " +
                        f.label +
                        (f.custom ? " (custom)" : "")}
                    </option>
                  ))}
              </Picker>
            </label>
          )}
          {notice && <small>{notice}</small>}
          {form.sourceId && (
            <small>
              Use Fill from CRM on a linked transaction to copy this value.
              Changes stay in this book.
            </small>
          )}
          <div className="cf-grid">
            <label>
              Field name
              <TextField
                required
                maxLength={80}
                aria-label="Field name"
                placeholder="e.g. Project ID"
                value={form.label}
                onChange={(e) => patch({ label: e.target.value })}
              />
            </label>
            <label>
              Type
              <Picker
                aria-label="Field type"
                disabled={!!form.id || !!form.sourceId}
                value={form.type}
                onChange={(e) => patch({ type: e.target.value })}
              >
                {["Text", "Number", "Date", "Dropdown", "Yes / No"].map((t) => (
                  <option key={t}>{t}</option>
                ))}
              </Picker>
            </label>
          </div>
          {form.type === "Dropdown" && (
            <label>
              Choices, one per line
              <textarea
                required
                rows={4}
                value={form.choices}
                onChange={(e) => patch({ choices: e.target.value })}
              />
            </label>
          )}
          <fieldset>
            <legend>Show on</legend>
            <div className="cf-grid">
              {Array.from(
                new Set<string>([...Object.keys(scopes), ...form.kinds]),
              ).map((k) => (
                <label key={k} className="cf-check">
                  <Checkbox
                    disabled={!scopes[k]}
                    checked={form.kinds.includes(k)}
                    onCheckedChange={(checked) =>
                      patch({
                        kinds: checked
                          ? [...form.kinds, k]
                          : form.kinds.filter((x) => x !== k),
                      })
                    }
                  />
                  {scopes[k] || k + " (imported)"}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="cf-flags">
            {form.id && (
              <label className="cf-check">
                <Checkbox
                  checked={form.active}
                  onCheckedChange={(checked) => patch({ active: checked })}
                />
                Active
              </label>
            )}
            <label className="cf-check">
              <Checkbox
                checked={form.required}
                onCheckedChange={(checked) => patch({ required: checked })}
              />
              Required when posting or saving an account
            </label>
            {form.kinds.some((k) => k !== "Account") && (
              <label className="cf-check">
                <Checkbox
                  checked={!!form.column}
                  onCheckedChange={(checked) => patch({ column: checked })}
                />
                Show as a column in transaction lists
              </label>
            )}
            {form.kinds.some((k) => k !== "Account") && (
              <label className="cf-check">
                <Checkbox
                  checked={form.print}
                  onCheckedChange={(checked) => patch({ print: checked })}
                />
                Show on printed transactions and PDFs
              </label>
            )}
            <small>
              Existing documents keep their original values and print settings.
              Internal fields are included in bookkeeping exports.
            </small>
          </div>
          {error && <div role="alert">{error}</div>}
          <footer>
            <Action disabled={busy} onClick={cancel}>
              Cancel
            </Action>
            <Action
              className="primary"
              type="submit"
              disabled={busy || !form.kinds.length}
            >
              {busy ? "Saving…" : "Save field"}
            </Action>
          </footer>
        </form>
      )}
    </>
  );
  if (inline)
    return (
      <section className="cf-dialog" aria-label="Custom fields">
        {content}
      </section>
    );
  return createPortal(
    <Modal
      className="cf-dialog"
      aria-label="Custom fields"
      dismiss={cancel}
    >
      {content}
    </Modal>,
    document.body,
  );
}
