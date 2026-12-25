"""Stage only verified Apple Silicon tools. Never copy a user's Docker config."""
import hashlib
import shutil
from pathlib import Path


def stage_tools(tree):
    source = Path("output/release-014")
    lima = source / "lima/2.2.1"
    tools = tree / "tools"
    agent = "share/lima/lima-guestagent.Linux-aarch64.gz"
    binaries = {
        "bin/docker": (Path.home() / ".local/bin/docker", "8bddd5d4a108abd4a79770665aef0044efd073d97f7ac519667a3ea79710971b"),
        "docker-config/cli-plugins/docker-compose": (Path.home() / ".docker/cli-plugins/docker-compose", "5ad39f8157d638e14d7953e48c333d978305b84b080e571f64563afd4d2ce696"),
        "bin/colima": (source / "colima", "980ad8bf61a4ca370243f4cb41401a61276dcd2c2502bee7b9b86f9250169f34"),
        "bin/lima": (lima / "bin/lima", "88aeac60dbcb69ec675c0ce9af24d5f66255f4899fa73320402db57925500832"),
        "bin/limactl": (lima / "bin/limactl", "9e2c3877ece50da7dbdd999bac5777d3d6ff1f4c56d35be4bbdc5a73975d207a"),
        agent: (lima / agent, "ac5191e9a41bb3997c5c4d1668eaeae98c23721874158aa88a641f646ae549aa"),
    }
    for name, (path, expected) in binaries.items():
        dest = tools / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
        if hashlib.sha256(dest.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Unexpected tool version for {name}")
        dest.chmod(0o644 if name == agent else 0o755)
    shutil.copytree(lima / "share/lima/templates", tools / "share/lima/templates")
    notices = tools / "notices"
    shutil.copytree(Path(__file__).parent / "notices", notices)
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(lima / name, notices / ("lima-" + name))
    shutil.copyfile("/opt/homebrew/opt/colima/LICENSE", notices / "colima-LICENSE")
