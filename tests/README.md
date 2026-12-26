# OwnBook regression tests

Run `.venv/bin/python -B -m unittest discover` from the repository root. See the [contribution guide](../CONTRIBUTING.md) for setup and the [migration checks](../migration_quality/README.md) for the automated QuickBooks and Xero suite.

- [First launch](test_clean_start.py) checks empty books and reopening. [Workspace tests](test_business.py) cover identity, preflight checks and tab switching.
- [Sample books](sample_book.py), [generated exports](generated_companies.py), [report mutations](mutations.py) and [the Xero simulator](xero_transport.py) are only for disposable tests. The release builder excludes this folder.
- Run a module by its package name, for example `.venv/bin/python -B -m unittest tests.test_operations`. Tests specific to import readers, PostgreSQL, desktop packaging and preservation stay with their packages.

---

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs) · [Report a problem](https://ownbook1.vercel.app/#report)
