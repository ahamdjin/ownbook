import { Section, Checkbox, Action, Picker } from "../../ui";
import { useState, useEffect } from "react";
import { IconArrowUp, IconArrowDown, IconX } from "twenty-ui/icon";
import { params, sendHost } from "../../host";

const defaults = {
  metrics: [
    "Bank accounts",
    "Unpaid invoices",
    "Unpaid bills",
    "Net income · YTD",
  ],
  months: 6,
  chart: "Bars",
  palette: "Green and coral",
  recent: "All",
  count: 6,
  due: "All",
  dueCount: 4,
};
const choices = [
  ...defaults.metrics,
  "Income · YTD",
  "Expenses · YTD",
  "Overdue invoices",
  "Overdue bills",
];
const keyFor = (id: string) => "ledger.overview.v1." + id;
function read(id: string) {
  try {
    const value = JSON.parse(localStorage.getItem(keyFor(id)) || "null");
    if (
      !value ||
      !Array.isArray(value.metrics) ||
      !value.metrics.length ||
      value.metrics.length > 4 ||
      !value.metrics.every((m: string) => choices.includes(m))
    )
      return defaults;
    return { ...defaults, ...value } as typeof defaults;
  } catch {
    return defaults;
  }
}
export function useOverview(id: string) {
  const [, refresh] = useState(0);
  useEffect(() => {
    const sync = (e: StorageEvent) => {
      if (e.key === keyFor(id)) refresh((v) => v + 1);
    };
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, [id]);
  return read(id);
}
const groups = {
  summary: ["metrics"],
  cash: ["months", "chart", "palette"],
  due: ["due", "dueCount"],
  recent: ["recent", "count"],
};
const titles = {
  summary: "Business summary",
  cash: "Cash flow",
  due: "Upcoming payments",
  recent: "Recent transactions",
};
const focus = params.get(
  "focus",
) as keyof typeof groups;
const focused = Object.hasOwn(groups, focus);
const show = (group: string) => !focused || focus === group;
function merge(id: string, patch: typeof defaults) {
  if (!focused) return patch;
  const current = read(id);
  return {
    ...current,
    ...Object.fromEntries(
      groups[focus].map((k) => [k, patch[k as keyof typeof defaults]]),
    ),
  };
}
export const customize = () =>
  sendHost("ledger:customize");
const closePanel = () => sendHost("ledger:close");
export function OverviewSettings({
  id,
  name,
  onClose,
  onSaved,
}: {
  id: string;
  name: string;
  onClose?: () => void;
  onSaved?: () => void;
}) {
  const close = onSaved ? () => set(read(id)) : (onClose ?? closePanel);
  const [draft, set] = useState(() => read(id));
  const [error, fail] = useState(false);
  const change = (patch: Partial<typeof defaults>) =>
    set({ ...draft, ...patch });
  const move = (i: number, delta: number) => {
    const metrics = draft.metrics.slice();
    metrics.splice(i + delta, 0, metrics.splice(i, 1)[0]);
    change({ metrics });
  };
  const select = (
    label: string,
    field: Exclude<keyof typeof defaults, "metrics">,
    items: (string | number)[],
    suffix = "",
  ) => (
    <label>
      {(
        { months: "Period", due: "Show", recent: "Show" } as Record<
          string,
          string
        >
      )[field] || label}
      <Picker
        aria-label={label}
        value={draft[field]}
        onChange={(e) =>
          change({
            [field]:
              typeof defaults[field] === "number"
                ? Number(e.target.value)
                : e.target.value,
          })
        }
      >
        {items.map((x) => (
          <option value={x} key={x}>
            {String(x) + suffix}
          </option>
        ))}
      </Picker>
    </label>
  );
  return (
    <section
      className="custom-overview"
      onKeyDown={(e) => {
        if (e.key === "Escape" && !e.defaultPrevented) close();
      }}
    >
      {!onSaved && (
        <div className="between">
          <h2>{focused ? titles[focus] : "Customize overview"}</h2>
          <Action aria-label="Close" onClick={close}>
            <IconX />
          </Action>
        </div>
      )}
      <p>
        {onSaved
          ? "Use Edit on the dashboard to move or resize widgets."
          : "Saved for " + name + " in this browser."}
      </p>
      {show("summary") && (
        <div className="metric-settings">
          <Section.Header
            title={focused ? "Figures" : "Business summary"}
            description={
              draft.metrics.length === 4
                ? "4 of 4 selected. Clear one to choose another."
                : draft.metrics.length +
                  " of 4 selected. Use the arrows to reorder."
            }
          />
          {[
            ...draft.metrics,
            ...choices.filter((x) => !draft.metrics.includes(x)),
          ].map((key, i) => {
            const selected = draft.metrics.includes(key);
            return (
              <div className="metric-choice" key={key}>
                <label>
                  <Checkbox
                    checked={selected}
                    disabled={
                      selected
                        ? draft.metrics.length === 1
                        : draft.metrics.length === 4
                    }
                    onCheckedChange={() =>
                      change({
                        metrics: selected
                          ? draft.metrics.filter((x) => x !== key)
                          : [...draft.metrics, key],
                      })
                    }
                  />
                  {key}
                </label>
                {selected && (
                  <>
                    <Action
                      aria-label={"Move " + key + " up"}
                      disabled={!i}
                      onClick={() => move(i, -1)}
                    >
                      <IconArrowUp />
                    </Action>
                    <Action
                      aria-label={"Move " + key + " down"}
                      disabled={i === draft.metrics.length - 1}
                      onClick={() => move(i, 1)}
                    >
                      <IconArrowDown />
                    </Action>
                  </>
                )}
              </div>
            );
          })}
        </div>
      )}
      <div className="widget-settings">
        {show("cash") && (
          <div className="widget-section">
            {!focused && <Section.Header title={titles.cash} />}
            <div className="overview-filters">
              {select("Cash flow", "months", [3, 6, 12], " months")}
              {select("Chart style", "chart", ["Bars", "Lines"])}
              {select("Colors", "palette", [
                "Green and coral",
                "Green and blue",
                "Blue and orange",
                "Teal and purple",
              ])}
            </div>
          </div>
        )}
        {show("due") && (
          <div className="widget-section">
            {!focused && <Section.Header title={titles.due} />}
            <div className="overview-filters">
              {select("Upcoming payments", "due", [
                "All",
                "Invoices",
                "Bills",
                "Overdue",
              ])}
              {select("Payments shown", "dueCount", [3, 4, 6, 10])}
            </div>
          </div>
        )}
        {show("recent") && (
          <div className="widget-section">
            {!focused && <Section.Header title={titles.recent} />}
            <div className="overview-filters">
              {select("Recent transactions", "recent", [
                "All",
                "Sales",
                "Expenses",
                "Money in",
                "Money out",
              ])}
              {select("Transactions shown", "count", [3, 6, 10, 20])}
            </div>
          </div>
        )}
      </div>
      {error && (
        <div role="alert">Couldn’t save settings. Check browser storage.</div>
      )}
      <div className="overview-actions">
        <Action onClick={() => set(merge(id, defaults))}>
          Reset to defaults
        </Action>
        <Action onClick={close}>Cancel</Action>
        <Action
          className="primary"
          onClick={() => {
            try {
              fail(false);
              localStorage.setItem(
                keyFor(id),
                JSON.stringify(merge(id, draft)),
              );
              onSaved ? onSaved() : close();
            } catch {
              fail(true);
            }
          }}
        >
          Save changes
        </Action>
      </div>
    </section>
  );
}
