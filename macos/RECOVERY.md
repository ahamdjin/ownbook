# Recovering a local OwnBook Mac installation

This is a cold, same-release operator procedure for the standard Apple Silicon Mac preview. It requires this source checkout, Python 3.13, the exact original app resources and a local Docker engine. Run commands from the project root. Use a synthetic rehearsal before relying on it. This procedure has been exercised on isolated local engines, with the packaged launcher and cached images.

The import ZIP keeps a provider capture. The [accounting export](../tryton_engine/README.md) pairs a commercial database with its Tryton dump. Neither by itself restores the native CRM. [recovery.py](recovery.py) combines those pairs with the complete Mac data directory, the cold PostgreSQL 16 clusters, both CRM file storage and persisted Redis data for each company. It includes local account credentials and configuration. Treat the entire directory as private. Keep the checkpoint ID separately and use only a trusted checkpoint.

## Before the maintenance window

- Use the standard OwnBook Mac data root and the original local engine. Keep the same architecture and release. This procedure excludes legacy LedgerArchive, parallel clean profiles, unbound or preview books, a running migration and external file storage.
- Keep an independent copy of the app and exact images. The checkpoint records the release hash and image IDs. It excludes app binaries and image layers. The target needs the same locally loaded images for PostgreSQL, Twenty and Redis. A tag alone can change.
- Make sure the machine has space for independent copies. Keep the source intact until the recovered installation passes verification. Never use a shared engine for the destination.
- Open every company normally and finish any outstanding changes, migrations, scheduled work and document sends. Stop editing and leave the source app and its engine running while generating the pairs. Do not start an import, change companies or issue writes during capture.

## Capture

In a Bash shell, adjust the resources and output paths. The output directory must be new, outside the source tree and data root, with an existing private parent. The Python module in the packaged runtime uses the installed engine and book paths.

```bash
set -eu
umask 077
res="/Applications/OwnBook.app/Contents/Resources"
base="$HOME/Library/Application Support/OwnBook Mac"
root="$base/$(cat "$res/version")"
context="$(cat "$base/data/docker-context")"
checkpoint="$HOME/ownbook-checkpoint-$(date +%Y%m%d-%H%M%S)"
for file in "$base"/data/workspaces/*.sqlite; do
  test -f "$file"
  (
    cd "$root"
    env -i HOME="$HOME" PATH="$root/tools/bin:$root/python/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
      DOCKER_CONFIG="$root/tools/docker-config" LANG=en_US.UTF-8 \
      PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 LA_PREFIX=ownbook-preview \
      LA_DOCKER_CONTEXT="$context" OWNBOOK_ENGINE=tryton NO_PROXY=localhost,127.0.0.1 \
      "$root/python/bin/python3.13" -B -m tryton_engine.backup "$(basename "$file" .sqlite)"
  )
done
```

**Quit OwnBook completely now.** Wait for the local services to stop. Leave the Docker engine running. In the same shell run

```bash
id="$(.venv/bin/python -B macos/recovery.py backup "$checkpoint" --resources "$res" --context "$context")"
printf '%s\n' "$checkpoint" "$id"
.venv/bin/python -B macos/recovery.py verify "$checkpoint" --id "$id"
```

Retain the printed ID away from the checkpoint. A failed check requires investigation. If a book changed after export, repeat the export and shutdown. Never edit a manifest, pending marker or database to make a check pass. Copy the whole verified folder to independent storage. The ID detects mismatches against your separately held value. It does not protect the contents from disclosure.

## Restore into an unused destination

On a fresh Mac user and dedicated empty local engine with the same three images, keep OwnBook closed. Do not run the launcher to provision a blank book first. The tested target used the Docker Desktop socket layout. Set the paths to the copied checkpoint and exact app and supply the original ID. Use the target context, either desktop-linux or colima-ownbook-mac. The engine must already be running.

```bash
set -eu
res="/Applications/OwnBook.app/Contents/Resources"
context="desktop-linux"
checkpoint="/path/to/copied/checkpoint"
read -r -p "Original checkpoint ID > " id
.venv/bin/python -B macos/recovery.py verify "$checkpoint" --id "$id"
.venv/bin/python -B macos/recovery.py restore "$checkpoint" --id "$id" --resources "$res" --context "$context"
```

The operator checks the manifest before creating target storage. It stages host files, rewrites the local Tryton directory, restores service data, checks the book commit IDs, posting maps and CRM workspace IDs with isolated database processes, then publishes the data directory. The application must remain closed until that final step. A rejected checkpoint does not repair source data. A handled interruption before publication triggers cleanup of the temporary recovery resources. After a power loss, forced kill or Docker failure, retain the original checkpoint and use a new empty destination. Never run a global Docker cleanup.

## Acceptance

Start the same OwnBook app. Check each business independently. Compare IDs, contacts, relationships, tasks, document history, custom fields, attachment bytes, invoice allocations, bank balances, trial balance and original import downloads with the pre-capture records. Confirm the correct company opens, restart and repeat. Test an additional write only on an isolated copy. External mail, third-party authorizations, remote storage, work held only in memory, and uncommitted browser edits are outside this procedure.

---

[OwnBook](https://ownbook1.vercel.app/) · [Backup guide](https://ownbook1.vercel.app/docs/migration/backups) · [Report a problem](https://ownbook1.vercel.app/#report)
