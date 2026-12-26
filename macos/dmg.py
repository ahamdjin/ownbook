"""Build and check a Finder disk image without modifying the tested app."""

import argparse
import hashlib
import os
import plistlib
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path

import dmgbuild

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("folder", type=Path, help="Tested OwnBook for Mac folder")
parser.add_argument("--output-dir", type=Path, help="Defaults to release beside the tested folder")
args = parser.parse_args()
root = args.folder.resolve(strict=True)
app = root / "OwnBook.app"
version = plistlib.loads((app / "Contents/Info.plist").read_bytes())[
    "CFBundleShortVersionString"
]
output = (args.output_dir or root.parent / "release").resolve()
if output.is_relative_to(root):
    raise SystemExit("Choose an output folder outside the tested folder")
target = output / f"OwnBook-{version}-macOS-arm64.dmg"
checksum = target.with_suffix(".dmg.sha256")
for dest in (target, checksum):
    if dest.exists() or dest.is_symlink():
        raise SystemExit(f"Already exists: {dest}")
guide = root / "Start Here.txt"
if not guide.is_file() or guide.is_symlink():
    raise ValueError("Missing installation guide")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_app(path, expected=None):
    for item in (path, *path.rglob("*")):
        executable = item == path / "Contents/MacOS/OwnBook"
        mode = 0o755 if item.is_dir() or executable else 0o644
        if item.is_symlink() or (item.stat().st_mode & 0o7777) != mode:
            raise ValueError(f"Unexpected link or permissions: {item}")
    subprocess.run(["codesign", "--verify", "--strict", path], check=True)
    resources = path / "Contents/Resources"
    digest = sha256(resources / "runtime.tar.gz")
    if digest != (resources / "version").read_text().strip():
        raise ValueError("Runtime checksum mismatch")
    if expected is not None:
        subprocess.run(["diff", "-qr", expected, path], check=True)
    print(f"Verified signature, modes and runtime {digest}  {path}", flush=True)


def build(image):
    settings = {
        "format": "UDZO",
        "files": [str(app), str(guide)],
        "symlinks": {"Applications": "/Applications"},
        "icon": str(app / "Contents/Resources/AppIcon.icns"),
        "window_rect": ((220, 150), (560, 345)),
        "icon_size": 84,
        "text_size": 13,
        "icon_locations": {
            app.name: (145, 85),
            "Applications": (415, 85),
            guide.name: (280, 235),
        },
    }
    dmgbuild.build_dmg(str(image), "OwnBook", settings=settings)
    subprocess.run(["hdiutil", "verify", "-quiet", image], check=True)
    info = plistlib.loads(
        subprocess.check_output(
            ["hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen", "-plist", image]
        )
    )
    mount = Path(next(ent["mount-point"] for ent in info["system-entities"] if "mount-point" in ent))
    try:
        if os.readlink(mount / "Applications") != "/Applications":
            raise ValueError("Wrong Applications shortcut")
        if (mount / guide.name).read_bytes() != guide.read_bytes():
            raise ValueError("Wrong installation guide")
        verify_app(mount / app.name, app)
        copy = image.parent / app.name
        subprocess.run(["ditto", mount / app.name, copy], check=True)
        verify_app(copy, app)
        print("Verified read-only mount, Applications shortcut, installation guide and copy.")
    finally:
        subprocess.run(["hdiutil", "detach", mount], check=True)


verify_app(app)
output.mkdir(parents=True, exist_ok=True)
with TemporaryDirectory(dir=output) as tmp:
    image = Path(tmp) / target.name
    build(image)
    # Publish only a verified image. Hard links refuse to replace existing files.
    digest = sha256(image)
    receipt = Path(tmp) / checksum.name
    receipt.write_text(f"{digest}  {target.name}\n")
    os.link(image, target)
    os.link(receipt, checksum)
print(digest, target)
