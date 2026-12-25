"""Build the Apple Silicon tester from a positive list. Never archive a checkout or a book."""

import os
import platform
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
if (
    platform.machine() != "arm64"
    or platform.system() != "Darwin"
    or sys.version_info[:2] != (3, 13)
):
    raise SystemExit("Build on Apple Silicon with .venv/bin/python (3.13)")
os.umask(0o077)
out = ROOT / "output/mac/builds.noindex"
out.mkdir(exist_ok=True, parents=True)
stage = Path(tempfile.mkdtemp(prefix="build-", dir=out))
print(stage, flush=True)
tree = stage / "payload"
sys.path.insert(0, str(ROOT))
from desktop.payload import copy_into, stage_application, stage_dependencies

stage_application(tree)


def copy(source, dest=None):
    copy_into(tree, source, dest)


base = Path(sys.base_prefix).resolve()
copy(base / "bin/python3.13", "python/bin/python3.13")
copy(base / "lib", "python/lib")
lib = "lib/python3.13/site-packages"
copy(Path(".venv") / lib, Path("python") / lib)
copy(Path("data/tryton/venv") / lib, Path("engine") / lib)
(tree / "engine/bin").mkdir()
(tree / "engine/bin/python").symlink_to("../../python/bin/python3.13")
admin = tree / "engine/bin/trytond-admin"
admin.write_text(
    '#!/bin/sh\nexec "$(dirname "$0")/python" -B -c \'from trytond.cli.admin import main; main()\' "$@"\n'
)
admin.chmod(0o700)
node = Path(shutil.which("node")).resolve()
copy(node, "python/bin/node")
copy(node.parents[1] / "LICENSE", "notices/Node-LICENSE")
copy("twenty/node_modules")
copy("web/node_modules/playwright-core")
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
    git = ["git", "-C", folder]
    if subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip() != pins[
        folder
    ] or subprocess.check_output(git + ["status", "--porcelain"]):
        raise ValueError("Review pinned upstream " + repo)
    for part in parts:
        copy(Path(folder) / part)
    paths = [tree / folder]
    if repo == "beancount":
        paths.append(tree / "python" / lib / "beancount")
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
from relocate import relocate
from verify_stage import verify_stage

relocate(tree, base)
from runtime_tools import stage_tools
stage_tools(tree)
verify_stage(tree)
if "--stage" in sys.argv:
    sys.exit()
from bundle import bundle

bundle(stage)
