import { LightButton, Chip, Dropdown, InlineAction, Action, TextField, Picker } from "../../../ui";
import { useState, useMemo, ReactNode } from "react";
import { SettingsUnsubscribersFilterOptionsContent as FilterOptions } from "@/settings/unsubscribers/components/filter-dropdown/SettingsUnsubscribersFilterOptionsContent";
import { filterBySearchQuery } from "../../../../upstream/twenty/packages/twenty-front/src/utils/filterBySearchQuery";
import {
  IconFileText,
  IconUser,
  IconBook,
  IconStatusChange,
  IconCalendar,
  IconCurrencyDollar,
  IconForms,
  IconTrash,
  IconX,
  IconFilter,
  IconColumns,
  IconChevronLeft,
  IconChevronRight,
} from "twenty-ui/icon";
import { R, displayType, status } from "../../../format";
import { View, summaryNames, sizes } from "./model";
import "./style.css";

type Option = { label: string; value: string };
function ChoicePage({
  options,
  ...props
}: {
  title: string;
  options: Option[];
  selectedValue: string;
  onSelect: (v: string) => void;
}) {
  const [query, search] = useState("");
  const [limit, more] = useState(100);
  const visible = filterBySearchQuery({
    items: options,
    searchQuery: query,
    getSearchableValues: (o) => [o.label],
  });
  return (
    <>
      {options.length > 8 && (
        <Dropdown.Search
          aria-label={"Search " + props.title}
          placeholder="Search"
          value={query}
          onValueChange={(v) => {
            search(v);
            more(100);
          }}
        />
      )}
      <FilterOptions {...props} options={visible.slice(0, limit)} />
      {visible.length > limit && (
        <Dropdown.ActionItem
          closeOnClick={false}
          onClick={() => more(limit + 100)}
        >
          Show more ({limit} of {visible.length})
        </Dropdown.ActionItem>
      )}
      {!visible.length && <Dropdown.Empty>No matches</Dropdown.Empty>}
    </>
  );
}
export function Controls({
  view,
  items,
  accounts,
  today,
  reset,
  filtered,
  dates,
  customDates,
}: {
  view: View;
  items: R[];
  accounts: R[];
  today: string;
  reset: () => void;
  filtered: boolean;
  dates: ReactNode;
  customDates: () => void;
}) {
  const { panel, show, filters: f, change } = view;
  const [search, setSearch] = useState("");
  const count = Object.entries(f).filter(
    ([key, v]) => !!v && key !== "value",
  ).length;
  const choices = useMemo(() => {
    if (panel !== "filters") return [];
    const values = (fn: (a: R) => string) =>
      Array.from(new Set(items.map(fn).filter(Boolean)))
        .sort()
        .map((value) => ({ label: value, value }));
    return [
      {
        id: "type",
        label: "Transaction type",
        Icon: IconFileText,
        options: values(displayType),
      },
      {
        id: "state",
        label: "Status",
        Icon: IconStatusChange,
        options: values((a) => status(a, today)),
      },
      {
        id: "party",
        label: "Name",
        Icon: IconUser,
        options: values((a) => a.party),
      },
      {
        id: "account",
        label: "Account",
        Icon: IconBook,
        options: accounts.map((a) => ({ label: a.name, value: String(a.id) })),
      },
      ...(view.fields.length
        ? [
            {
              id: "custom",
              label: "Custom field",
              Icon: IconForms,
              options: view.fields.map((a) => ({
                label: a.label,
                value: String(a.id),
              })),
            },
          ]
        : []),
    ];
  }, [panel, items, accounts, today, view.fields]);
  const fields = filterBySearchQuery({
    items: [
      ...choices,
      ...(f.custom
        ? [
            {
              id: "value",
              label: "Value contains",
              Icon: IconForms,
              options: [],
            },
          ]
        : []),
      { id: "dates", label: "Date range", Icon: IconCalendar, options: [] },
      { id: "amount", label: "Amount", Icon: IconCurrencyDollar, options: [] },
    ],
    searchQuery: search,
    getSearchableValues: (x) => [x.label],
  });
  function input(key: "min" | "max" | "from" | "to", label: string) {
    const date = key === "from" || key === "to";
    return (
      <label className="books-filter">
        {label}
        <TextField
          type={date ? "date" : "number"}
          aria-label={label}
          min={date ? undefined : 0}
          step={date ? undefined : "0.01"}
          placeholder={date ? undefined : "Any amount"}
          value={f[key]}
          onChange={(e) => {
            if (date) customDates();
            change({ [key]: e.target.value });
          }}
        />
      </label>
    );
  }
  const check = ({ key, label }: { key: string; label: string }) => (
    <Dropdown.OptionItem
      key={key}
      indicator="checkbox"
      selected={view.visible(key)}
      closeOnSelect={false}
      onSelect={() => view.toggle(key)}
    >
      {label}
    </Dropdown.OptionItem>
  );
  return (
    <>
      <div className="transaction-controls">
        {dates}
        <Dropdown.Root
          type="picker"
          open={panel === "filters"}
          onOpenChange={(open) => {
            setSearch("");
            show(open ? "filters" : "");
          }}
        >
          <Dropdown.Trigger
            render={
              <LightButton
                color={count ? "accent" : "neutral"}
                startIcon={<IconFilter />}
              >
                Filter{count ? " (" + count + ")" : ""}
              </LightButton>
            }
          />
          <Dropdown.Content
            align="end"
            width={270}
            aria-label="Transaction filters"
          >
            <Dropdown.Page id="root">
              <Dropdown.Search
                aria-label="Search fields"
                placeholder="Search fields"
                value={search}
                onValueChange={setSearch}
              />
              {!fields.length && (
                <Dropdown.Empty>No matching fields</Dropdown.Empty>
              )}
              <Dropdown.Section>
                {fields.map(({ id, Icon, label, options }) => (
                  <Dropdown.ActionItem
                    key={id}
                    page={id}
                    startIcon={<Icon />}
                    description={options.find((o) => o.value === f[id])?.label}
                    descriptionPlacement="end"
                  >
                    {label}
                  </Dropdown.ActionItem>
                ))}
              </Dropdown.Section>
              {(filtered || count > 0) && (
                <>
                  <Dropdown.Separator />
                  <Dropdown.ActionItem
                    startIcon={<IconTrash />}
                    color="danger"
                    onClick={reset}
                  >
                    Clear filters
                  </Dropdown.ActionItem>
                </>
              )}
            </Dropdown.Page>
            {choices.map(({ id, label, options }) => (
              <Dropdown.Page key={id} id={id}>
                <ChoicePage
                  title={label}
                  options={[{ value: "", label: "All" }, ...options]}
                  selectedValue={f[id]}
                  onSelect={(v) =>
                    change({
                      [id]: v,
                      ...(id === "custom" ? { value: "" } : {}),
                    })
                  }
                />
              </Dropdown.Page>
            ))}
            <Dropdown.Page id="dates" type="panel">
              <Dropdown.Back>Date range</Dropdown.Back>
              <div className="transaction-range">
                {input("from", "From")}
                {input("to", "Through")}
                {f.from && f.to && f.from > f.to && (
                  <p role="alert">End date precedes start date.</p>
                )}
              </div>
            </Dropdown.Page>
            <Dropdown.Page id="amount" type="panel">
              <Dropdown.Back>Amount</Dropdown.Back>
              <div className="transaction-range">
                {input("min", "Minimum amount")}
                {input("max", "Maximum amount")}
                {f.min && f.max && Number(f.min) > Number(f.max) && (
                  <p role="alert">Minimum amount exceeds maximum.</p>
                )}
              </div>
            </Dropdown.Page>
            <Dropdown.Page id="value" type="panel">
              <Dropdown.Back>Value contains</Dropdown.Back>
              <div className="transaction-range">
                <TextField
                  aria-label="Value contains"
                  placeholder="Any nonempty value"
                  value={f.value}
                  onChange={(e) => change({ value: e.target.value })}
                />
              </div>
            </Dropdown.Page>
          </Dropdown.Content>
        </Dropdown.Root>
        <Dropdown.Root type="picker" multiple>
          <Dropdown.Trigger
            render={
              <LightButton color="neutral" startIcon={<IconColumns />}>
                Display
              </LightButton>
            }
          />
          <Dropdown.Content
            align="end"
            width={232}
            aria-label="Display options"
          >
            <Dropdown.Section label="Summary">
              {summaryNames.map((label) => check({ key: label, label }))}
            </Dropdown.Section>
            <Dropdown.Separator />
            <Dropdown.Section label="Columns" scrollable>
              {view.options.map(check)}
            </Dropdown.Section>
            <Dropdown.Separator />
            <Dropdown.ActionItem onClick={view.defaults}>
              Restore defaults
            </Dropdown.ActionItem>
          </Dropdown.Content>
        </Dropdown.Root>
      </div>
      {view.error && (
        <p role="alert">Display changes could not be saved in this browser.</p>
      )}
      {(filtered || count > 0) && (
        <div className="transaction-reset">
          {Object.entries(f)
            .filter(([k, v]) => v && k !== "value")
            .map(([key, v]) => {
              const text =
                key === "account"
                  ? accounts.find((a) => String(a.id) === v)?.name
                  : key === "custom"
                    ? view.fields.find((x) => String(x.id) === v)?.label +
                      (f.value ? " contains " + f.value : " has a value")
                    : ({
                        min: "Minimum $",
                        max: "Maximum $",
                        from: "From ",
                        to: "Through ",
                      }[key] ?? "") + v;
              return (
                <Chip
                  render={<InlineAction type="button" />}
                  variant="soft"
                  shape="round"
                  clickable
                  endElement={<IconX size={12} />}
                  maxWidth={260}
                  key={key}
                  aria-label={"Remove " + text}
                  onClick={() =>
                    change({
                      [key]: "",
                      ...(key === "custom" ? { value: "" } : {}),
                    })
                  }
                >
                  {text}
                </Chip>
              );
            })}
          <Action className="link" onClick={reset}>
            Clear filters
          </Action>
        </div>
      )}
    </>
  );
}

export function PagedRows({
  rows,
  view,
  render,
}: {
  rows: R[];
  view: View;
  render: (rows: R[]) => ReactNode;
}) {
  const [index, move] = useState(0);
  const { size } = view;
  const page = Math.min(index, Math.max(0, Math.ceil(rows.length / size) - 1));
  const start = page * size;
  return (
    <>
      {rows.length ? (
        render(rows.slice(start, start + size))
      ) : (
        <p className="empty">No matching transactions.</p>
      )}
      <div className="transaction-pages">
        <span aria-live="polite">
          {rows.length ? start + 1 : 0}–{Math.min(start + size, rows.length)} of{" "}
          {rows.length}
        </span>
        <label>
          Rows per page
          <Picker
            aria-label="Rows per page"
            value={String(size)}
            onChange={(e) => {
              view.resize(Number(e.target.value));
              move(0);
            }}
          >
            {sizes.map((n) => (
              <option value={String(n)} key={n}>
                {n}
              </option>
            ))}
          </Picker>
        </label>
        <Action
          aria-label="Previous page"
          disabled={!page}
          onClick={() => move(page - 1)}
        >
          <IconChevronLeft />
        </Action>
        <Action
          aria-label="Next page"
          disabled={start + size >= rows.length}
          onClick={() => move(page + 1)}
        >
          <IconChevronRight />
        </Action>
      </div>
    </>
  );
}
