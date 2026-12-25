import { Action } from "../ui";
import { importFile } from "../shared/api";
import { uploadLimit, exceedsLimit } from "./limits";
import React, { useState } from "react";

type Row = Record<string, any>;
type Choice = { category: string; file: File };

const guide: Record<string, string> = {
  TaxPayment: "Save payment confirmations from your sales tax records.",
  TaxSummary: "Export the Sales Tax Liability report for the backup period. Keep filed returns separately.",
  ChangeOrder: "Save signed change orders from each job, if your business uses them.",
  Project: "Save the project list and profitability reports for active and closed projects.",
  LinkedRecords: "Check unresolved links below. Save any original timesheets or charge details you still have.",
  RecentChanges: "Save the audit log for the affected dates, if available.",
  ExchangeRate: "Save your currency and rate history for the affected dates.",
  InventoryAdjustment: "Save the inventory adjustment list and supporting counts.",
  Other: "Add any other reports or original documents you want to keep.",
};

const label = (row: Row) => row.name === "LinkedRecords" ? "Linked records" : row.label;
export function coverageReason(reason: string) {
  if (reason?.includes("reauthorize with the project-management.project scope"))
    return "Check your QuickBooks plan and reconnect with permission to read projects.";
  return reason;
}

const accept = ".pdf,.csv,.xlsx,.xls,.txt,.json,.jpg,.jpeg,.png";

export function encode(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("Could not read " + file.name));
    reader.onload = () => resolve(String(reader.result).split(",")[1]);
    reader.readAsDataURL(file);
  });
}

export function AdditionalExports({ receipt, token, busy, save }: {
  receipt: Row;
  token: string;
  busy: boolean;
  save: (files: Row[]) => Promise<void>;
}) {
  const [choices, setChoices] = useState<Choice[]>([]);
  const [error, fail] = useState("");
  const [reading, setReading] = useState(false);
  const disabled = busy || reading;
  const saved: Row[] = receipt.supplements?.files ?? [];
  const gaps = receipt.coverage.filter((row: Row) =>
    ["unavailable", "partial", "unverified", "missing"].includes(row.state));
  const rows = [...gaps, { name: "Other", label: "Other documents" }];
  const names = new Map(receipt.coverage.map((row: Row) => [row.name, label(row)] as const));
  names.set("Other", "Other documents");

  function choose(category: string, input: HTMLInputElement) {
    const added = Array.from(input.files ?? []).map(file => ({ category, file }));
    input.value = "";
    if (!added.length) return;
    const next = [...choices, ...added];
    if (exceedsLimit(next.map(item => item.file)))
      return fail(uploadLimit + ". Your earlier selections are still here.");
    if (added.some(({file}) => !file.size || !accept.split(",").some(ext => file.name.toLowerCase().endsWith(ext))))
      return fail("Choose a nonempty spreadsheet, PDF, CSV, text, JSON, JPEG or PNG file.");
    fail("");
    setChoices(next);
  }

  async function submit() {
    setReading(true);
    fail("");
    try {
      const files = await Promise.all(choices.map(async ({category, file}) => ({
        category, name: file.name, data: await encode(file),
      })));
      await save(files);
      setChoices([]);
    } catch (e: any) {
      fail(e.message);
    } finally {
      setReading(false);
    }
  }

  return <details className="backup-summary archive-fields export-files" open={saved.length > 0}>
    <summary>
      {gaps.length ? "Review missing data · " + gaps.length + (gaps.length === 1 ? " category" : " categories") : "Additional exports"}
      {saved.length ? " · " + saved.length + (saved.length === 1 ? " file saved" : " files saved") : " · Add files"}
    </summary>
    <p>
      Choose files for <strong>{receipt.company}</strong> · {receipt.period.join(" – ")}.
      In QuickBooks, open Reports, check the dates and export to Excel or PDF.{" "}
      <a target="_blank" rel="noreferrer" href="https://quickbooks.intuit.com/learn-support/en-us/help-article/list-management/export-reports-lists-data-quickbooks-online/L1xleDrLp_US_en_US">QuickBooks export guide</a>
    </p>
    <p>Each save creates a separate backup. Additional files are for reference only. Balances and API coverage stay unchanged.</p>
    {saved.length > 0 && <div className="coverage-table">
      <table aria-label="Additional files saved">
        <thead><tr><th>Category</th><th>Download original</th><th>Size</th></tr></thead>
        <tbody>{saved.map((item, i) => <tr key={i}>
          <td>{String(names.get(item.category) || item.category)}</td>
          <td><a download href={importFile("supplements", token, i + 1)}>{item.name}</a></td>
          <td>{item.bytes.toLocaleString()} bytes</td>
        </tr>)}</tbody>
      </table>
    </div>}
    <div className="coverage-table">
      <table aria-label="QuickBooks files to collect">
        <thead><tr><th>Category</th><th>What to save</th><th>Add files</th></tr></thead>
        <tbody>{rows.map(row => <tr key={row.name}>
          <td>{label(row)}</td>
          <td>{guide[row.name] || "Save a copy of this list or report directly from QuickBooks."}
            {row.errors?.[0]?.reason && <small>{coverageReason(row.errors[0].reason)}</small>}
            {row.name === "LinkedRecords" && !!receipt.relatedRecords?.LinkedRecords?.length &&
              <small>Invoices with missing time entries · {[...new Set(receipt.relatedRecords.LinkedRecords.map((r: Row) => r.number || r.id))].join(", ")}</small>}
          </td>
          <td><label className="export-picker">Choose files
            <input type="file" multiple accept={accept} aria-label={"Add files for " + label(row)}
            disabled={disabled} onChange={e => choose(row.name, e.target)} /></label>
            {choices.map(({category, file}, i) => category === row.name && <div key={i}>
              {file.name} <Action className="link" disabled={disabled} aria-label={"Remove " + file.name}
                onClick={() => { setChoices(choices.filter((_, pos) => pos !== i)); fail(""); }}>Remove</Action>
            </div>)}
          </td>
        </tr>)}</tbody>
      </table>
    </div>
    <div className="between">
      <small role="status">{choices.length} selected · {uploadLimit}</small>
      <Action className="outline" disabled={disabled || !choices.length} onClick={submit}>
        {reading ? "Saving files…" : "Save new backup"}
      </Action>
    </div>
    {error && <p role="alert">{error}</p>}
  </details>;
}
