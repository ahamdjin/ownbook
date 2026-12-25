import type { Metric } from "../../shared/Toolbar";
import { tones, dt, usd, gainTone, signedUsd, type R } from "../../format";
import { motion, partyFor } from "../../movement";

const { received: green, spent: red, collect: blue, pay: orange } = tones;
const total = (rows: R[], key: string) => rows.reduce((n, r) => n + r[key], 0);

export function activityMetrics(book: R, kind: string): Metric[] {
  if (
    kind === "Estimate" ||
    kind === "PurchaseOrder" ||
    kind === "Estimates & orders"
  ) {
    const rows = (book.sourceForms || []).filter(
      (r: R) => kind === "Estimates & orders" || r.kind === kind,
    );
    return [
      ["Imported", rows.length],
      [
        "With linked drafts",
        rows.filter((r: R) => r.draft || r.parts?.some((p: R) => p.draft))
          .length,
        blue,
      ],
      [
        "With available lines",
        rows.filter((r: R) =>
          r.availableLines?.some((l: R) => Number(l.remaining) > 0),
        ).length,
        green,
      ],
      [
        "With transactions",
        rows.filter((r: R) => r.activity || r.parts?.some((p: R) => p.activity))
          .length,
        orange,
      ],
    ];
  }
  const flow = motion(book.accounts, book.today);
  const amounts = book.acts
    .filter((r: R) => r.kind === kind)
    .map((r: R) => flow(r).delta)
    .filter(Boolean);
  const outgoing = partyFor(kind) === "Vendor";
  const values = amounts.map((d: number) => (outgoing ? -d : d));
  const net = values.reduce((a: number, b: number) => a + b, 0);
  const tone = outgoing ? red : green;
  return [
    [outgoing ? "Net money out" : "Net money in", usd(net), tone],
    ["Bank movements", values.length],
    [
      "Average movement",
      values.length ? usd(Math.round(net / values.length)) : "—",
      blue,
    ],
    [
      "Largest movement",
      values.length
        ? usd(
            values.reduce(
              (max: number, n: number) => Math.max(max, Math.abs(n)),
              0,
            ),
          )
        : "—",
      tone,
    ],
  ];
}

export function listMetrics(book: R, page: string): Metric[] {
  const { cash, bs, pl } = book.reports;
  const staff = book.workforceSummary;
  switch (page) {
    case "Employees & time":
      return [
        ["Employees", staff?.employees ?? "—"],
        ["Time entries", staff?.entries ?? "—", blue],
        [
          "Verified hours",
          staff
            ? (staff.seconds / 3600).toLocaleString("en-US", {
                maximumFractionDigits: 2,
              })
            : "—",
          green,
        ],
        ["Needs review", staff?.review ?? "—", orange],
      ];
    case "Opening inventory": {
      const rows = book.openingStock || [];
      return [
        ["Products", rows.length],
        ["With SKU", rows.filter((r: R) => r.sku).length, blue],
        [
          "In stock",
          rows.filter((r: R) => Number(r.quantity) > 0).length,
          green,
        ],
        ["Snapshot date", rows.length ? dt(rows[0].day) : "—"],
      ];
    }
    case "Estimates & orders":
      return activityMetrics(book, page);
    case "Chart of accounts":
      return [
        ["Assets", usd(bs.Assets), green],
        ["Liabilities", usd(bs.Liabilities), orange],
        ["Equity", usd(bs.Equity), blue],
        ["Earnings", usd(bs.Earnings)],
      ];
    case "Reports":
      if (book.filtered)
        return [
          ["Matching reports", book.reportRows.length],
          [
            "Financial statements",
            book.reportRows.filter((r: R) => r.group === "Financial statements")
              .length,
            green,
          ],
          [
            "Accounting",
            book.reportRows.filter((r: R) => r.group === "Accounting").length,
            blue,
          ],
          [
            "Date range",
            book.reportRows.filter((r: R) => r.basis === "Date range").length,
          ],
        ];
      return [
        ["Income", usd(pl.Income), green],
        ["Expenses", usd(pl.Expenses), red],
        ["Net income", usd((pl.Income || 0) - (pl.Expenses || 0)), blue],
        ["Closing balance", usd(cash.closing)],
      ];
    case "Account register":
    case "Reconciliation":
      if (book.filtered) {
        const incoming = book.movements.reduce(
          (n: number, v: number) => n + Math.max(0, v),
          0,
        );
        const outgoing = book.movements.reduce(
          (n: number, v: number) => n + Math.min(0, v),
          0,
        );
        return [
          ["Received", signedUsd(incoming), gainTone(incoming)],
          ["Spent", signedUsd(outgoing), gainTone(outgoing)],
          [
            "Net change",
            signedUsd(incoming + outgoing),
            gainTone(incoming + outgoing),
          ],
          ["Bank movements", book.movements.length],
        ];
      }
      return [
        ["Opening balance", usd(cash.opening)],
        ["Net change", usd(cash.closing - cash.opening), blue],
        ["Closing balance", usd(cash.closing), green],
        ["Statements", book.statements.length],
      ];
    case "Recurring": {
      const active = book.schedules.filter((r: R) => r.active);
      return [
        ["Schedules", book.schedules.length],
        ["Active", active.length, green],
        [
          "Due now",
          active.filter((r: R) => r.next_day && r.next_day <= book.today)
            .length,
          orange,
        ],
        ["Inactive", book.schedules.length - active.length],
      ];
    }
    case "Planning":
      return [
        ["Budgets", book.budgets.length],
        ["Jobs", book.jobs.length, blue],
        ["Loans", book.loans.length, orange],
        ["Payments made", total(book.loans, "paid"), green],
      ];
    case "Portfolio": {
      const cost = total(book.holdings, "cost"),
        value = total(book.holdings, "value"),
        gain = total(book.holdings, "gain");
      return [
        ["Cost basis", usd(cost)],
        ["Market value", usd(value), blue],
        ["Unrealized", signedUsd(value - cost), gainTone(value - cost)],
        ["Realized", signedUsd(gain), gainTone(gain)],
      ];
    }
    default:
      return [];
  }
}
