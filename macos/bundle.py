"""Assemble and locally sign a native launcher with an immutable compressed runtime."""

import hashlib
import os
import plistlib
import shutil
import subprocess


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(*args):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)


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
                CFBundleShortVersionString="0.1.4",
                CFBundleVersion="5",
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
    run("codesign", "--verify", "--strict", app)
    zipfile = stage / "OwnBook-0.1.4-macOS-arm64.zip"
    run("ditto", "--norsrc", "-c", "-k", "--keepParent", folder, zipfile)
    run("unzip", "-tq", zipfile)
    zipfile.with_suffix(".zip.sha256").write_text(
        sha(zipfile) + "  " + zipfile.name + "\n"
    )
    print(zipfile, flush=True)
