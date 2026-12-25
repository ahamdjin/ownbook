"""Remove the build machine prefix from the copied managed interpreter."""

import subprocess


def relocate(tree, base):
    def run(*args):
        subprocess.run(args, check=True)

    libpython = tree / "python/lib/libpython3.13.dylib"
    run("install_name_tool", "-id", "@rpath/libpython3.13.dylib", libpython)
    run("codesign", "--force", "--sign", "-", libpython)
    cfg = tree / "python/lib/python3.13/_sysconfigdata__darwin_darwin.py"
    cfg.write_text(cfg.read_text().replace(str(base), "/usr/local"))
