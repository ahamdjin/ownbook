export type Row = Record<string, any>;

export function validCompanyId(value: string, xero: boolean) {
  return (xero ? /^[\p{L}\p{N}_-]{1,100}$/u : /^[0-9]{1,32}$/).test(value);
}

const checks = new Map([
  ["GeneralLedger", { status: "Postings matched", summary: "Posting dates and amounts matched" }],
  ["Totals", { status: "Totals matched", summary: "Account totals matched" }],
]);

export const checkSummary = (review?: Row) =>
  checks.get(review?.dateChecks)?.summary ?? "Accounting checks passed";

export function importStatus(c: Row) {
  if (c.demo) return "Sample";
  if (c.workspaces?.some((w: Row) => w.exact)) return "In workspace";
  if (c.source) return checks.get(c.dateChecks)?.status ?? "Verified";
  if (c.verificationBlocker) return "Incomplete";
  if (c.canVerify) return "Ready to check";
  if (c.fileImport || c.xeroUpload) return "Needs input";
  return "Saved";
}

export const format = (v: number) => v?.toLocaleString("en-US");
