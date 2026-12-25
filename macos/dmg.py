"""Build a Finder disk image from a tested, signed Mac preview folder."""

import hashlib
import os
import plistlib
import subprocess
import sys
from pathlib import Path

import dmgbuild

root = Path(sys.argv[1]).resolve(strict=True)
app = root / "OwnBook.app"
version = plistlib.loads((app / "Contents/Info.plist").read_bytes())[
    "CFBundleShortVersionString"
]
target = Path.home() / "Downloads" / f"OwnBook-{version}-macOS-arm64.dmg"
if target.exists() or target.is_symlink():
    raise SystemExit(f"Already exists: {target}")
items = [app]
for item in items:
    if item.is_symlink() or any(p.is_symlink() for p in item.rglob("*")):
        raise ValueError("Unexpected link in the release folder")


def verify_app(path):
    subprocess.run(["codesign", "--verify", "--strict", path], check=True)
    resources = path / "Contents/Resources"
    with (resources / "runtime.tar.gz").open("rb") as stream:
        if (
            hashlib.file_digest(stream, "sha256").hexdigest()
            != (resources / "version").read_text().strip()
        ):
            raise ValueError("Runtime checksum mismatch")


verify_app(app)
dmgbuild.build_dmg(
    str(target),
    "OwnBook",
    settings={
        "format": "UDZO",
        "files": [str(p) for p in items],
        "symlinks": {"Applications": "/Applications"},
        "icon": str(app / "Contents/Resources/AppIcon.icns"),
        "window_rect": ((220, 150), (560, 230)),
        "icon_size": 92,
        "text_size": 13,
        "icon_locations": {
            app.name: (145, 100),
            "Applications": (415, 100),
        },
    },
)
subprocess.run(["hdiutil", "verify", "-quiet", target], check=True)
info = plistlib.loads(
    subprocess.check_output(
        ["hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-plist", target]
    )
)
mount = Path(
    next(ent["mount-point"] for ent in info["system-entities"] if "mount-point" in ent)
)
try:
    if os.readlink(mount / "Applications") != "/Applications":
        raise ValueError("Wrong Applications shortcut")
    verify_app(mount / app.name)
    for item in items:
        subprocess.run(["diff", "-qr", item, mount / item.name], check=True)
    print("Mounted image matches the tested build and Applications shortcut.")
finally:
    subprocess.run(["hdiutil", "detach", mount], check=True)
print(target)
