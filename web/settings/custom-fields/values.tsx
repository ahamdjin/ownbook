import { Action, Picker, TextField } from "../../ui";
import { useEffect, useRef, useState } from "react";
import { partyFor } from "../../movement";
import { parties } from "../../directory";
import { displayFields } from "./entries";
import "./style.css";
export { FieldManager } from ".";

type Row = Record<string, any>;
export { entriesFor, exportFields, rawFields, searchFields } from "./entries";

export function FieldValues({ fields = {}, paper = false, definitions }: any) {
  const values = displayFields(fields, definitions, paper);
  if (!values.length) return null;
  return (
    <div className={"cf-values" + (paper ? " cf-paper" : "")}>
      {values.map((f, i) => (
        <div key={i} className={f.print ? "" : "cf-private"}>
          <span>{f.label}</span>
          <strong>{f.value}</strong>
        </div>
      ))}
    </div>
  );
}
export function resetContactFields(b: Row, doc: Row) {
  const linked = new Set(
    b.customFields
      .filter(
        (f: Row) =>
          f.sourceObject === "companies" || f.sourceObject === "people",
      )
      .map((f: Row) => f.id),
  );
  return Object.fromEntries(
    Object.entries(doc.custom || {}).filter(([key]) => !linked.has(key)),
  );
}
export function fieldPreview(b: Row, doc: Row) {
  return Object.fromEntries(
    b.customFields
      .filter(
        (f: Row) =>
          f.active && f.kinds.includes(doc.kind) && doc.custom?.[f.id]?.trim(),
      )
      .map((f: Row) => [f.id, { ...f, value: doc.custom[f.id] }]),
  );
}

export function FieldInputs({ b, doc, change, manage, bookId, api }: any) {
  const [note, notify] = useState("");
  const [loading, wait] = useState(false);
  const raw = doc.custom || {};
  const all: Row[] = b.customFields;
  const fields = all.filter((f) => f.active && f.kinds.includes(doc.kind));
  const inactive = all.filter((f) => raw[f.id] && !fields.includes(f));
  const update = (key: string, value: string) =>
    change({ custom: { ...raw, [key]: value } });
  const contact = parties(b, partyFor(doc.kind)).find((x) => x.id == doc.contact);
  const sources = [
    [contact?.crm_source, contact?.crm_id],
    [
      "opportunities",
      doc.opportunityId ||
        (doc.ref?.startsWith("Twenty-") ? doc.ref.slice(7) : null),
    ],
    [
      "people",
      doc.opportunityId &&
        contact?.crm_source !== "people" &&
        doc.dealLinks?.personId,
    ],
    [
      "companies",
      doc.opportunityId &&
        contact?.crm_source !== "companies" &&
        doc.dealLinks?.companyId,
    ],
  ].filter(
    ([source, id]) =>
      api && id && fields.some((f) => f.sourceObject === source),
  );
  const target = [
    doc.contact,
    doc.ref,
    doc.opportunityId,
    JSON.stringify(raw),
    b.company.version,
  ].join("/");
  const current = useRef(target);
  current.current = target;
  useEffect(() => {
    notify("");
  }, [doc.contact, doc.ref, doc.opportunityId]);
  async function fill() {
    wait(true);
    notify("");
    try {
      const values = Object.assign(
        {},
        ...(await Promise.all(
          sources.map(([source, id]) =>
            api("/" + bookId + "/fields/" + source + "/" + id),
          ),
        )),
      );
      if (current.current !== target) return;
      const next = { ...raw };
      let count = 0;
      for (const f of fields)
        if (!raw[f.id] && values[f.id] != null) {
          next[f.id] = values[f.id];
          count++;
        }
      if (count) change({ custom: next });
      notify(
        count
          ? "Filled " +
              count +
              " empty field" +
              (count === 1 ? "" : "s") +
              ". Review before saving."
          : "No matching values for empty fields.",
      );
    } catch (e) {
      notify(e.message);
    } finally {
      wait(false);
    }
  }
  if (!fields.length && !inactive.length && !manage) return null;
  return (
    <section className="cf-inputs">
      <div className="cf-line">
        <h3>Custom fields</h3>
        <div>
          {sources.length > 0 && (
            <Action className="link" disabled={loading} onClick={fill}>
              Fill from CRM
            </Action>
          )}
          {manage && (
            <Action className="link" onClick={manage}>
              {fields.length ? "Manage fields" : "Add a field"}
            </Action>
          )}
        </div>
      </div>
      {note && <p role="status">{note}</p>}
      {fields.length > 0 && (
        <div className="cf-grid">
          {fields.map((f) => {
            const v = raw[f.id] || "";
            const opts = f.type === "Yes / No" ? ["Yes", "No"] : f.options;
            const props = {
              "aria-label": f.label,
              "aria-required": f.required,
              value: v,
              onChange: (e: any) => update(f.id, e.target.value),
            };
            return (
              <label key={f.id}>
                <span>
                  {f.label}
                  {f.required ? " *" : ""}
                  {f.print && doc.kind !== "Account" && (
                    <small className="cf-print-note"> · On PDF</small>
                  )}
                </span>
                {opts.length ? (
                  <Picker {...props}>
                    <option value="">Select</option>
                    {opts.map((o: string) => (
                      <option key={o} value={o}>
                        {o}
                      </option>
                    ))}
                  </Picker>
                ) : (
                  <TextField
                    {...props}
                    maxLength={1000}
                    type={f.type === "Date" ? "date" : "text"}
                    inputMode={f.type === "Number" ? "decimal" : "text"}
                  />
                )}
              </label>
            );
          })}
        </div>
      )}
      {inactive.map((f) => (
        <div className="cf-line" key={f.id}>
          <span>
            {f.label} · Inactive · {raw[f.id]}
          </span>
          <Action onClick={() => update(f.id, "")}>Clear value</Action>
        </div>
      ))}
    </section>
  );
}
