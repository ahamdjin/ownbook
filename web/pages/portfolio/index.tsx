import { InlineAction, Action, Tabs } from "../../ui";
import { gainTone, signedUsd } from "../../format";
import { useState } from "react";
import {
  IconPlus as Plus,
  IconChevronRight as ChevronRight,
} from "twenty-ui/icon";
import { R, usd, sum, date, banks, Empty } from "../../workflow-format";
export function Portfolio({ b, open }: any) {
  const [tab, set] = useState("Securities");
  const kind = tab === "Securities" ? "Security" : "Currency";
  const hs = b.holdings.filter((h) => h.kind === kind);
  const trade = (h?: R, side = "Buy") =>
    open("trade", {
      kind,
      side,
      day: b.today,
      bank: banks(b)[0].id,
      symbol: h?.symbol || "",
      price: h?.price || "",
    });
  return (
    <section className="panel work">
      <div className="tools between">
        <Tabs items={["Securities", "Currencies"]} tab={tab} set={set} />
        <Action className="outline" onClick={() => trade()}>
          <Plus />
          {kind === "Security" ? "Buy security" : "Buy currency"}
        </Action>
      </div>
      <div className="metrics">
        {[
          ["Cost basis", sum(hs, (h) => h.cost)],
          ["Market value", sum(hs, (h) => h.value)],
          ["Unrealized", sum(hs, (h) => h.value - h.cost)],
          ["Realized", sum(hs, (h) => h.gain)],
        ].map(([k, v]) => (
          <div key={k}>
            <small>{k}</small>
            {k === "Realized" || k === "Unrealized" ? (
              <b style={{ color: gainTone(+v) }}>{signedUsd(+v)}</b>
            ) : (
              <b>{usd(+v)}</b>
            )}
          </div>
        ))}
      </div>
      <p className="hint">
        Manual USD quotes · Weighted average cost ·{" "}
        {kind === "Security"
          ? "Stocks and funds"
          : "Foreign balances valued in USD"}
      </p>
      {hs.map((h) => (
        <div key={h.id} className="row">
          <span>
            <b>{h.symbol}</b>
            <small>
              {h.qty / 1e6} units · USD {h.price} per unit on {date(h.quoted)}
            </small>
          </span>
          <b>{usd(h.value)}</b>
          <Action
            className="link"
            onClick={() =>
              open("quote", {
                id: h.id,
                day: b.today,
                price: h.price,
                symbol: h.symbol,
              })
            }
          >
            Update price
          </Action>
          <Action className="outline" onClick={() => trade(h)}>
            Buy
          </Action>
          <Action
            className="outline"
            disabled={!h.qty}
            onClick={() => trade(h, "Sell")}
          >
            Sell
          </Action>
        </div>
      ))}
      {!hs.length && (
        <Empty>
          {kind === "Security"
            ? "Add a purchase to track holdings and realized gains."
            : "Buy foreign units from a USD bank account to track exchange gains and losses."}
        </Empty>
      )}
      {hs.length > 0 && (
        <>
          <h3 className="inset">Activity</h3>
          {b.trades
            .filter((t) => hs.some((h) => h.id === t.holding))
            .reverse()
            .map((t) => {
              const a = b.acts.find((a) => a.id === t.activity);
              return (
                <InlineAction
                  className="row"
                  key={t.id}
                  onClick={() => open("detail", { a })}
                >
                  <span>
                    {a.detail.description}
                    <small>
                      {date(t.day)} · Realized{" "}
                      <span style={{ color: gainTone(t.gain) }}>
                        {signedUsd(t.gain)}
                      </span>
                    </small>
                  </span>
                  {usd(a.total)}
                  <ChevronRight />
                </InlineAction>
              );
            })}
        </>
      )}
    </section>
  );
}
