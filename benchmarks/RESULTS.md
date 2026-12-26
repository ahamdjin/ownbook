# OwnBook engine benchmark

16 December 2026 · Apple M1 Pro · macOS 26.4 arm64 · Python 3.13.12

**Recommendation** — Trial Python Accounting behind a replaceable adapter for invoice allocation. Keep original records and source IDs in OwnBook. Beancount is a useful independent check for balanced journals. Django Ledger is the stronger alternative if a full invoice approval workflow becomes a priority.

## Five years of synthetic journals

| Engine | Write and post or parse | Journals per second | Peak process memory | Stored size | Postings matched |
|---|---:|---:|---:|---:|---:|
| [Python Accounting](results/full-python-accounting.json) | 218.754 s | 457 | 153.4 MiB | 70.7 MiB | 200,000 |
| [Django Ledger](results/full-django-ledger.json) | 355.921 s | 281 | 190.1 MiB | 152.2 MiB | 200,000 |
| [Beancount](results/full-beancount.json) | 6.800 s | 14,706 | 639.1 MiB | 29.6 MiB | 200,000 |

**Financial accuracy** — Every journal balanced. All 200,000 postings per engine matched the expected transaction ID, date, account mapping and signed amount. The five annual sets of account movements agreed. Ending receivables were $15,000.00 and the bank balance was $11,314,560.00 from zero opening balances.

**One source fidelity issue** — [Independent verification](results/verification.json) found different raw hashes. Python Accounting [title-cases account names](https://github.com/ekmungai/python-accounting/blob/501e9ac19bfeeafb1c2a04956b86feb73eb24c1c/python_accounting/models/account.py#L472), so `Liabilities:SalesTax` became `Liabilities:Salestax` on 20,000 postings. Mapping only that spelling in the verifier made all three hashes match, including the transaction labels. The stored books were left untouched. Preserve the original account names and source IDs separately.

Each engine received the same 100,000 two-sided journals across January 2022 through December 2026. The six accounts represent cash, receivables, revenue, supplies, payables and sales tax. The 10,000 cycles include invoice value, separate tax, two receipt entries, a supplier bill and payment, an expense, a cash sale, a refund and a tax remittance. Tax is precomputed. Customer codes are labels. No real accounts, native tax calculation or 100,000-invoice workflow were involved.

**Timing interpretation** — Python Accounting and Django Ledger posted through their journal APIs to file-backed SQLite within one outer transaction per book. Beancount wrote plain text and loaded it with its parser. The Beancount file was 9.32 MiB plus a 20.24 MiB cache. Its initial read measurement iterates loaded objects. The other two reopen database connections. Peak memory includes the Python process and the checker's lookup table. The three large runs overlapped and some tests ran alongside them. These are local measurements from one large run per engine.

[Three additional runs per engine](results/repeats.json) rotated the order with 2,000 journals per fresh book. Median posting times were 4.075 seconds for Python Accounting, 6.915 for Django Ledger and 0.066 for Beancount. These smaller runs were serial relative to each other while other work continued.

## Where the differences matter

| Test | Python Accounting | Django Ledger | Beancount |
|---|---|---|---|
| Partial payment of $3,000 against $4,500 | $1,500 outstanding | $1,500 outstanding | $1,500 receivable verified by a balance assertion |
| Payment controls | Rejected reuse of a spent cent. A second receipt of $2,000.01 split across two invoices left $0 and $1,849.99 outstanding. | Rejected a one-cent overpayment. Full payment reached zero. Explicit finalization changed status to paid with no extra postings. | Rejected a one-cent imbalance. Accepted a balanced overpayment and a wrong invoice link without additional rules. |
| Repeat one of ten journals | Unique transaction number rejected the batch. Zero rows persisted. | Both copies posted using the description as source reference. | Both copies loaded using narration as source reference. |
| Abrupt exit halfway through 2,000 entries | SQLite reopened cleanly with zero postings. | SQLite reopened cleanly with zero postings. | The first 1,000 complete entries parsed with zero errors. The file did not carry an expected count. |

The duplicate test depends on how identifiers are mapped. Only the Python Accounting mapping used a unique database field. Use a durable importer key for company, source system, record type and original ID, and handle revisions explicitly. Compare expected counts and payment links before accepting an import. Publish a text export only after validating a staged copy.

**Transaction boundary** — A normal Python Accounting session rollback after posting left ten ledger rows where there had been eight. A separate connection-level transaction rolled all eight test postings back to zero. This wrapper was used for the large run and the interruption test. The upstream [database support notes](https://github.com/ekmungai/python-accounting/blob/501e9ac19bfeeafb1c2a04956b86feb73eb24c1c/README.md#supported-databases) list SQLite for testing. Its production suitability for this desktop app remains open.

Django Ledger used the default compatibility mode, which emits a deprecation warning, and an explicitly selected service cost account. The crash test used new books and abrupt process exit. It does not establish power-loss durability or recovery of previously published books. Windows, concurrent writers, real QuickBooks exports, foreign currencies and source report reconciliation remain untested.

## Test record

| Python suite | Passed | Skipped | Expected failures |
|---|---:|---:|---:|
| Python Accounting | 211 | 3 | 0 |
| Django Ledger | 348 | 1 | 0 |
| Beancount | 1,110 | 21 | 2 |
| OwnBook | 10 | 0 | 0 |

All suites finished without unexpected failures after supplying Django's development dependencies and an isolated GnuPG executable for Beancount. Beancount also reported 34 passing subtests. The existing connector import checks passed. The Windows Desktop binary was outside this test.

[Run instructions](README.md) · [Git revisions](results/sources.txt) · [Test summaries](results/tests.txt) · [Interruption](results/interruption.json) · [Invoice and duplicate logs](results/)

---

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs) · [Report a problem](https://ownbook1.vercel.app/#report)
