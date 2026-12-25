import { ListItem, InlineAction, Action } from "../../ui";
import "./style.css";
import React from "react";
import {
  IconChevronRight as ChevronRight,
  IconCalendar as CalendarDays,
  IconFileText,
  IconFileCheck,
  IconCoins,
  IconChartLine,
  IconArrowDown,
  IconArrowUpRight,
} from "twenty-ui/icon";
import { matchesFlow } from "../../movement";
import { usd, status, dt, sum } from "../../format";

function Trend({ months, today, period, chart, palette }: any) {
  const m = Array.from({ length: period }, (_, i) => {
    const d = new Date(today + "T12:00:00");
    d.setDate(1);
    d.setMonth(d.getMonth() - period + 1 + i);
    const key =
      d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0");
    return {
      label: d.toLocaleString("en-US", { month: "short" }),
      ...months[key],
    };
  });
  const incoming = usd(sum(m, (month) => month.inflow));
  const outgoing = usd(sum(m, (month) => month.outflow));
  const max = Math.max(
    100,
    ...m.flatMap((a) => [a.inflow || 0, a.outflow || 0]),
  );
  const step = 10 ** Math.floor(Math.log10(max / 4)),
    ceiling = Math.ceil(max / 4 / step) * step * 4;
  return (
    <section
      className="panel graph"
      style={
        (palette === "Green and coral"
          ? {
              "--money-in": "var(--ownbook-primary)",
              "--money-out": "var(--ownbook-coral)",
            }
          : palette === "Blue and orange"
          ? {
              "--money-in": "var(--t-color-blue9)",
              "--money-out": "var(--t-color-orange9)",
            }
          : palette === "Teal and purple"
            ? {
                "--money-in": "var(--t-color-turquoise9)",
                "--money-out": "var(--t-color-purple9)",
              }
            : {}) as React.CSSProperties
      }
    >
      <div className="between">
        <h2>Cash flow</h2>
      </div>
      <div className="chart-key">
        <div className="legend">
          <span>
            Money in <b>{incoming}</b>
          </span>
          <span>
            Money out <b>{outgoing}</b>
          </span>
        </div>
        <small>Last {period} months</small>
      </div>
      <svg
        viewBox="0 0 570 197"
        role="img"
        aria-label={
          period + " months of cash flow. In " + incoming + ", out " + outgoing
        }
      >
        {[0, 1, 2, 3, 4].map((i) => (
          <g key={i}>
            <text x="0" y={14 + 38 * i}>
              {"$" +
                ((ceiling * (4 - i)) / 400).toLocaleString("en-US", {
                  notation: "compact",
                })}
            </text>
            <path
              d={"M54 " + (10 + 38 * i) + "h510"}
              stroke="var(--grid-color)"
              strokeDasharray={i === 4 ? "0" : "3,4"}
            />
          </g>
        ))}
        {chart === "Lines" &&
          ["inflow", "outflow"].map((k, j) => (
            <polyline
              key={k}
              points={m
                .map((a, i) =>
                  [
                    54 + ((i + 0.5) * 510) / period,
                    162 - ((a[k] || 0) * 152) / ceiling,
                  ].join(","),
                )
                .join(" ")}
              stroke={j ? "var(--money-out)" : "var(--money-in)"}
              strokeWidth={3}
              fill="none"
            />
          ))}
        {m.map((a, i) => (
          <g
            key={i}
            transform={"translate(" + (54 + (i + 0.5) * (510 / period)) + " 0)"}
          >
            <title>
              {a.label} · In {usd(a.inflow)} · Out {usd(a.outflow)}
            </title>
            {["inflow", "outflow"].map((k, j) => {
              const h = ((a[k] || 0) * 152) / ceiling;
              if (chart === "Lines")
                return (
                  <circle
                    key={k}
                    cx={0}
                    cy={162 - h}
                    r={4}
                    fill={j ? "var(--money-out)" : "var(--money-in)"}
                  />
                );
              return (
                <rect
                  key={k}
                  x={period === 12 ? j * 17 - 16 : j * 24 - 22}
                  y={162 - h}
                  width={period === 12 ? 15 : 20}
                  height={h}
                  rx="3"
                  fill={
                    j ? "var(--money-out)" : "var(--money-in)"
                  }
                />
              );
            })}
            <text x="0" y="188" textAnchor="middle">
              {a.label}
            </text>
          </g>
        ))}
      </svg>
    </section>
  );
}

const metricIcons = {
  "Bank accounts": IconCoins,
  "Unpaid invoices": IconFileText,
  "Overdue invoices": IconFileText,
  "Unpaid bills": IconFileCheck,
  "Overdue bills": IconFileCheck,
  "Income · YTD": IconArrowDown,
  "Expenses · YTD": IconArrowUpRight,
  "Net income · YTD": IconChartLine,
};

export function Overview({
  widget,
  prefs,
  metrics,
  route,
  b,
  reports,
  today,
  upcoming,
  open,
  table,
  acts,
  flow,
}: any) {
  return (
    <>
      {(!widget || widget === "summary") && (
        <div
          className="metrics summary-metrics"
          style={
            { "--metric-count": prefs.metrics.length } as React.CSSProperties
          }
        >
          {prefs.metrics.map((label: keyof typeof metricIcons) => {
            const Icon = metricIcons[label];
            const [amount, destination] = metrics[label];
            return (
              <Action
                key={label}
                className={label === "Unpaid bills" ? "overview-metric unpaid-bills" : "overview-metric"}
                title={label + " · " + usd(amount) + " — Open " + destination}
                onClick={() => route(destination)}
              >
                <span className="metric-stack">
                  <span className="metric-name">
                    <Icon aria-hidden="true" />
                    {label}
                    <ChevronRight aria-hidden="true" />
                  </span>
                  <strong>{usd(amount)}</strong>
                </span>
              </Action>
            );
          })}
        </div>
      )}
      {(!widget || ["cash", "due"].includes(widget)) && (
        <div className="split">
          {(!widget || widget === "cash") && (
            <Trend
              months={b.trend || reports.months}
              today={today}
              period={prefs.months}
              chart={prefs.chart}
              palette={prefs.palette}
            />
          )}
          {(!widget || widget === "due") && (
            <section className="panel deadlines">
              <div className="between">
                <h2>Upcoming payments</h2>
                <CalendarDays />
              </div>
              {upcoming.slice(0, prefs.dueCount).map((a) => (
                <ListItem
                  key={a.id}
                  className="due-item"
                  render={<InlineAction type="button" />}
                  startIcon={
                    a.kind === "Invoice" ? (
                      <IconFileText className="collect" size={16} />
                    ) : (
                      <IconFileCheck className="pay" size={16} />
                    )
                  }
                  actions={<b>{usd(a.balance)}</b>}
                  actionsVisibility="always"
                  actionsPlacement="end"
                  onClick={() => open("detail", { a })}
                >
                  <span className="due-copy">
                    <span title={a.party}>{a.party || a.kind}</span>
                    <small className={status(a, today)}>
                      {a.kind} ·{" "}
                      {a.due
                        ? (a.due < today ? "Overdue since " : "Due ") +
                          dt(a.due)
                        : "Due date unavailable"}
                    </small>
                  </span>
                </ListItem>
              ))}
              {!upcoming.length && (
                <p className="empty">No matching payments due.</p>
              )}
            </section>
          )}
        </div>
      )}
      {(!widget || widget === "recent") && (
        <section className="panel">
          <div className="between">
            <h2>Recent transactions</h2>
            <Action className="link" onClick={() => route("Transactions")}>
              View all <ChevronRight />
            </Action>
          </div>
          {table(
            acts.filter((a) => matchesFlow(a, prefs.recent, flow)),
            true,
          )}
        </section>
      )}
    </>
  );
}
