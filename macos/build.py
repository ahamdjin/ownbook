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
stage_dependencies(tree, python_lib=tree / "python" / lib)
from relocate import relocate
from verify_stage import verify_stage

relocate(tree, base)
from runtime_tools import stage_tools
stage_tools(tree)
verify_stage(tree)

# Tryton runs in a fresh interpreter for every accounting write. Ship
# validated bytecode for its dependencies, never a developer's __pycache__.
# Relative filenames keep build paths out of tracebacks and the archive.
import py_compile

for package in ("trytond", "proteus", "sql", "psycopg", "psycopg_pool", "werkzeug", "genshi"):
    for source in (tree / "engine" / lib / package).rglob("*.py"):
        relative = source.relative_to(tree)
        if "tests" in relative.parts:
            continue
        py_compile.compile(
            str(source),
            dfile=str(relative),
            invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH,
            doraise=True,
        )
if "--stage" in sys.argv:
    sys.exit()
from bundle import bundle

bundle(stage)
