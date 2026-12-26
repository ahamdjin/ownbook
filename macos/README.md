# OwnBook for Mac

The local preview runs on Apple Silicon. Built-in services require macOS 15 or later. On macOS 14, use Docker Desktop. Allow 8 GB of free storage and an internet connection for first setup. A browser opens the workspace. Read [Start Here](Start%20Here.txt) for setup and limits. Use only synthetic data. The preview has a local ad hoc signature. There is no Apple Developer ID signature or notarization.

## Build

From the configured project root, run `.venv/bin/python -B macos/build.py`. Use the project's Python 3.13 managed runtime, the populated Tryton environment, the installed web dependencies, installed Twenty dependencies, a standalone Apple Silicon Node installation with its license, and Xcode Command Line Tools. The [shared desktop builder](../desktop/README.md) rebuilds and tests the web client before packaging.

- [build.py](build.py) assembles a fresh runtime from selected sources, installed libraries, notices and assets. It validates Git revisions on the build machine, sets separate loopback ports and Docker names in the staged files and leaves upstream checkouts unchanged. The optional private qbo_conversion directory stays out.
- [relocate.py](relocate.py) fixes the staged Python install name. [verify_stage.py](verify_stage.py) checks paths, symlink targets and private file exclusions. [verify_sources.py](verify_sources.py) checks the bundled connector files and version pins without requiring Git on testers’ Macs.
- [bundle.py](bundle.py) compiles the SwiftUI launcher, runs [check_sample.py](check_sample.py) against the [five synthetic files](sample.py) with the bundled interpreter, then creates an ad hoc signed app, ZIP and SHA-256 file in a fresh output/mac/builds.noindex/build-* directory. Share only a reviewed ZIP. Build folders may also hold test credentials and must stay local.
- [Launcher.swift](Launcher.swift) displays startup progress, retries, opens the ledger and requests shutdown over a private pipe. [launch.sh](launch.sh) selects a local Docker socket and verifies and extracts the payload into a version-specific folder. [first_run.py](first_run.py) uses the existing Twenty provisioning API, handoff, Tryton template, read models and workflow installer. The local data directory is shared across payload versions. Initial container images may need a network download.
- [check_browser.mjs](check_browser.mjs) checks the empty workspace in headless Chrome via the existing Playwright dependency. Supply a single-use login URL over stdin only. With a sample directory argument it uploads the five synthetic files to the running preview and verifies the import. Use only on a test installation. Run from a private output folder. The script saves screenshots there.

## First launch and upgrades

[preview_runtime.py](preview_runtime.py) adjusts only the packaged application. New books use the standard chart of accounts and start with zero transactions. During initial setup the existing Twenty provisioning routine archives the built-in example people, companies and opportunities. Sample import files stay in the private build folder. Tryton and Twenty initialize concurrently. The primary Twenty server skips repeated schema setup only for a previously verified database container and image pair. New secondary workspaces use normal setup.

When the earlier preview holds only the original Northstar Studio sample book at version zero, the default launch uses an isolated empty workspace under clean/ and the ledgerarchive-blank Docker project prefix. Hold Option while launching to use the earlier preview. The original books, saved imports and CRM data remain in the original profile. Close the launcher before switching. The --previous argument selects the same path for testing. To check the older workspace with check_browser.mjs, set LA_TEST_PREVIOUS=1.

For a complete local Mac installation, follow the [cold recovery procedure](RECOVERY.md). A matched accounting export alone omits the native CRM, its files and the shared provider archive.

## Isolation

The install stores files in ~/Library/Application Support/OwnBook Mac. Docker Desktop uses desktop-linux. Colima uses colima-ownbook-mac. The launcher stores the selected context on first run. Keep the matching Docker volumes together with the private files. The preview uses 28325 for Twenty, 28317 for the ledger, and 25488 for Tryton PostgreSQL, all on loopback. Secondary workspaces use the existing dynamically selected port range. Closing the launcher requests an orderly stop. It does not remove databases or shut down a shared Docker daemon.

Before wider distribution, validate on another Mac with Docker Desktop, review third-party redistribution and notices, and sign and notarize a release. No production credentials, live integrations or real financial data should be used in the preview.

## Disk image

Open the DMG, drag **OwnBook** onto **Applications**, eject the image and open the copy in Applications. Read **Start Here.txt** in the image before first use. No Apple developer account is needed. This is an ad hoc signed app in an unsigned, unnotarized disk image. macOS may warn that it cannot verify the developer or prevent opening the app. Keep macOS protections enabled.

On first use, keep the launcher open while it prepares the local services. It reuses Docker Desktop when available. Otherwise macOS 15 or newer can use the included Colima tools and a dedicated local VM. The first launch downloads the VM image when needed and any missing service images. If setup reports a failed download, check the connection and free space, then choose **Retry**. Existing installations keep their original support folder and engine.

### Quitting during setup

Use **Stop and quit** or close the launcher. Reopen the same app to continue. Partial downloads may restart. Completed images, database volumes and setup markers stay in place.

[The shell launcher](launch.sh) reserves stdin for commands. [Startup control](startup_control.py) isolates the clients that start Colima and pull images. A stop request interrupts those clients. It never calls Docker shutdown or removes volumes. [The setup worker](first_run.py) checks for Stop between durable steps. It allows active database migrations and accounting template initialization to finish before stopping the app services. Creating the workspace and recording its ID stay together. Installing the extension, publishing routes and opening a book also finish their current step before exit. Closing during a database step can take a minute or more. The launcher shows elapsed time.

Run [the startup checks](check_startup.py) and [the packaged outage checks](check_offline.py) for changes here. For a release test, use a fresh disposable home, quit during the initial VM download, then quit during the first database setup. Check for a clean exit, stopped app containers, no host listeners and intact volumes. Reopen that same profile and verify a single workspace, one matching ledger and unchanged balances after restarting.

### Package a tested build

From the repository root, set `stage` to the build directory containing the tested `OwnBook for Mac` folder. Use a new release directory for each build.

```sh
mkdir -p output/mac/releases
release="$(mktemp -d "$PWD/output/mac/releases/0.1.9-XXXXXXXX")"
uvx --from 'dmgbuild==1.6.7' python -B macos/dmg.py "$stage/OwnBook for Mac" --output-dir "$release"
(cd "$release" && shasum -a 256 -c *.dmg.sha256)
```

The [packager](dmg.py) checks the app signature, file modes and runtime hash. It verifies the image with `hdiutil`, mounts it read-only, checks the guide and Applications link, and compares both the mounted app and a temporary copy against the input. It writes the DMG and SHA-256 file only after verification. Without `--output-dir` it uses `release` inside the build directory. Existing images and checksum files are never replaced.

## 0.1.2 launcher checks

Run `.venv/bin/python -B macos/check_offline.py "/path/to/OwnBook.app"` with a newly built app. The test extracts the signed runtime in a temporary home and simulates failed Docker downloads. It checks concurrent requests, a single error and reuse on retry. It does not measure a successful Docker Desktop startup. The launcher can recover a missing Colima context for an existing preview profile without switching the default Docker context.

Run `node benchmarks/check_import_errors.mjs` from the project root with the development app running. The test intercepts connection checks in an isolated browser and verifies that file selection remains available during outages.

## 0.1.3 saved workspace startup

The packaged Compose configuration probes PostgreSQL, Redis and the server every second during startup, then returns to five-second health checks. The local test used Compose 2.37.3 and Docker Engine 29.5.2 with start_interval support. The launcher starts the database and Redis before checking the database container and image against the verified marker. A container change on upgrade can trigger one full setup check.

On a verified restart, the worker registers recurring jobs on its normal entrypoint after the server becomes healthy. First setup keeps registration on the server after migrations. Secondary workspaces keep their own setup. The launcher still verifies the workspace identity and synchronizes accounting views before signaling Ready. Only initial book creation constructs an extra application instance.

The [desktop worker configuration](preview_runtime.py) disables the network marketplace scan and removes its previous schedule on upgrade. Other schedules and queued jobs stay intact. The worker receives the quit signal directly so it can finish active jobs before Redis saves pending work.

Run `.venv/bin/python -B macos/check_startup.py` to test the startup branches without touching Docker or any local books. Time saved-book restarts separately from installation, Docker boot and database upgrades. Check the dashboard after login, worker registration, and balances in all test books.

## 0.1.4 local engine selection

Apple Silicon users on macOS 15+ can start without Docker Desktop or Homebrew. macOS 14 requires Desktop. Initial setup needs internet for missing service images and the Colima VM base. This build does not install Docker Desktop. Quitting stops the app services and leaves the VM available for subsequent launches.

1. A saved `data/docker-context` always wins, including older installations. A missing saved engine is an error. Restore its original storage before retrying.
2. On a new installation, prefer Docker Desktop under /Applications or ~/Applications, or its running local socket. Start Desktop if needed and wait for it to respond.
3. Otherwise start a dedicated Colima profile using Apple virtualization. Preserve ~/.colima with the support folder. The Docker client stores context metadata and its Compose plugin inside the extracted runtime. It does not switch the user's default Docker context.

[Runtime staging](runtime_tools.py) verifies binary SHA-256 values before packaging. The build machine needs the Docker CLI 29.3.0 at ~/.local/bin/docker and Compose 2.37.3 at ~/.docker/cli-plugins/docker-compose. The [license files](notices/) are from their upstream release tags. Stage the upstream colima-darwin-arm64 v0.10.3 executable as output/release-014/colima with its matching Homebrew license under /opt/homebrew/opt/colima. Extract the Homebrew Lima 2.2.1 arm64_sequoia bottle into output/release-014 after verifying SHA-256 `47a100808049a4d9903d94f69c00ae74e4548fa3c3073a8aa70b847891de735b`. Preserve the original virtualization entitlement. Never copy the build machine's Docker config or credentials into the payload.

[Offline checks](check_offline.py) simulate Desktop startup, retry, unavailable engines and saved context protection. A real Desktop run on a separate Mac remains a distribution check.

---

[OwnBook](https://ownbook1.vercel.app/) · [Mac setup](https://ownbook1.vercel.app/docs/getting-started/mac) · [Report a problem](https://ownbook1.vercel.app/#report)
