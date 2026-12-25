"""Install the local book runtime without building inside upstream checkouts."""

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PINS = dict(
    line.split() for line in (ROOT / "benchmarks/engines.lock").read_text().splitlines()
)


def check_sources():
    for name in ("python-accounting", "beancount"):
        path = "upstream/" + name
        git = ["git", "-C", str(ROOT / path)]
        head = subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip()
        if head != PINS[path] or subprocess.check_output(
            git + ["status", "--porcelain"]
        ):
            raise SystemExit(f"Expected clean pinned checkout at {path}")


if __name__ == "__main__":
    check_sources()
    venv = ROOT / ".venv"
    python = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not python.exists():
        subprocess.run(["uv", "venv", "--python", "3.13", str(venv)], check=True)
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "beancount.zip"
        subprocess.run(
            [
                "git",
                "-C",
                str(ROOT / "upstream/beancount"),
                "archive",
                "--format=zip",
                "-o",
                str(source),
                "HEAD",
            ],
            check=True,
        )
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--python",
                str(python),
                "-r",
                str(ROOT / "book-requirements.txt"),
                str(source),
            ],
            check=True,
        )
    subprocess.run(["uv", "pip", "check", "--python", str(python)], check=True)
