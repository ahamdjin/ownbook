import { Picker, TextField } from "../../ui";
import { useState } from "react";
import { IconPaperclip } from "twenty-ui/icon";
export const terms = ["0", "7", "14", "15", "30", "45", "60", "90"];
export function dueDate(day: string, t: string) {
  const time = Date.parse(day);
  return Number.isFinite(time)
    ? new Date(time + Number(t) * 86400000).toISOString().slice(0, 10)
    : "";
}
type Values = Record<string, any>;

export function fieldsFor(values: Values, patch: (changes: Values) => void) {
  return (key: string, label: string, props: Values = {}) => (
    <Field
      label={label}
      value={values[key]}
      set={(value) => patch({ [key]: value })}
      {...props}
    />
  );
}

export function Field({
  label,
  value,
  set,
  multiline = false,
  ...options
}: any) {
  const props = {
    ...options,
    "aria-label": label,
    value: value ?? "",
    onChange: (e: any) => set(e.target.value),
  };
  return (
    <label>
      {label}
      {multiline ? <textarea rows={2} {...props} /> : <TextField {...props} />}
    </label>
  );
}
export function Choice({ label, value, set, children, ...props }: any) {
  return (
    <label>
      {label}
      <Picker
        aria-label={label}
        value={value ?? ""}
        onChange={(e) => set(e.target.value)}
        {...props}
      >
        {children}
      </Picker>
    </label>
  );
}
export function Uploader({ logo = false, add, reading }: any) {
  const [err, fail] = useState("");
  const [loading, wait] = useState(false);
  return (
    <div className="file-control">
      <label>
        <IconPaperclip />
        {logo ? "Choose logo" : "Attach file"}
        <input
          type="file"
          disabled={loading}
          aria-label={logo ? "Choose logo" : "Attach file"}
          accept={
            logo
              ? "image/png,image/jpeg"
              : "image/png,image/jpeg,application/pdf"
          }
          onChange={async (e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (!f) return;
            fail("");
            wait(true);
            reading(true);
            try {
              if (
                f.size > (logo ? 1 : 5) * 1024 * 1024 ||
                ![
                  "image/png",
                  "image/jpeg",
                  ...(!logo ? ["application/pdf"] : []),
                ].includes(f.type)
              )
                throw Error("Choose a supported file within the size limit.");
              const data = await new Promise<string>((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () =>
                  resolve(String(reader.result).split(",")[1]);
                reader.onerror = () =>
                  reject(Error("Could not read this file."));
                reader.readAsDataURL(f);
              });
              add({ name: f.name, mime: f.type, data });
            } catch (e) {
              fail(e.message);
            } finally {
              wait(false);
              reading(false);
            }
          }}
        />
      </label>
      <small>
        {loading
          ? "Reading…"
          : logo
            ? "PNG or JPEG · 1 MB"
            : "PDF, PNG or JPEG · 5 MB each"}
      </small>
      {err && <span role="alert">{err}</span>}
    </div>
  );
}
