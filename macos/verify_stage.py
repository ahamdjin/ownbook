"""Check a never-launched payload before packaging."""

from pathlib import Path


def verify_stage(tree):
    app = tree / "app" if (tree / "Dockerfile").is_file() else tree
    for name in ("data", "tests", "examples", "preservation/generated_companies.py",
                 "preservation/mutations.py", "xero_files/offline.py"):
        if (app / name).exists():
            raise ValueError(f"Unexpected data or test fixture in release: {name}")
    for f in tree.rglob("*"):
        if f.is_symlink():
            if f.readlink().is_absolute() or not f.resolve().is_relative_to(tree):
                raise ValueError(f"Nonportable link {f}")
        if (
            f.name != "cacert.pem"
            and f.name.endswith((".sqlite", ".key", ".env", ".pem", ".p12", ".token"))
            or f.name in ("twenty-login.txt", "qbo_conversion")
            or (f.name == ".dlt" and "_templates" not in f.parts)
        ):
            raise ValueError(f"Unexpected file {f}")
        if f.is_file() and f.suffix in (
            ".py",
            ".ts",
            ".js",
            ".json",
            ".sh",
            ".cjs",
            ".mjs",
            ".yaml",
            ".txt",
            ".html",
        ):
            if str(Path.home()).encode() in f.read_bytes():
                raise ValueError(f"Home path in {f}")
