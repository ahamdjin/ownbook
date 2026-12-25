import { canPay } from "../../../shared/transactions";
import { Checkbox, Action } from "../../../ui";
import { useState } from "react";
import { money } from "../../../format";

import {
  when,
  hourLabel,
  useDelivery,
  external,
} from "../../../settings/invoicing/delivery-tools";
import { Email } from "../../../settings/invoicing/email";
import { Payments } from "../../../settings/invoicing/payments";
import { Reminders } from "../../../settings/invoicing/reminders";
export function DeliverySettings(props: any) {
  const { cfg, busy, status, run } = useDelivery(props);
  const [sender, setSender] = useState(cfg.sender),
    [password, setPassword] = useState(""),
    [key, setKey] = useState("");
  const [days, setDays] = useState<number[]>(cfg.days),
    [hour, setHour] = useState(cfg.hour),
    [enabled, enable] = useState(cfg.enabled);
  const disconnect = async (provider: string) => {
    if (await run("disconnect", { provider }, "Disconnected from this book.")) {
      if (provider === "gmail") {
        setSender("");
        enable(false);
      }
    }
  };
  const section = props.section;
  return (
    <>
      <div className="inv-body">
        <div className="inv-fields delivery-settings">
          {(!section || section === "email") && (
            <Email
              {...{
                cfg,
                busy,
                disconnect,
                sender,
                setSender,
                password,
                setPassword,
                run,
              }}
            />
          )}
          {(!section || section === "payments") && (
            <Payments
              {...{ cfg, busy, disconnect, stripeKey: key, setKey, run }}
            />
          )}
          {(!section || section === "reminders") && (
            <Reminders
              {...{ cfg, busy, enabled, enable, days, setDays, hour, setHour }}
              standalone={!!section}
            />
          )}
        </div>
      </div>
      <div className="inv-bottom">
        {section !== "reminders" && (
          <span className="delivery-note">
            Credentials stay in macOS Keychain.
          </span>
        )}
        <div className="inv-actions">
          {status}
          {(!section || section === "reminders") && (
            <Action
              className="primary"
              disabled={
                busy ||
                !days.length ||
                (section === "reminders" &&
                  enabled === cfg.enabled &&
                  hour === cfg.hour &&
                  days.length === cfg.days.length &&
                  days.every((d) => cfg.days.includes(d)))
              }
              onClick={() =>
                run(
                  "schedule",
                  { hour, enabled, days },
                  "Reminder settings saved.",
                )
              }
            >
              Save reminders
            </Action>
          )}
        </div>
      </div>
    </>
  );
}

export function DeliveryPanel(props: any) {
  const { cfg, busy, status, run } = useDelivery(props);
  const { a } = props,
    rec = cfg.records[a.id] || {},
    link = rec.link;
  const [review, setReview] = useState<any>(null),
    [enroll, toggle] = useState(false),
    [copied, copy] = useState("");
  const open = canPay(a);
  const act = (op: string, extra: any = {}, notice = "") =>
    run(op, { id: a.id, ...extra }, notice);
  if (!open && !rec.sent && !link && !rec.pending) return null;
  return (
    <section className="delivery-panel">
      <div className="inv-between">
        <b>Invoice delivery</b>
        {open && !review && (
          <Action className="link" disabled={busy} onClick={props.settings}>
            Settings
          </Action>
        )}
      </div>
      {rec.last && (
        <p>
          Last sent {rec.last.replace("T", " ")} · {a.detail.invoice.email}
        </p>
      )}
      {rec.problem && <p>{rec.problem}</p>}
      {rec.pending ? (
        <>
          <p>Delivery unconfirmed. Check Gmail Sent before continuing.</p>
          <div className="inv-actions">
            <Action
              disabled={busy}
              onClick={() => {
                setReview(null);
                act("resolve", { accepted: true });
              }}
            >
              Found in Sent
            </Action>
            <Action
              disabled={busy}
              onClick={() => {
                setReview(null);
                act("resolve", { accepted: false });
              }}
            >
              Confirm unsent
            </Action>
          </div>
        </>
      ) : review ? (
        <>
          <p>
            From {review.sender} · To {review.to}
          </p>
          <b>{review.subject}</b>
          <div className="mail-body">{review.body}</div>
          <p>
            Includes the invoice PDF. Internal notes and uploaded files stay
            private.
          </p>
          {!rec.sent && cfg.enabled && (
            <label className="inv-checkbox">
              <Checkbox
                checked={enroll}
                onCheckedChange={(checked) => toggle(checked)}
              />
              Send reminders · {cfg.days.map(when).join(", ")} at{" "}
              {hourLabel(cfg.hour)}
            </label>
          )}
          <div className="inv-actions">
            <Action disabled={busy} onClick={() => setReview(null)}>
              Cancel
            </Action>
            <Action
              className="primary"
              disabled={busy}
              onClick={async () => {
                if (
                  await act(
                    "send",
                    { confirmed: review, enroll },
                    "Accepted by Gmail.",
                  )
                )
                  setReview(null);
              }}
            >
              Send email
            </Action>
          </div>
        </>
      ) : (
        <>
          {link && (
            <>
              <p>
                {cfg.stripeMode === "test" ? "Test link · " : ""}
                {external(link.url, "Stripe payment link")} ·{" "}
                {money(link.amount, "USD")}
              </p>
              <p>
                Check Stripe and deactivate before recording a payment.
                Deactivating also stops reminders.
              </p>
              <div className="inv-actions">
                <Action
                  disabled={busy}
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(link.url);
                      copy("Copied");
                    } catch {
                      copy("Copy the link above");
                    }
                  }}
                >
                  {copied || "Copy link"}
                </Action>
                <Action
                  className="outline"
                  disabled={busy}
                  onClick={() =>
                    act("deactivate", {}, "Payment link deactivated.")
                  }
                >
                  Deactivate link
                </Action>
              </div>
            </>
          )}
          {open && (
            <>
              {!cfg.sender ? (
                <p>Connect Gmail in Settings to send this invoice.</p>
              ) : !a.detail.invoice.email ? (
                <p>
                  Add a customer email by editing the invoice before sending.
                </p>
              ) : link && cfg.stripeMode === "test" ? (
                <p>Deactivate the test link before emailing a customer.</p>
              ) : null}
              {rec.enrolled && (
                <div className="inv-between">
                  <p>
                    {cfg.enabled ? "Reminders on" : "Paused in Settings"} ·{" "}
                    {cfg.days.map(when).join(", ")}
                  </p>
                  <Action disabled={busy} onClick={() => act("pause")}>
                    Stop reminders
                  </Action>
                </div>
              )}
              {rec.sent &&
                cfg.enabled &&
                !rec.enrolled &&
                !rec.creating &&
                !(link && cfg.stripeMode === "test") && (
                  <div className="inv-between">
                    <p>
                      {cfg.days.map(when).join(", ")} at {hourLabel(cfg.hour)}
                    </p>
                    <Action disabled={busy} onClick={() => act("enroll")}>
                      Start reminders
                    </Action>
                  </div>
                )}
              {rec.creating && (
                <div>
                  Creation unconfirmed. Check Stripe before retrying. If a
                  matching link exists, deactivate it in Stripe first.
                  <Action
                    className="link"
                    disabled={busy}
                    onClick={() => act("clearLink", { checked: true })}
                  >
                    I verified there is no active link
                  </Action>
                </div>
              )}
              <div className="inv-actions">
                {cfg.stripeMode && !link && !a.detail.foreignTotal && (
                  <Action
                    disabled={busy}
                    className="outline"
                    onClick={() => {
                      copy("");
                      act("createLink");
                    }}
                  >
                    {rec.creating
                      ? "Retry link"
                      : cfg.stripeMode === "test"
                        ? "Create test link"
                        : "Create payment link"}{" "}
                    · {money(a.balance, "USD")}
                  </Action>
                )}
                {cfg.sender &&
                  a.detail.invoice.email &&
                  !(link && cfg.stripeMode === "test") && (
                    <Action
                      className="primary"
                      disabled={
                        busy ||
                        !!rec.creating ||
                        rec.last?.slice(0, 10) === props.b.today
                      }
                      onClick={async () => setReview(await act("preview"))}
                    >
                      {rec.last?.slice(0, 10) === props.b.today
                        ? "Sent today"
                        : rec.sent
                          ? "Review reminder"
                          : "Review & send"}
                    </Action>
                  )}
              </div>
            </>
          )}
        </>
      )}
      {status}
    </section>
  );
}
