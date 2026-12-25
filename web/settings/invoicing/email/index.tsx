import { Action, TextField } from "../../../ui";
import { IconMail } from "twenty-ui/icon";
import { external } from "../delivery-tools";
export function Email({
  cfg,
  busy,
  disconnect,
  sender,
  setSender,
  password,
  setPassword,
  run,
}: any) {
  return (
    <section>
      <div className="inv-between">
        <h3>
          <IconMail /> Gmail
        </h3>
        {cfg.sender ? (
          <Action disabled={busy} onClick={() => disconnect("gmail")}>
            Disconnect Gmail
          </Action>
        ) : (
          external(
            "https://myaccount.google.com/apppasswords",
            "Create app password",
          )
        )}
      </div>
      {cfg.sender ? (
        <p>
          Connected as <b>{cfg.sender}</b>. Disconnecting stops reminders.
        </p>
      ) : (
        <>
          <p>
            Turn on{" "}
            {external(
              "https://myaccount.google.com/signinoptions/two-step-verification",
              "2-Step Verification",
            )}{" "}
            and generate an app password. Never enter your regular Google
            password.
          </p>
          <form
            className="delivery-connect"
            autoComplete="off"
            onSubmit={async (e) => {
              e.preventDefault();
              setPassword("");
              await run(
                "gmail",
                { sender, password },
                "Gmail connected. No message was sent.",
              );
            }}
          >
            <label>
              Gmail address
              <TextField
                aria-label="Gmail address"
                type="email"
                placeholder="you@company.com"
                required
                value={sender}
                onChange={(e) => setSender(e.target.value)}
              />
            </label>
            <label>
              Google app password
              <TextField
                aria-label="Google app password"
                type="password"
                autoComplete="new-password"
                required
                placeholder="16 characters"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            <Action type="submit" className="outline" disabled={busy}>
              Connect Gmail
            </Action>
          </form>
        </>
      )}
    </section>
  );
}
