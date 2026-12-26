"""Build only from a clean, pinned checkout. Docker never receives the checkout."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
from desktop.payload import stage_application, stage_dependencies, copy_into
from macos.verify_stage import verify_stage


def prepare(context):
    context.mkdir(mode=0o700)
    tree = context / "app"
    subprocess.run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
                   cwd="web", check=True)
    stage_application(tree)
    stage_dependencies(tree)
    # Use the same configuration generator and template setup as the packaged
    # launcher. The container owns its local Postgres process, never Docker.
    script = (tree / "tryton_engine/start.sh").read_text()
    config = script[script.index('if [ ! -s "$storage/tryton.conf"'):script.index('if docker_local container inspect')]
    admin = script[script.index('if [ ! -e "$storage/initialized"'):]
    if 'python -B - "$storage"' not in config or "tryton_engine/template.py" not in admin:
        raise RuntimeError("Review Tryton initialization")
    (tree / "configure.sh").write_text(config)
    (tree / "template.sh").write_text(admin)
    # Replace only the desktop Docker transport in this packaged copy.
    for file, start, end, adapter in (
        ("cluster.py", "def database_free_bytes():", "def require_book_space(",
         "def database_free_bytes():\n    return shutil.disk_usage(STORE / 'cluster').free"),
        ("backup.py", "def _postgres(", "def backup(",
         "from cluster_runtime import postgres as _postgres"),
    ):
        target = tree / "tryton_engine" / file
        source = target.read_text()
        left, right = source.index(start), source.index(end)
        if '"docker"' not in source[left:right]:
            raise RuntimeError("Review local database transport")
        target.write_text(source[:left] + adapter + "\n\n" + source[right:])
    for name in ("run.sh", "serve.py", "cluster_runtime.py"):
        copy_into(tree, "docker/" + name, name)
    for name in ("application.lock", "engine.lock"):
        copy_into(context, "windows/" + name, name)
    copy_into(context, "docker/Dockerfile", "Dockerfile")
    verify_stage(context)


if __name__ == "__main__":
    prepare(Path(sys.argv[1]).resolve())
