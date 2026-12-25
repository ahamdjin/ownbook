import React from "react";

type Summary = {
  employees: number; entries: number; missingLinks: number;
  review: number; incomplete: string[]; seconds: number;
};

type Employee = {id:number; name?:string; sourceId:string; active?:boolean; reason?:string};
type Entry = Employee & {
  day?:string; workerKind?:string; workerId?:string; project?:string;
  customer?:string; billableStatus?:string; seconds?:number;
};

function duration(seconds: number) {
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map(n => String(n).padStart(2, "0")).join(":");
}

function Notes({data}: {data: Summary}) {
  return <>
    <p>{data.seconds ? "Time in the full backup · " + duration(data.seconds) + " (hours, minutes, seconds)." : "No verified hours in this backup."} Read-only. No payroll or invoices created.</p>
    {data.incomplete.length > 0 && <p>Incomplete QuickBooks lists · {data.incomplete.join(", ")}</p>}
    {data.missingLinks > 0 && <p>QuickBooks did not return {data.missingLinks} linked time {data.missingLinks === 1 ? "entry" : "entries"}. These hours are unknown.</p>}
    {data.review > 0 && <p>Review {data.review} unresolved records in the archive. Their hours are excluded.</p>}
  </>;
}

export function WorkforceReview({data}: {data: Summary}) {
  return <details className="backup-summary archive-fields">
    <summary>Employees and time · {data.employees} {data.employees === 1 ? "employee" : "employees"} · {data.entries} time {data.entries === 1 ? "entry" : "entries"}
      {data.review || data.incomplete.length || data.missingLinks ? " · Review required" : ""}</summary>
    <Notes data={data}/>
  </details>;
}

export function Workforce({data, employees, time, find}: {
  data: Summary; employees: Employee[]; time: Entry[]; find: (values:string[]) => boolean;
}) {
  const staff = employees.filter(r => find([r.name || "", r.sourceId]));
  const entries = time.filter(r => find([r.name, r.sourceId, r.day, r.project, r.customer, r.workerId].map(x => x || "")));
  return <>
    <Notes data={data}/>
    {!staff.length && !entries.length && <p>No matching records.</p>}
    {staff.length > 0 && <div className="coverage-table" role="region" aria-label="Imported employees" tabIndex={0}>
      <table><thead><tr><th scope="col">Employee</th><th scope="col">QuickBooks ID</th><th scope="col">Status at import</th></tr></thead>
        <tbody>{staff.map(r => <tr key={r.id}><td>{r.name || "—"}</td><td>{r.sourceId || "—"}</td>
          <td>{r.reason || (r.active ? "Active" : "Inactive")}</td></tr>)}</tbody>
      </table>
    </div>}
    {entries.length > 0 && <div className="coverage-table" role="region" aria-label="Imported time entries" tabIndex={0}>
      <table><thead><tr>{["Time ID","Date","Worker","Project / Customer","Billing status","Time"].map(t => <th key={t} scope="col">{t}</th>)}</tr></thead>
        <tbody>{entries.map(r => <tr key={r.id}><td>{r.sourceId || "—"}</td><td>{r.day || "—"}</td>
          <td>{r.name || r.workerId || "—"}{r.workerKind === "Vendor" ? " · Contractor" : ""}</td>
          <td>{r.project ? "Project " + r.project : r.customer ? "Customer " + r.customer : "—"}</td>
          <td>{r.billableStatus || "—"}</td><td>{r.reason || duration(r.seconds || 0)}</td></tr>)}</tbody>
      </table>
    </div>}
  </>;
}
