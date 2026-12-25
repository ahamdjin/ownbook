import { localService, sendHost } from "./host";
import { sum, dt, type R } from "./format";
export { usd, dec, sum, type R } from "./format";
export const total = (a: R, i: number) =>
  sum(a.lines, (l) => (l.account == i ? l.value : 0));
export const opts = (xs: R[]) =>
  xs.map((a) => (
    <option key={a.id} value={a.id}>
      {a.name}
    </option>
  ));
export const name = (xs: R[], i: number) => xs.find((a) => a.id == i)?.name;
export const date = (value: string) => dt(value);
export const banks = (b: R) => b.accounts.filter((a) => a.role === "BANK");
export const roles = (b: R, role: string) =>
  b.accounts.filter((a) => b.roles[a.role] === role);
export const numeric = (s: string) => Math.round(100 * Number(s || 0));
export const frequencies = [
  "Daily",
  "Weekly",
  "Biweekly",
  "Monthly",
  "Quarterly",
  "Semiannual",
  "Yearly",
];
export function csv(filename: string, rows: any[][]) {
  const quote = (v) => {
    const s = String(v ?? "");
    return (
      '"' +
      (typeof v === "string" && /^[\s]*[=@+\-]/.test(s) ? "'" : "") +
      s.replaceAll('"', '""') +
      '"'
    );
  };
  const text = rows.map((r) => r.map(quote).join(",")).join("\r\n");
  if (window.parent !== window && localService) {
    sendHost({ type: "ledger:csv", name: filename, csv: text });
    return;
  }
  const url = URL.createObjectURL(
    new Blob([text], {
      type: "text/csv;charset=utf-8",
    }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = filename + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export function Empty({ children }: any) {
  return <p className="empty">{children}</p>;
}
