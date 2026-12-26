# Shared desktop packaging

Both [Mac](../macos/README.md) and [Windows](../windows/README.md) build from this checkout. Run either builder from the project root. Keep platform launchers and system dependencies in their own folders.

- [payload.py](payload.py) builds the web client, selects the application files, isolates preview ports and stages the pinned dependency sources. Add new runtime folders or non-Python assets here once. The web assets include the current script, stylesheet, mark and referenced fonts.
- The payload includes the [OwnBook license](../LICENSE), [dependency inventory](../THIRD_PARTY_NOTICES.md), license texts and Docker notices. Review the final platform-specific contents and source obligations before distributing a build.
- The [workspace registry](../twenty/workspace.json) supplies development endpoints. The staged registry supplies preview endpoints to the host, launcher and accounting service. The [shared startup path](../app.py) creates an empty first book. The [runtime adjustments](../macos/preview_runtime.py) isolate services. [Test data](../tests/README.md) stays outside the release.
- The Mac builder adds Python, Node and tools. The Windows builder adds Linux locks and adapts launch and credential handling. Never reuse a previous build directory, an installed app or a company directory as input.
- Run `.venv/bin/python -B -m unittest desktop.test_payload` after building the web client. It checks the fresh directory requirement, release contents, ports, Python syntax and blank-company default without launching either application. Platform installation and first-run tests are separate.

---

[OwnBook](https://ownbook1.vercel.app/) · [Documentation](https://ownbook1.vercel.app/docs) · [Report a problem](https://ownbook1.vercel.app/#report)
