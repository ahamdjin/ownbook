import { Action, TextField } from "../../../ui";
import { IconCreditCard } from "twenty-ui/icon";
import { external } from "../delivery-tools";
export function Payments({
  cfg,
  busy,
  disconnect,
  stripeKey,
  setKey,
  run,
}: any) {
  return (
    <section>
      <div className="inv-between">
        <h3>
          <IconCreditCard /> Stripe payment links
        </h3>
        {external("https://dashboard.stripe.com/apikeys", "Stripe API keys")}
      </div>
      {cfg.stripeMode ? (
        <div className="inv-between">
          <p>
            Connected ·{" "}
            <b>{cfg.stripeMode === "live" ? "Live payments" : "Test mode"}</b>
          </p>
          <Action disabled={busy} onClick={() => disconnect("stripe")}>
            Disconnect Stripe
          </Action>
        </div>
      ) : (
        <>
          <p>
            Create a restricted key with write access to Payment Links, Products
            and Prices. Start in test mode. Each link accepts one payment for
            the outstanding USD balance.
          </p>
          <form
            className="delivery-connect stripe-connect"
            autoComplete="off"
            onSubmit={async (e) => {
              e.preventDefault();
              setKey("");
              await run(
                "stripe",
                { key: stripeKey },
                "Stripe connected. Create links from a saved invoice.",
              );
            }}
          >
            <label>
              Restricted API key
              <TextField
                aria-label="Restricted API key"
                autoComplete="new-password"
                type="password"
                placeholder="rk_test_… or rk_live_…"
                required
                value={stripeKey}
                onChange={(e) => setKey(e.target.value)}
              />
            </label>
            <Action type="submit" className="outline" disabled={busy}>
              Connect Stripe
            </Action>
          </form>
        </>
      )}
      <p>
        Verify each payment in{" "}
        {external("https://dashboard.stripe.com/payment-links", "Stripe")},
        deactivate the link, then record it with Receive payment.
      </p>
    </section>
  );
}
