import { useEffect, useMemo, useState } from "react";
import { sendHost, listenHost } from "../../host";
import { historyStatus, type R } from "../../format";
import { total } from "../../workflow-format";

type Scope = { ids: Set<string> | null; state: "loading" | "error" | "ready" };

// The iframe never sees credentials or interprets Twenty's filter language.
export function useListScope(book: R, enabled: boolean, page: string) {
  const [scope, set] = useState<Scope>({ ids: null, state: "ready" });
  useEffect(() => {
    if (!enabled || !book) return;
    function receive(e: MessageEvent) {
      if (
        e.data?.type !== "ledger:scope"
      )
        return;
      const { ids, state } = e.data;
      set({ ids: Array.isArray(ids) ? new Set(ids) : null, state });
    }
    const unsubscribe = listenHost(receive);
    const currencies = [];
    const precisions = new Map<string, number>();
    for (const r of [
      ...(book.sourceForms || []),
      ...(book.openingStock || []),
    ]) {
      if (!/^[A-Z]{3}$/.test(r.currency)) continue;
      if (!precisions.has(r.currency))
        precisions.set(
          r.currency,
          new Intl.NumberFormat("en", {
            style: "currency",
            currency: r.currency,
          }).resolvedOptions().minimumFractionDigits,
        );
      currencies.push([r.recordId, precisions.get(r.currency)]);
    }
    const history = [];
    for (const row of book.acts || []) {
      const state = historyStatus(row, book.today);
      if (state && row.recordId) history.push([row.recordId, state]);
    }
    sendHost({ type: "ledger:scope-ready", currencies, history });
    return unsubscribe;
  }, [book, enabled, page]);
  return useMemo(() => {
    if (!enabled || !book) return book;
    if (scope.state !== "ready") return { ...book, scopeState: scope.state };
    return scope.ids ? filteredBook(book, page, scope.ids) : book;
  }, [scope, book, enabled, page]);
}

// Only the KPI strip uses this projection. Forms, exports and statements
// still use the complete book and explicit row selection.
export function filteredBook(book: R, page: string, ids: Set<string>): R {
  const pick = (rows: R[] = []) => rows.filter((r) => ids.has(r.recordId));
  const result: R = { ...book, filtered: true };
  switch (page) {
    case "Account register":
    case "Reconciliation": {
      const key =
        page === "Account register" ? "bankRows" : "reconciliationRows";
      const movements: number[] = [];
      for (const row of book.acts) {
        if (row.voided || row.day > book.today) continue;
        for (const [id, account] of Object.entries(row[key] || {}))
          if (ids.has(id)) movements.push(total(row, Number(account)));
      }
      result.movements = movements.filter(Boolean);
      break;
    }
    case "Chart of accounts": {
      const trial = pick(book.reports.trial);
      const bs = { Assets: 0, Liabilities: 0, Equity: 0, Earnings: 0 };
      for (const { group, net } of trial) {
        const key =
          group === "Income" || group === "Expenses" ? "Earnings" : group;
        bs[key] += group === "Assets" ? net : -net;
      }
      result.reports = { ...book.reports, trial, bs };
      break;
    }
    case "Employees & time": {
      const employees = pick(book.sourceEmployees),
        time = pick(book.sourceTime);
      result.workforceSummary = {
        employees: employees.length,
        entries: time.length,
        seconds: time.reduce((sum, r) => sum + (r.seconds || 0), 0),
        review: [...employees, ...time].filter((r) => r.reason).length,
      };
      break;
    }
    case "Reports":
      result.reportRows = pick(book.reportRows);
      break;
    case "Recurring":
      result.schedules = pick(book.schedules);
      break;
    case "Portfolio":
      result.holdings = pick(book.holdings);
      break;
    case "Opening inventory":
      result.openingStock = pick(book.openingStock);
      break;
    case "Planning":
      for (const key of ["budgets", "jobs", "loans"])
        result[key] = pick(book[key]);
      break;
    default:
      result.acts = pick(book.acts);
      result.sourceForms = pick(book.sourceForms);
  }
  return result;
}
