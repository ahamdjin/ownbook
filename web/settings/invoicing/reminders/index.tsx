import { Picker, Checkbox, Switch } from "../../../ui";
import { IconBell } from "twenty-ui/icon";
import { offsets, when, hourLabel } from "../delivery-tools";
import { host } from "../../../host";
export function Reminders({
  cfg,
  busy,
  enabled,
  enable,
  days,
  setDays,
  hour,
  setHour,
  standalone,
}: any) {
  return (
    <section>
      <div className="inv-between">
        <h3>
          <IconBell /> {standalone ? "Reminder schedule" : "Payment reminders"}
        </h3>
        <label className="inv-checkbox">
          <Switch
            disabled={!cfg.sender || busy}
            checked={enabled}
            onCheckedChange={enable}
          />
          Enable reminders
        </label>
      </div>
      <p>
        {!cfg.sender &&
          (standalone ? (
            <>
              <a target="_top" href={host + "/settings/invoicing/email"}>
                Connect Gmail
              </a>{" "}
              to enable sending.{" "}
            </>
          ) : (
            "Connect Gmail to enable sending. "
          ))}
        Choose up to five dates. Only sent invoices you enroll are included.
        Paid and voided invoices are skipped.
      </p>
      <div className="delivery-days">
        {offsets.map((d) => (
          <label className="inv-checkbox" key={d}>
            <Checkbox
              checked={days.includes(d)}
              disabled={busy || (!days.includes(d) && days.length >= 5)}
              onCheckedChange={(checked) =>
                setDays(checked ? [...days, d] : days.filter((x) => x !== d))
              }
            />
            {when(d)}
          </label>
        ))}
      </div>
      <div className="delivery-time">
        <label>
          Send from
          <Picker
            aria-label="Send from"
            value={hour}
            onChange={(e) => setHour(Number(e.target.value))}
          >
            {Array.from({ length: 24 }, (_, h) => (
              <option key={h} value={h}>
                {hourLabel(h)}
              </option>
            ))}
          </Picker>
        </label>
        <p>
          Mac local time · {Intl.DateTimeFormat().resolvedOptions().timeZone}
          <br />
          Keep the Mac awake and the local server running. Missed days are
          skipped.
        </p>
      </div>
    </section>
  );
}
