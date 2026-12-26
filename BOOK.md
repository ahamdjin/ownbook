# Local accounting book

Python Accounting posts a verified journal snapshot into one derived SQLite book. OwnBook keeps the original archive, including the CSV, account spelling, source row numbers and controls. Beancount can independently recompute journal balances and account movements from the saved postings in memory. It creates no second ledger or parser cache. Its benchmark speed applies to parsing and checking. Posting still takes place in Python Accounting.

## Run the synthetic example

From the project root on macOS, with the pinned Git submodules initialized, uv and a C compiler available, run the following commands. Setup uses the project Python 3.13 environment. It loads Python Accounting from the clean checkout and builds Beancount from a temporary Git export.

```sh
python3 setup_book.py
.venv/bin/python -B archive.py examples/journal.csv examples/controls.json
.venv/bin/python -B book.py d049c16abc88bfd1db7223eac3eb5949d676b9973f196e65d5e24b45e07cc13c examples/accounts.json data/northline-linked.sqlite --audit
.venv/bin/python -B -m unittest tests.test_archive tests.test_book
.venv/bin/python -B benchmarks/integrated.py
```

The ID above identifies the supplied example. Use the ID printed by archive.py for other verified synthetic snapshots. Pass `--database PATH` to both commands for a different source archive. Running book.py against an existing file reopens it read-only and checks it against the selected snapshot and account mapping. A different snapshot needs a fresh output path.

The example has six transactions and eight accounts. Its 13 source lines become 14 postings because the engine splits the $950 payable into $900 and $50 to mirror the bill's two expense and asset lines. Total debits and credits are $24,200 each. The sample mapping treats equipment as a non-current asset and freight as an operating expense. These are explicit demo choices. The CSV itself supplies no account types.

## Checks and limits

- The [account map](examples/accounts.json) needs an exact name and supported type for each active account. The accepted types are listed in ROOTS in [book.py](book.py). Types come from the supplied map. The checks cannot decide whether a classification is appropriate.
- The archive must pass its original hash, row and financial checks. The importer uses the source transaction ID as the unique journal number. It posts under a connection-owned transaction in a private staging directory, reopens the result, checks the SQLite file, company, currency, chart, references and posted cents by transaction, day, account and side, and publishes via a non-overwriting hard link. The destination filesystem must support hard links. An abrupt exit may leave an unpublished staging folder.
- A transaction needs at least one account that occurs only once as the engine's main account. Unsupported entries fail the build. Amounts must be under one billion USD per source line. Other calendar years use adjusting periods in the derived book. Imported dates use noon so January 1 is distinct from the period opening instant.
- With `--audit`, the verifier sends only generated aliases, dates and amounts to Beancount. It checks transaction counts and uses zero-tolerance balance assertions on the next day against the supplied net movements from a zero starting point. Without the flag, the SQLite and source checks still run. The optional check needs additional memory and time. See the [integrated timing](benchmarks/results/integrated.json).
- This is read-only journal reconstruction for synthetic USD data. It does not create native invoices or infer payment links from memos. The updated CSV example includes independent payer names, document IDs, payment memos, balances and allocations. Missing payment evidence prevents book creation. The [dated QBO route](QBO.md) checks report and entity evidence and requires the Beancount pass. It cannot establish whether the source itself is complete. Python Accounting [lists SQLite for testing](https://github.com/ekmungai/python-accounting/blob/501e9ac19bfeeafb1c2a04956b86feb73eb24c1c/README.md#supported-databases). Keep all local plaintext files private.

---

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs) · [Report a problem](https://ownbook1.vercel.app/#report)
