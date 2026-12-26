"""Assemble and locally sign a native launcher with an immutable compressed runtime."""

import hashlib
import os
import plistlib
import shutil
import subprocess
from zipfile import ZipFile
from twenty.workspace_config import CONFIG


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(*args):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)


def check_distribution_modes(archive, executable):
    with ZipFile(archive) as package:
        package.getinfo(executable)
        for item in package.infolist():
            expected = 0o755 if item.is_dir() or item.filename == executable else 0o644
            if (item.external_attr >> 16) & 0o7777 != expected:
                raise ValueError(f"Invalid distribution permissions for {item.filename}")


def package_distribution(folder, archive):
    # The staging directory and local books stay private. Only the signed
    # application and its Start Here document are meant for other Mac users.
    executable = folder / "OwnBook.app/Contents/MacOS/OwnBook"
    for path in (folder, *folder.rglob("*")):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError(f"Unexpected distribution entry {path.name}")
        path.chmod(0o755 if path.is_dir() or path == executable else 0o644)
    run("codesign", "--verify", "--strict", folder / "OwnBook.app")
    run("ditto", "--norsrc", "-c", "-k", "--keepParent", folder, archive)
    run("unzip", "-tq", archive)
    check_distribution_modes(archive, executable.relative_to(folder.parent).as_posix())
    archive.with_suffix(".zip.sha256").write_text(sha(archive) + "  " + archive.name + "\n")


def bundle(stage):
    tree = stage / "payload"
    if (
        (tree / "data").exists()
        or (tree / "data").is_symlink()
        or (tree / "qbo_conversion").exists()
    ):
        raise ValueError("Cannot package a launched runtime or private adapters")
    folder = stage / "OwnBook for Mac"
    app = folder / "OwnBook.app"
    resources = app / "Contents/Resources"
    binary = app / "Contents/MacOS/OwnBook"
    resources.mkdir(parents=True)
    binary.parent.mkdir()
    run(
        "swiftc",
        "-parse-as-library",
        "-target",
        "arm64-apple-macos14.0",
        "-O",
        "macos/Launcher.swift",
        "-o",
        binary,
    )
    icons = stage / "AppIcon.iconset"
    icons.mkdir()
    for size in (16, 32, 128, 256, 512):
        for scale, name in [(1, ""), (2, "@2x")]:
            n = str(size * scale)
            run(
                "sips",
                "-s",
                "format",
                "png",
                "--resampleHeightWidth",
                n,
                n,
                "web/mark.svg",
                "--out",
                icons / f"icon_{size}x{size}{name}.png",
            )
    run("iconutil", "-c", "icns", icons, "-o", resources / "AppIcon.icns")
    (app / "Contents/Info.plist").write_bytes(
        plistlib.dumps(
            dict(
                CFBundleExecutable="OwnBook",
                CFBundleIdentifier="local.ownbook.mac.preview",
                CFBundleName="OwnBook",
                CFBundleIconFile="AppIcon",
                CFBundleShortVersionString="0.1.9",
                CFBundleVersion="10",
                OwnBookSetupURL=CONFIG["support"]["mac"],
                OwnBookReportURL=CONFIG["support"]["report"],
                CFBundlePackageType="APPL",
                LSMinimumSystemVersion="14.0",
                NSHighResolutionCapable=True,
            )
        )
    )
    shutil.copyfile("macos/launch.sh", resources / "launch.sh")
    shutil.copyfile("macos/Start Here.txt", folder / "Start Here.txt")
    from sample import samples

    samples(stage)
    subprocess.run(
        [
            tree / "python/bin/python3.13",
            "-B",
            "-I",
            os.path.abspath("macos/check_sample.py"),
            stage / "Sample import",
        ],
        cwd=tree,
        check=True,
    )
    tar = resources / "runtime.tar.gz"
    subprocess.run(
        ["/usr/bin/tar", "--no-mac-metadata", "-czf", tar, "-C", tree, "."],
        env=dict(os.environ, COPYFILE_DISABLE="1"),
        check=True,
    )
    (resources / "version").write_text(sha(tar))
    run("codesign", "--force", "--sign", "-", app)
    zipfile = stage / "OwnBook-0.1.9-macOS-arm64.zip"
    package_distribution(folder, zipfile)
    print(zipfile, flush=True)
