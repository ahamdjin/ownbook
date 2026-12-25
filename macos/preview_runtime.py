"""Package-only launch settings. Do not change development ports or the upstream repositories."""


def configure(tree):
    def replace(name, before, after):
        file = tree / name
        text = file.read_text()
        if text.count(before) != 1:
            raise RuntimeError(f"Review {name} before changing the Mac runtime")
        file.write_text(text.replace(before, after))

    replace(
        "app.py",
        'initialize(folder, "Northstar Studio", True)',
        'initialize(folder, "My business", False)',
    )
    # setup_capacity uses Compose's default project to pause the primary
    # worker. Match the launcher, including clean and legacy installations.
    replace(
        "twenty/compose.yaml",
        "name: ledgerarchive-preview-twenty",
        "name: ${LA_PREFIX:?}-twenty",
    )
    replace(
        "twenty/compose.yaml",
        "      BOOK_PAGES:",
        '      DISABLE_DB_MIGRATIONS: "${LA_DB_CURRENT:-false}"\n      DISABLE_CRON_JOBS_REGISTRATION: "${LA_DB_CURRENT:-false}"\n      BOOK_PAGES:',
    )
    # Saved workspaces register schedules through the worker's existing
    # entrypoint. Fresh installations still register after schema setup.
    replace(
        "twenty/compose.yaml",
        '      DISABLE_CRON_JOBS_REGISTRATION: "true"',
        '      DISABLE_CRON_JOBS_REGISTRATION: "${LA_WORKER_SKIP_CRON:-true}"',
    )
    # Probe frequently only during startup. Keep steady-state polling at 5s.
    for probe in (
        "curl --fail http://localhost:3000/healthz",
        "pg_isready -U postgres -h localhost -d default",
        '["CMD","redis-cli","ping"]',
    ):
        replace(
            "twenty/compose.yaml",
            f"      test: {probe}",
            f"      test: {probe}\n      start_period: 30s\n      start_interval: 1s",
        )
    replace(
        "tryton_engine/start.sh",
        "db=ledgerarchive-preview-pg",
        'db="${LA_PREFIX:?}-pg"',
    )
    replace(
        "tryton_engine/start.sh", "src=ledgerarchive-preview-pg-data", "src=$db-data"
    )
    for name in ["tryton_engine/cluster.py", "tryton_engine/backup.py"]:
        replace(
            name,
            '"ledgerarchive-preview-pg"',
            'os.environ.get("LA_PREFIX", "ledgerarchive-preview") + "-pg"',
        )
