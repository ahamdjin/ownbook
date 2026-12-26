"""Package-only launch settings. Do not change development ports or the upstream repositories."""


def configure_desktop_worker(replace):
    # A network catalogue scan can outlive the local shutdown window. Disable
    # its registration on both first install (server) and restart (worker).
    replace(
        "twenty/compose.yaml",
        "    TELEMETRY_ENABLED:",
        '    MARKETPLACE_CATALOG_SYNC_CRON_ENABLED: "false"\n    TELEMETRY_ENABLED:',
    )
    # Twenty skips registration when disabled but leaves old schedules in
    # Redis. Use BullMQ's scheduler API before starting the consumer. Never
    # clear a queue or remove workflow jobs. The image entrypoint still runs
    # cron:register:all, then exec hands TERM directly to the Nest worker.
    replace(
        "twenty/compose.yaml",
        '    command: ["yarn", "worker:prod"]',
        """    init: true
    command:
      - sh
      - -ec
      - |
        node - <<'NODE'
        const { Queue } = require('bullmq');
        const redis = new URL(process.env.REDIS_URL);
        const cron = new Queue('cron-queue', {
          connection: { host: redis.hostname, port: Number(redis.port) }
        });
        cron.removeJobScheduler('MarketplaceCatalogSyncCronJob')
          .finally(() => cron.close())
          .catch(error => { console.error(error.message); process.exitCode = 1; });
        NODE
        exec node dist/queue-worker/queue-worker""",
    )


def configure(tree):
    def replace(name, before, after):
        file = tree / name
        text = file.read_text()
        if text.count(before) != 1:
            raise RuntimeError(f"Review {name} before changing the Mac runtime")
        file.write_text(text.replace(before, after))

    configure_desktop_worker(replace)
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
