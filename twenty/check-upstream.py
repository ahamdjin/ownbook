"""Verify Twenty's upstream checkout and extension version pins without changing them."""

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "upstream/twenty"


def git(*args, cwd=UPSTREAM):
    return subprocess.check_output(
        ["git", *args], cwd=cwd, text=True, timeout=40
    ).strip()


def check(ok, issue):
    if not ok:
        raise SystemExit(issue)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--remote", action="store_true", help="Check the official release tags too"
    )
    parser.add_argument(
        "--running", action="store_true", help="Check server and worker images"
    )
    args = parser.parse_args()
    origin = git("remote", "get-url", "origin")
    check(
        origin == "https://github.com/twentyhq/twenty.git", "Unexpected Twenty origin"
    )
    check(not git("status", "--porcelain"), "Upstream has local changes")
    version = json.loads((ROOT / "twenty/package.json").read_text())["devDependencies"][
        "twenty"
    ]
    check(re.fullmatch(r"\d+\.\d+\.\d+", version), "Pin the SDK to an exact version")
    tag = "twenty/v" + version
    sha = git("rev-parse", "HEAD")
    check(
        sha == git("rev-parse", "refs/tags/" + tag + "^{commit}"),
        "Checkout/tag mismatch",
    )
    index = git("ls-files", "--stage", "upstream/twenty", cwd=ROOT).split()
    check(
        index[:2] == ["160000", sha], "Superproject gitlink differs from the checkout"
    )
    for folder, key, package in [
        ("web", "dependencies", "twenty-ui"),
        ("twenty", "devDependencies", "twenty"),
        ("twenty", "devDependencies", "twenty-sdk"),
    ]:
        manifest = json.loads((ROOT / folder / "package.json").read_text())
        lock = json.loads((ROOT / folder / "package-lock.json").read_text())["packages"]
        check(
            manifest[key][package]
            == lock[""][key][package]
            == lock["node_modules/" + package]["version"]
            == version,
            package + " pin mismatch",
        )
    image = "twentycrm/twenty:v" + version
    check(
        "image: " + image + "\n" in (ROOT / "twenty/compose.yaml").read_text(),
        "Compose version mismatch",
    )
    print(
        f"Official origin, clean {tag} ({sha[:12]}), gitlink, SDK, UI and Compose aligned."
    )
    if args.running:
        lines = subprocess.check_output(
            [
                str(ROOT / "twenty/compose"),
                "ps",
                "--format",
                "{{.Service}} {{.Image}} {{.State}}",
            ],
            text=True,
        ).splitlines()
        for name in ("server", "worker"):
            check(
                f"{name} {image} running" in lines,
                f"{name} offline or unexpected image",
            )
        print("Server and worker running on the pinned image.")
    if args.remote:
        refs = {
            ref: commit
            for commit, ref in (
                r.split()
                for r in git(
                    "ls-remote",
                    "--tags",
                    "origin",
                    "refs/tags/twenty/v*",
                    "refs/tags/sdk/v" + version + "*",
                ).splitlines()
            )
        }
        for name in (tag, "sdk/v" + version):
            ref = "refs/tags/" + name
            check(
                refs.get(ref + "^{}", refs.get(ref)) == sha,
                "Official tag mismatch for " + name,
            )
        tags = [
            k.split("/v")[-1]
            for k in refs
            if re.fullmatch(r"refs/tags/twenty/v\d+\.\d+\.\d+", k)
        ]
        print(
            "Official tags confirmed. Latest stable tag:",
            max(tags, key=lambda v: tuple(map(int, v.split(".")))),
        )


if __name__ == "__main__":
    main()
