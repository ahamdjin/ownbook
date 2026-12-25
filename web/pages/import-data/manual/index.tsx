import { Checkbox, Action, Picker, TextField } from "../../../ui";
import { uploadLimit, exceedsLimit } from "../../../preservation/limits";
import { QuickBooksGuide } from "../quickbooks";
import { XeroGuide } from "../xero";
import { useState, useRef, useLayoutEffect, type ReactNode } from "react";
import { IconUpload, IconX, IconFile } from "twenty-ui/icon";
import { encode } from "../../../preservation/AdditionalExports";
import { type Row, validCompanyId } from "../format";

export type FileImportProps = {
  current?: Row;
  xero?: boolean;
  connection?: ReactNode;
  receipt?: Row;
  busy: boolean;
  save: (p: Row) => Promise<void>;
};
const size = (bytes: number) =>
  bytes < 1024 * 1024
    ? Math.ceil(bytes / 1024) + " KB"
    : (bytes / (1024 * 1024)).toFixed(1) + " MB";
export function FileSteps({
  step,
  xero,
}: {
  step: "upload" | "company" | "review";
  xero: boolean;
}) {
  return (
    <div className="file-journey" aria-label="File import steps" role="group">
      <span aria-current={step === "upload" ? "step" : undefined}>
        1. Files
      </span>
      <span aria-current={step === "company" ? "step" : undefined}>
        2. {xero ? "Organisation" : "Company"}
      </span>
      <span aria-current={step === "review" ? "step" : undefined}>
        3. Review
      </span>
    </div>
  );
}

export function ExportFiles({
  current,
  receipt,
  busy,
  save,
  xero = false,
  connection,
}: FileImportProps) {
  const [files, choose] = useState<File[]>([]);
  const [storageOnly, setStorageOnly] = useState(false);
  const [fiscalStartMonth, setFiscalStartMonth] = useState(1);
  const [dateOrder, setDateOrder] = useState("MDY");
  const [currency, setCurrency] = useState("");
  const [name, setName] = useState("");
  const [companyType, setCompanyType] = useState("production");
  const [companyId, identify] = useState("");
  const [from, start] = useState("");
  const [through, end] = useState("");
  const [uploadId, selectUpload] = useState("");
  const savedUploads: Row[] = receipt?.savedUploads ?? [];
  const saved = savedUploads.find((row) => row.id === uploadId);
  const [replacement, replace] = useState("");
  const [confirmed, confirm] = useState(false);
  const [reading, read] = useState(false);
  const [dragging, drag] = useState(false);
  const [error, fail] = useState("");
  const [step, go] = useState<"upload" | "company">("upload");
  const input = useRef<HTMLInputElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const previousStep = useRef(step);
  useLayoutEffect(() => {
    if (previousStep.current === step) return;
    previousStep.current = step;
    heading.current?.closest("main")?.scrollTo(0, 0);
    heading.current?.focus({ preventScroll: true });
  }, [step]);
  const disabled = busy || reading;
  const adding = !!current;
  const bytes = files.reduce((s, f) => s + f.size, 0);
  const datesInvalid = from && through && from > through;
  const normalizedId = companyId.trim();
  const idInvalid = !!normalizedId && !validCompanyId(normalizedId, xero);
  function add(batch: File[]) {
    if (!batch.length || disabled) return;
    const updated = [...files, ...batch];
    const bad = batch.find((f) => !f.size);
    if (bad) return fail(bad.name + " is empty. Choose another file.");
    if (exceedsLimit(updated))
      return fail(
        uploadLimit + ". Your earlier selection is unchanged.",
      );
    choose(updated);
    fail("");
    confirm(false);
  }
  async function submit() {
    fail("");
    read(true);
    try {
      const batch = [];
      const seen = new Map<string, string>();
      for (const f of files) {
        const data = await encode(f);
        if (seen.has(data))
          throw new Error(
            f.name +
              " has the same contents as " +
              seen.get(data) +
              ". Remove one copy and retry.",
          );
        seen.set(data, f.name);
        batch.push({ name: f.name, data });
      }
      await save({
        company: adding ? current.name : name.trim(),
        savedUpload: saved?.id,
        replaceOriginal: replacement || undefined,
        companyId: adding ? undefined : normalizedId,
        companyType: adding || xero ? undefined : companyType,
        from: adding ? undefined : from,
        through: adding ? undefined : through,
        confirmed,
        storageOnly,
        dateOrder: adding ? undefined : dateOrder,
        fiscalStartMonth: adding ? undefined : fiscalStartMonth,
        currency,
        files: batch,
        capture: adding ? receipt.capture : undefined,
      });
    } catch (e: any) {
      fail(e.message);
    } finally {
      read(false);
    }
  }
  const ready = adding || step === "company";
  return (
    <>
      {!adding && <FileSteps step={step} xero={xero} />}
      <div className="import-heading">
        <h2 tabIndex={-1} ref={heading}>
          {adding
            ? "Add files to " + current.name
            : step === "upload"
              ? xero
                ? "Import Xero files"
                : "Import QuickBooks files"
              : xero
                ? "Confirm your organisation"
                : "Confirm your company"}
        </h2>
        <p>
          {adding
            ? "We’ll save a new copy and keep the original backup."
            : step === "upload"
              ? xero
                ? "Use one Xero organisation’s USD accrual reports for a working book. You can also save files in any currency."
                : "Use one company’s USD accrual reports for a working book. You can also save files in any currency."
              : xero
                ? "Use the Xero organisation ID if known. Otherwise enter a unique local code and reuse it for this organisation."
                : "Use the company name and reporting dates shown on your QuickBooks exports."}
        </p>
      </div>
      {step === "upload" ? (
        <>
          {connection}
          {adding && (
            <div className="import-next">
              <strong>{receipt.period.filter(Boolean).join(" – ")}</strong>
              <p>
                {receipt.fileReview?.blocked ||
                  (xero
                    ? "Add a missing file or replace an earlier upload. Your existing workspace stays unchanged."
                    : current.fileImport
                      ? "Select a saved file below to correct it, or add a missing report."
                      : "The API provides your transactions. Reports check the totals and can fill missing contact details.")}
              </p>
            </div>
          )}
          {adding && !!savedUploads.length && (
            <div className="import-fields">
              <label>
                File source
                <Picker
                  value={uploadId}
                  disabled={disabled || !!files.length || !!replacement}
                  onChange={(e) => {
                    selectUpload(e.target.value);
                    confirm(false);
                    fail("");
                  }}
                >
                  <option value="">Upload new files</option>
                  {savedUploads.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.files.length === 1
                        ? item.files[0]
                        : item.files.length + " saved files"}{" "}
                      · {item.date} UTC · {item.id.slice(0, 8)}
                    </option>
                  ))}
                </Picker>
              </label>
              {saved ? (
                <div aria-label="Saved originals">
                  <strong>Reuse these originals</strong>
                  <ul>
                    {saved.files.map((file: string, i: number) => (
                      <li key={i}>{file}</li>
                    ))}
                  </ul>
                  <p>
                    Transactions come from the connected backup. We’ll check the
                    reports again and keep both earlier backups.
                  </p>
                </div>
              ) : (
                <p>
                  {files.length || replacement
                    ? "Clear your selection to reuse a saved upload."
                    : "You can also select a saved upload for this company."}
                </p>
              )}
            </div>
          )}
          {!saved && adding && !!receipt.fileReview?.originals?.length && (
            <div className="import-fields">
              <label>
                How should we use these files?
                <Picker
                  value={replacement}
                  disabled={disabled}
                  onChange={(e) => {
                    replace(e.target.value);
                    confirm(false);
                    fail("");
                  }}
                >
                  <option value="">Add to the backup</option>
                  {receipt.fileReview.originals.map((r: Row) => (
                    <option key={r.sha256} value={r.sha256}>
                      Replace {r.name} · {r.sha256.slice(0, 8)}
                    </option>
                  ))}
                </Picker>
              </label>
              {replacement && (
                <p>
                  Upload the corrected original. For a ZIP or workbook, include
                  all reports and supporting files again. The previous backup
                  stays available.
                </p>
              )}
            </div>
          )}
          {!saved && (
            <>
              <div
                className={"file-drop" + (dragging ? " dragging" : "")}
                data-has-files={files.length > 0 || undefined}
                onDragOver={(e) => {
                  e.preventDefault();
                  drag(true);
                }}
                onDragLeave={() => drag(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  drag(false);
                  add(Array.from(e.dataTransfer.files));
                }}
              >
                <IconUpload size={24} />
                <div>
                  <strong>
                    {files.length
                      ? "Drop more files here"
                      : "Drop your files here"}
                  </strong>
                  <small>
                    {files.length
                      ? uploadLimit
                      : "ZIP, Excel, CSV and attachments · " + uploadLimit}
                  </small>
                </div>
                <input
                  ref={input}
                  type="file"
                  hidden
                  multiple
                  aria-label={xero ? "Xero exports" : "QuickBooks exports"}
                  disabled={disabled}
                  onChange={(e) => {
                    add(Array.from(e.target.files || []));
                    e.target.value = "";
                  }}
                />
                <Action
                  className={files.length ? "outline" : "primary"}
                  disabled={disabled}
                  onClick={() => input.current?.click()}
                >
                  {files.length ? "Add more files" : "Choose files"}
                </Action>
              </div>
              {files.map((f, i) => (
                <div key={i} className="chosen-file">
                  <IconFile size={15} />
                  <span className="upload-name">{f.name}</span>
                  <span className="file-total">{size(f.size)}</span>
                  <Action
                    aria-label={"Remove " + f.name}
                    disabled={disabled}
                    onClick={() => {
                      choose(files.filter((_, j) => j !== i));
                      confirm(false);
                      fail("");
                    }}
                  >
                    <IconX size={14} />
                  </Action>
                </div>
              ))}
            </>
          )}
        </>
      ) : (
        <>
          <div className="check-selection">
            <details>
              <summary>
                {files.length} {files.length === 1 ? "file" : "files"} selected
                · {size(bytes)}
              </summary>
              {files.map((file, i) => (
                <div className="chosen-file" key={i}>
                  <IconFile size={15} />
                  <span className="upload-name">{file.name}</span>
                  <span className="file-total">{size(file.size)}</span>
                </div>
              ))}
            </details>
            <Action
              className="link"
              disabled={disabled}
              onClick={() => {
                go("upload");
                fail("");
              }}
            >
              Edit files
            </Action>
          </div>
          <label className="confirm-files">
            <Checkbox
              checked={storageOnly}
              disabled={disabled}
              onCheckedChange={(checked) => {
                setStorageOnly(checked);
                confirm(false);
                fail("");
              }}
            />
            Save originals only
          </label>
          {storageOnly && (
            <p role="status">
              For any currency or accounting basis. You can download and restore
              the files. No working book or transactions will be created.
            </p>
          )}
          <div className="import-fields" onChange={() => confirm(false)}>
            <label>
              {xero ? "Organisation name" : "Company name"}
              <TextField
                value={name}
                maxLength={120}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <label>
              {xero ? "Organisation ID or local code" : "QuickBooks company ID"}
              <TextField
                value={companyId}
                aria-invalid={!!idInvalid}
                aria-describedby={xero ? undefined : "qb-id-help"}
                inputMode={xero ? "text" : "numeric"}
                placeholder={xero ? "Organisation ID or code" : "Numbers only"}
                onChange={(e) => identify(e.target.value)}
              />
            </label>
            {!storageOnly && (
              <label>
                Report date format
                <Picker
                  value={dateOrder}
                  onChange={(e) => {
                    setDateOrder(e.target.value);
                    confirm(false);
                  }}
                >
                  <option value="MDY">Month / day / year or ISO</option>
                  <option value="DMY">Day / month / year or ISO</option>
                </Picker>
              </label>
            )}
            {storageOnly && (
              <label>
                Currency code (optional)
                <TextField
                  value={currency}
                  maxLength={3}
                  placeholder="EUR"
                  onChange={(e) => setCurrency(e.target.value.toUpperCase())}
                />
              </label>
            )}
            {!storageOnly && (
              <label>
                Financial year starts in
                <Picker
                  value={String(fiscalStartMonth)}
                  onChange={(e) => {
                    setFiscalStartMonth(Number(e.target.value));
                    confirm(false);
                  }}
                >
                  {Array.from({ length: 12 }, (_, i) => (
                    <option key={i} value={i + 1}>
                      {new Date(2024, i, 1).toLocaleString("en", { month: "long" })}
                    </option>
                  ))}
                </Picker>
              </label>
            )}
            {!xero && (
              <label>
                First date
                <input
                  type="date"
                  value={from}
                  onChange={(e) => start(e.target.value)}
                />
              </label>
            )}
            {(!xero || !storageOnly) && (
              <label>
                {xero ? "Trial balance date (optional)" : "Last date"}
                <input
                  type="date"
                  aria-invalid={!!datesInvalid}
                  aria-describedby={datesInvalid ? "import-period-error" : undefined}
                  value={through}
                  onChange={(e) => end(e.target.value)}
                />
              </label>
            )}
            {!xero && (
              <label>
                Company type
                <Picker
                  value={companyType}
                  onChange={(e) => {
                    setCompanyType(e.target.value);
                    confirm(false);
                  }}
                >
                  <option value="production">QuickBooks Online</option>
                  <option value="sandbox">Intuit sandbox</option>
                </Picker>
              </label>
            )}
          </div>
          {!xero && (
            <p id="qb-id-help" className="import-hint">
              Find the company ID in QuickBooks under{" "}
              <b>Settings → Subscriptions and billing</b>.
            </p>
          )}
          {idInvalid && (
            <p role="alert">
              {xero
                ? "Use letters, numbers, underscores or hyphens."
                : "Use the numeric company ID, up to 32 digits."}
            </p>
          )}
          {datesInvalid && (
            <p id="import-period-error" role="alert">
              The last date must be on or after the first date.
            </p>
          )}
        </>
      )}
      {ready && (
        <label className="confirm-files">
          <Checkbox
            checked={confirmed}
            disabled={disabled}
            onCheckedChange={(checked) => confirm(checked)}
          />
          {storageOnly
            ? "I’ve checked that these originals belong to this company."
            : xero
              ? "These exports belong to the same organisation, use USD and accrual accounting, and cover the same reporting period."
              : adding
                ? "These files belong to this company and match the selected reporting period."
                : "These files belong to this company and use USD and accrual accounting. I’ll include the full history before creating a workspace."}
        </label>
      )}
      {error && <p role="alert">{error}</p>}
      {(ready || files.length > 0) && (
        <div className="import-footer">
          {step === "upload" && files.length > 0 && (
            <span role="status" className="file-total">
              {files.length} {files.length === 1 ? "file" : "files"} ·{" "}
              {size(bytes)}
            </span>
          )}
          {ready ? (
            <Action
              className="primary"
              disabled={
                disabled ||
                !confirmed ||
                (!files.length && !saved) ||
                (!adding &&
                  (!name.trim() ||
                    !normalizedId ||
                    !!idInvalid ||
                    (!xero && (!from || !through)) ||
                    !!datesInvalid))
              }
              onClick={submit}
            >
              {reading
                ? "Reading files…"
                : storageOnly
                  ? "Save originals"
                  : "Save and review files"}
            </Action>
          ) : (
            <Action
              className="primary"
              disabled={disabled || !files.length}
              onClick={() => {
                go("company");
                fail("");
              }}
            >
              Continue
            </Action>
          )}
        </div>
      )}
      {step === "upload" && !saved && (
        <section className="import-prep" aria-label="Export help">
          <h3>{adding ? "Report guide" : "What to include"}</h3>
          {xero ? (
            <XeroGuide combined={adding && !receipt?.fileReview?.manual} />
          ) : (
            <QuickBooksGuide combined={!!current?.canAddExports && !current.fileImport} />
          )}
          {(!adding || receipt?.fileReview?.manual) && (
            <details className="backup-summary">
              <summary>Bring over bank reconciliation</summary>
              <p>
                Include a Bank Reconciliation CSV with one row per transaction.
                Use Account, Date, {xero ? "Journal ID" : "Transaction ID"} or Reference,
                Cleared (Yes or No), Statement Date and Statement Ending Balance.
                Repeat the ending balance on each row for that statement.
              </p>
              <p>
                Include earlier statements back to a zero opening balance.
                Cleared flags alone mark transactions for review. Only matching
                statement balances complete reconciliation.
              </p>
            </details>
          )}
          <details className="backup-summary">
            <summary>Supporting files and custom fields</summary>
            <p>
              Include PDFs, images and other originals. Only recognized reports
              can create accounting records.{" "}
              {!adding &&
                "For a backup without accounting checks, choose Save originals only on the next step."}
            </p>
            <p>
              Review unmatched rows and correct fields before creating the
              workspace. Imported fields stay off PDFs by default. Use “Custom
              Field: Project” to mark a field explicitly. Keep source IDs such
              as InvoiceID so related rows can link to existing documents.
              {xero &&
                " For tracking, pair TrackingName1 with TrackingOption1 on each line. Keep different options on separate lines."}
            </p>
          </details>
        </section>
      )}
    </>
  );
}
