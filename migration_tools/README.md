# Workflows after import

These modules run inside the existing accounting service. Twenty owns the interface, Tryton owns ledger posting and the original archive stays read-only. The local checkouts under `data/erp-reference` are for comparison only. No second ERP server, runtime dependency or database is required.

## Modules and source references

- [Catalog](catalog.py) checks a proposed CSV mapping before the existing product writer inserts any rows. See the [Frappe importer](https://github.com/frappe/frappe/blob/64af30a1429ac6ab57dbb0f5f9f470ef9e79ad3f/frappe/core/doctype/data_import/importer.py). Unsupported columns are visible in preview. Keep the original CSV separately.
- [Connections](connections.py) derives both directions of explicit local links. Typed source references must resolve uniquely and match the party. Names and amounts never identify a record. Compare the [ERPNext invoice dashboard](https://github.com/frappe/erpnext/blob/d22758970c61af330a666f1e2720eb8ed78750c4/erpnext/accounts/doctype/sales_invoice/sales_invoice_dashboard.py).
- [Fulfillment](fulfillment.py) stores quantity selections separately from the imported form. A form can have only one draft. The original line order controls quantity selection. Posted portions count against the remainder until corrected. The existing full conversion path handles complex terms. See [sales orders](https://github.com/frappe/erpnext/blob/d22758970c61af330a666f1e2720eb8ed78750c4/erpnext/selling/doctype/sales_order/sales_order.py) and [purchase orders](https://github.com/frappe/erpnext/blob/d22758970c61af330a666f1e2720eb8ed78750c4/erpnext/buying/doctype/purchase_order/purchase_order.py).
- [Stock](stock.py) compares book-local counts by warehouse with verified opening quantities and eligible linked purchase bills. See [stock reconciliation](https://github.com/frappe/erpnext/blob/d22758970c61af330a666f1e2720eb8ed78750c4/erpnext/stock/doctype/stock_reconciliation/stock_reconciliation.py). The tracked cost excludes sales, unlinked purchases and other stock changes. Each warehouse appears once per count, ignoring case and extra whitespace. Later counts remain separate observations. Counts leave the financial ledger unchanged.
- [Allocation suggestions](../web/pages/sales-and-expenses/reconciliation/index.tsx) prefill the existing form. [Operations](../operations.py) validates and commits only the reviewed allocations. Compare [payment reconciliation](https://github.com/frappe/erpnext/blob/d22758970c61af330a666f1e2720eb8ed78750c4/erpnext/accounts/doctype/payment_reconciliation/payment_reconciliation.py).

## Verification

Run these checks in the project environment. The browser check posts to a temporary synthetic book. To exercise the Tryton path set OWNBOOK_ENGINE=tryton with the dedicated test database service available.

```sh
.venv/bin/python -B -m unittest tests.test_migration_tools tests.test_source_forms tests.test_accounting_api
.venv/bin/python -B benchmarks/check_migration_tools.py
```

---

[OwnBook](https://ownbook1.vercel.app/) · [Check import balances](https://ownbook1.vercel.app/docs/migration/verification) · [Report a problem](https://ownbook1.vercel.app/#report)
