# Online payments

Open `/settings/invoicing/payments` in Twenty.

Connect Stripe for payment links using the shared delivery handler. Keep restricted keys on the server. Creating a link leaves the invoice balance unchanged. Reconcile the payment separately and use simulated Stripe calls for tests.

[Source](index.tsx)
