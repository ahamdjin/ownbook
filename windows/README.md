# OwnBook for Windows x64

This unsigned preview is an online bootstrapper for Windows 11 x64. It opens the workspace in the default browser and keeps a console for status, reopen and stop commands. Use synthetic data only. No Windows runtime tests have been performed.

- main.go requests approval for WSL installation when needed. Windows may require a restart. It verifies the Ubuntu download, imports OwnBook-Preview and passes the compressed application through stdin. It opens only the loopback sign-in handoff.
- provision.sh sets up the dedicated Linux user and services. An integrated Docker socket can be reused before first setup. Otherwise Ubuntu supplies the engine. Keep the original engine and the WSL registration with its virtual disk under %LOCALAPPDATA%/OwnBook/Preview/Linux. Unregistering the distribution can destroy books.
- start.sh prepares separate Python environments, installs workspace dependencies and runs the shared startup sequence. Use Q and Enter for shutdown. The local Linux engine can remain running.
- application.txt and engine.txt are inputs to uv pip compile with --no-build --python-platform x86_64-unknown-linux-gnu --python-version 3.13 --generate-hashes. The resulting lock files are shipped.
- From the project root, run `.venv/bin/python -B windows/build.py` with the Go toolchain at output/windows/go and the web dependencies installed. The [shared desktop builder](../desktop/README.md) prepares a fresh application tree and checks the pinned sources. Windows uses separate Linux dependency locks and excludes Mac binaries, credentials and local data. It checks PE headers and embedded bytes without running the application.

Windows credential storage for Gmail and Stripe, the Mac Keychain sandbox connection and local Chrome PDF integration are outside this preview. Use file imports. Before distribution, validate fresh setup, port forwarding, repeat launch, import reconciliation, shutdown and upgrade on Windows, then review notices and sign the executable.

---

[OwnBook](https://ownbook1.vercel.app/) · [Windows setup](https://ownbook1.vercel.app/docs/getting-started/windows) · [Report a problem](https://ownbook1.vercel.app/#report)
