# OwnBook for Docker

This preview runs the standalone OwnBook browser app on one computer. Use synthetic USD books. For the integrated Twenty CRM, workspace launcher and desktop PDF tools, use the Mac release. This image has no mail or keychain setup, desktop browser for PDF generation, private converter or connected provider credentials.

## Start

Use Docker with Compose v2 and Linux containers. Save [compose.yaml](compose.yaml) in its own directory, then run these commands there. Stop the Mac preview first because it uses the same local port. If GitHub requires authentication, use a GitHub account with read access to this package. The repository's visibility and the package's visibility are independent.

```sh
docker compose pull
docker compose up -d --wait --wait-timeout 360
```

Open [local books](http://127.0.0.1:28317/) using that exact address. First launch prepares PostgreSQL and the Tryton template before the application answers. Start with **My business**. The first book has no example entries. The standalone app includes Transactions, Invoices, Bills, Reports and Import data.

Use `docker compose stop` to stop and `docker compose up -d --wait` to reopen. If setup fails, inspect `docker compose ps -a` and `docker compose logs --tail 50` locally. Keep logs private.

## Storage

Compose publishes only the browser port on 127.0.0.1. Keep that binding. Never expose this single-user preview to a public network. No Docker socket or external database is needed. PostgreSQL listens inside the container on loopback. The named volume `ownbook-local_books` holds the PostgreSQL 16 cluster, the SQLite workspaces, source archives and generated local credentials together. Tryton owns the journal and OwnBook verifies its local projection. Never share a volume between running instances.

Preserve the complete stopped volume before changing versions. Keep that copy private. Removing the volume, including with `docker compose down -v`, destroys these local books. Never point this preview at an existing Mac installation.

## Build and verification

From a clean [recursive source checkout](../README.md#source-checkout) with Python 3.12 or newer, Git, Node 22 and npm, run the following at the project root.

```sh
stage="$(mktemp -d)"
python3 -B docker/prepare.py "$stage/context"
docker build -t ownbook:local "$stage/context"
OWNBOOK_IMAGE=ownbook:local docker compose -f docker/compose.yaml up -d --wait --wait-timeout 360 --pull never
```

Use the generated context only. The builder uses the desktop source allowlist, package ports, native template setup and upstream revisions. It uses the two hash-locked Linux Python environments shared with the WSL build. The container substitutes its local PostgreSQL tools for the desktop Docker transport. The app runs as the postgres OS user. Secrets are generated at first start inside the volume.

The [release workflow](../.github/workflows/container.yml) builds natively on Linux amd64 and arm64. Its default dispatch tests without publishing. Both builds must open with a blank book, post a synthetic sale to a separate book, pass the Tryton audit and retain both books unchanged after restart before the registry job runs. The final jobs repeat those checks on fresh pulls. The smoke script is for a disposable CI environment with an empty volume only.

---

[OwnBook](https://ownbook1.vercel.app/) · [Docker guide](https://ownbook1.vercel.app/docs/getting-started/docker) · [Report a problem](https://ownbook1.vercel.app/#report)
