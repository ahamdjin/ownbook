"""Positive list for the two local desktop launchers. Run from the project root."""

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

from macos.preview_runtime import configure
from twenty.workspace_config import BOOK_PORT, TWENTY_PORT

# Only the packaged endpoints differ. Launchers read the staged workspace registry.
PREVIEW_PORTS = {BOOK_PORT: 28317, TWENTY_PORT: 28325, 15488: 25488}


def digest(p):
    with p.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def copy_into(tree, source, dest=None):
    source = Path(source)
    target = tree / (dest or source)
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(
            source,
            target,
            symlinks=True,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(
                "__pycache__",
                "*.pyc",
                ".git",
                ".DS_Store",
                ".cache",
                "direct_url.json",
                ".env",
                ".npmrc",
                ".env.*",
                ".yarn-integrity",
            ),
        )
    else:
        shutil.copyfile(source, target)
        target.chmod(0o700 if source.stat().st_mode & 0o111 else 0o600)


def stage_application(tree):
    """Produce a new, data-free application tree before platform-specific additions."""
    if tree.exists():
        raise ValueError("Choose a fresh staging directory.")
    subprocess.run(["npm", "run", "build"], cwd="web", check=True)
    tree.mkdir()

    def copy(source, dest=None):
        copy_into(tree, source, dest)

    for d in [
        ".",
        "migration_tools",
        "preservation",
        "qbo_files",
        "xero_files",
        "tryton_engine",
        "twenty",
    ]:
        for p in Path(d).glob("*.py"):
            if not p.name.startswith("test") and p.name not in (
                "bootstrap.py",
                "check-upstream.py",
            ):
                copy(p)
    for name in (
        "viewer.html preservation/import_limits.json preservation/offline.css upstream.lock benchmarks/engines.lock "
        "tryton_engine/start.sh twenty/cli twenty/compose twenty/compose.yaml twenty/workspace.json twenty/package.json "
        "twenty/yarn.lock twenty/.yarnrc.yml twenty/tsconfig.json twenty/src "
        "twenty/onboarding/empty-workspace.cjs twenty/onboarding/install.cjs twenty/settings/actions.cjs twenty/settings/install.cjs twenty/settings/navigation.mjs twenty/settings/page.mjs "
        "brand/colors.css brand/twenty-theme.css brand/shell.css brand/counters-73/OwnBook-V.svg brand/counters-73/OwnBook-V-dark.svg "
        "web/index.html web/dist/app.js web/dist/app.css web/dist/mark.svg web/settings/pages.json web/invoice-pdf.mjs"
    ).split():
        copy(name)
    for font in set(re.findall(r"[\w-]+\.woff2", Path("web/dist/app.css").read_text())):
        copy(Path("web/dist") / font)
    for f in Path("twenty").glob("*.js"):
        copy(f)
    copy("macos/first_run.py", "first_run.py")
    copy("macos/startup_control.py", "startup_control.py")
    copy("macos/verify_sources.py", "verify_sources.py")
    # Isolate all endpoints from a developer installation, including the URLs emitted by the SDK.
    for p in tree.rglob("*"):
        if not p.is_file() or (p.name != "workspace.json" and p.suffix not in [
            ".ts",
            ".tsx",
            ".js",
            ".mjs",
            ".cjs",
            ".py",
            ".yaml",
            ".sh",
            ".html",
            "",
        ]):
            continue
        s = p.read_text()
        for old, new in PREVIEW_PORTS.items():
            s = re.sub(r"(?<![\w-])" + str(old) + r"(?![\w-])", str(new), s)
        s = s.replace("ledgerarchive-accounting-pg", "ledgerarchive-preview-pg").replace(
            "ledgerarchive-twenty", "ledgerarchive-preview-twenty"
        )
        if p.suffix == ".py":
            s = s.replace('"colima-ledgerarchive"', 'os.environ["LA_DOCKER_CONTEXT"]')
        else:
            s = s.replace(
                "--context colima-ledgerarchive", '--context "${LA_DOCKER_CONTEXT:?}"'
            )
        if p.name == "compose.yaml":
            s = s.replace(
                "if (port >= 18325", f"if (port === {PREVIEW_PORTS[TWENTY_PORT]} || port >= 18325"
            ).replace(":-unless-stopped", ":-no")
            s = s.replace(f"LEDGER_PORT:-{TWENTY_PORT}", f"LEDGER_PORT:-{PREVIEW_PORTS[TWENTY_PORT]}")
        if p.name == "start.sh":
            s = s.replace("$PWD/data/tryton/venv/bin:$HOME/.local/bin:", "$PWD/engine/bin:")
            s = (
                s[: s.index('if [ ! -x "$storage/venv')]
                + s[s.index('if [ ! -s "$storage/tryton.conf"') :]
            )
        if p.name == "__init__.py":
            s = s.replace('LOCAL / "venv/bin/python"', 'ROOT / "engine/bin/python"')
        if p.name in ("setup_book.py", "connectors.py"):
            # In the download there is no Git history. Validate the bundled files against the pinned tree.
            start, end, block = (
                (
                    "def check_sources()",
                    "if __name__",
                    'def check_sources():\n    from verify_sources import verify\n    for name in ("upstream/beancount","upstream/python-accounting"):\n        verify(name, PINS[name])\n\n',
                )
                if p.name == "setup_book.py"
                else (
                    "def check(repo)",
                    "def qbo_export",
                    "def check(repo):\n    from verify_sources import verify\n    verify(repo, PINS[repo])\n\n",
                )
            )
            s = s[: s.index(start)] + block + s[s.index(end, s.index(start)) :]
        p.write_text(s)
    configure(tree)
    # Keep notices byte-for-byte intact, outside the runtime rewrites above.
    for notice in ("LICENSE", "THIRD_PARTY_NOTICES.md", "licenses", "macos/notices"):
        copy(notice)
    copy("web/node_modules/playwright-core")


def stage_dependencies(tree, *, python_lib=None):
    """Use the same pinned sources on both platforms and verify the bundled Mac wheel."""
    pins = dict(
        line.split()
        for name in ("benchmarks/engines.lock", "upstream.lock")
        for line in Path(name).read_text().splitlines()
    )
    manifest = {}
    for repo, parts in {
        "dlt-quickbooks": ["sources", "LICENSE"],
        "xerotrust": ["src", "LICENSE.txt"],
        "python-accounting": ["python_accounting", "config.toml", "LICENSE"],
        "beancount": ["COPYING", "CREDITS", "beancount", "meson.build"],
    }.items():
        folder = "upstream/" + repo
        git = ["git", "--no-optional-locks", "-C", folder]
        if subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip() != pins[
            folder
        ] or subprocess.check_output(git + ["status", "--porcelain"]):
            raise ValueError("Review pinned upstream " + repo)
        for part in parts:
            copy_into(tree, Path(folder) / part)
        paths = [tree / folder]
        if repo == "beancount" and python_lib is not None:
            paths.append(python_lib / "beancount")
        manifest[folder] = [
            pins[folder],
            {
                str(f.relative_to(tree)): digest(f)
                for d in paths
                for f in d.rglob("*")
                if f.is_file()
            },
        ]
    (tree / "sources.json").write_text(json.dumps(manifest))
