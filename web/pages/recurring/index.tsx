import { Section, Action } from "../../ui";
import { IconRefresh as RefreshCcw } from "twenty-ui/icon";
import { SignedMoney, dt } from "../../format";

export function Recurring({ schedules, open, action, today, busy }: any) {
  return (
    <section className="panel">
      {schedules.map((x) => (
        <div className="row" key={x.id}>
          <RefreshCcw />
          <span>
            {x.payload.description || x.payload.kind}
            <small>
              {x.payload.kind} · {x.frequency} ·{" "}
              {x.total != null && (
                <>
                  <SignedMoney value={x.total} kind={x.payload.kind} /> ·{" "}
                </>
              )}
              {x.active ? "Next " + dt(x.next_day) : "Paused"}
            </small>
          </span>
          <Action
            className="outline"
            onClick={() =>
              open("schedule", {
                id: x.id,
                day: x.next_day,
                kind: x.payload.kind,
                custom: x.payload.custom || {},
                frequency: x.frequency,
              })
            }
          >
            Reschedule
          </Action>
          <Action
            className="outline"
            onClick={() => action({ op: "toggle", id: x.id })}
          >
            {x.active ? "Pause" : "Resume"}
          </Action>
          <Action
            className="primary"
            disabled={!x.active || x.next_day > today || busy}
            onClick={() => action({ op: "run", id: x.id }, "Occurrence posted")}
          >
            Post due entry
          </Action>
        </div>
      ))}
      {!schedules.length && (
        <Section.Root>
          <Section.Header
            title="No recurring transactions"
            description="Choose Create, then select Repeat when posting a transaction to schedule future entries."
          />
        </Section.Root>
      )}
    </section>
  );
}
