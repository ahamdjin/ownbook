"""Register a per-user launchd job for this checkout. No system service or root access."""
import os
from pathlib import Path
import plistlib
import subprocess

from .runner import ROOT, REPORTS

LABEL = "dev.ownbook.migration-quality"


def install():
    python = ROOT / ".venv/bin/python"
    if not python.is_file():
        raise SystemExit("Set up the project virtual environment first.")
    domain = f"gui/{os.getuid()}"
    plist = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
    plist.parent.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    options = dict(Label=LABEL, RunAtLoad=True, StartInterval=300, ProcessType="Background",
                   Nice=12, WorkingDirectory=str(ROOT), LowPriorityIO=True,
                   ProgramArguments=[str(python), "-B", "-m", "migration_quality.runner"],
                   EnvironmentVariables={"PATH": f"{Path.home()}/.local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"},
                   StandardErrorPath=str(REPORTS / "agent.log"), StandardOutPath=str(REPORTS / "agent.log"))
    if plist.exists():
        if plistlib.loads(plist.read_bytes()) != options:
            raise SystemExit(f"Review existing job before replacing {plist}")
    else:
        with plist.open("xb") as target:
            plistlib.dump(options, target)
    subprocess.run(["/usr/bin/plutil", "-lint", str(plist)], check=True)
    if subprocess.run(["/bin/launchctl", "print", f"{domain}/{LABEL}"], capture_output=True).returncode:
        subprocess.run(["/bin/launchctl", "bootstrap", domain, str(plist)], check=True)
    print("OwnBook checks registered for", ROOT)


if __name__ == "__main__":
    install()
