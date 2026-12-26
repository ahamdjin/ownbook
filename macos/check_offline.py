"""Exercise the packaged launch script with a private HOME and simulated Docker outage."""
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def check(app, home):
    resources = app / "Contents/Resources"
    bins = home / ".local/bin"
    bins.mkdir(parents=True)
    stub = bins / "docker"
    stub.write_text("""#!/bin/bash
case "$*" in
  'context inspect colima-ownbook-mac') exit 1;;
  'context inspect desktop-linux') exit 0;;
  'context inspect desktop-linux --format '*) echo unix:///isolated-test.sock;;
  *'image inspect'*) exit 1;;
  *'pull '*)
    touch "$HOME/pull.$$"
    for i in {1..60}; do
      jobs=("$HOME"/pull.*)
      if [[ ${#jobs[@]} == 3 ]]; then touch "$HOME/concurrent"; break; fi
      sleep .05
    done
    exit 1;;
  *) exit 0;;
esac
""")
    stub.chmod(0o700)
    # Only the temporary script sees test tools and simulated Desktop.
    launch = home / "launch.sh"
    src = (resources / "launch.sh").read_text()
    src = src.replace("/Applications/Docker.app ", '"$HOME/Mock/Docker.app" ')
    src = src.replace("/usr/bin/open", '"$HOME/.local/bin/open"')
    src = src.replace('$root/tools/bin:', '$HOME/.local/bin:$root/tools/bin:')
    src = src.replace('sleep 2', 'sleep .01')
    launch.write_text(src)
    for name in ("runtime.tar.gz", "version"):
        (home / name).symlink_to(resources / name)
    desktop = home / "Applications/Docker.app"
    desktop.mkdir(parents=True)
    sock = home / ".docker/run/docker.sock"
    sock.parent.mkdir(parents=True)
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(sock))
    opener = bins / "open"
    opener.write_text('#!/bin/bash\ntouch "$HOME/opened"\n')
    opener.chmod(0o700)
    stub.write_text(stub.read_text().replace('case "$*" in', """case "$*" in
  --host*) test -f "$HOME/opened"; exit $?;;"""))
    start = time.monotonic()
    result = subprocess.run(
        ["/bin/bash", launch, "--check"],
        env={"HOME": str(home), "TMPDIR": "/tmp"},
        capture_output=True, text=True, timeout=90,
    )
    elapsed = time.monotonic() - start
    assert result.returncode != 0, result.stdout
    assert result.stdout.count("ERROR ") == 1 and "ERROR Download failed" in result.stdout, result.stdout
    assert (home / "concurrent").exists(), "First-run downloads were serialized"
    print(f"PASS fresh unpack and concurrent download failure in {elapsed:.2f}s")
    marker = home / "Library/Application Support/OwnBook Mac/data/docker-context"
    assert marker.read_text() == "desktop-linux" and (home / "opened").exists()
    print("PASS installed Desktop opened before launch")
    opener.write_text("#!/bin/bash\nexit 1\n")
    stub.write_text(stub.read_text().replace("pull.", "retry."))
    result = subprocess.run(
        ["/bin/bash", launch, "--check"],
        env={"HOME": str(home), "TMPDIR": "/tmp"},
        capture_output=True, text=True, timeout=20,
    )
    assert "ERROR Download failed" in result.stdout and result.stdout.count("ERROR ") == 1
    assert "Unpacking OwnBook" not in result.stdout
    print("PASS running Desktop reused after offline failure")
    # Use the same stdin pipe as Swift. Only the throwaway Docker client
    # sleeps. All three callers must notice one Stop and reap their clients.
    stub.write_text("""#!/bin/bash
case "$*" in
  *'image inspect'*) exit 1;;
  *'pull '*) touch "$HOME/active.$$"; exec sleep 30;;
  *) exit 0;;
esac
""")
    with subprocess.Popen(
        ["/bin/bash", launch], env={"HOME": str(home), "TMPDIR": "/tmp"},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as process:
        for _ in range(160):
            active = list(home.glob("active.*"))
            if len(active) == 3 or process.poll() is not None:
                break
            time.sleep(0.05)
        started = time.monotonic()
        stdout, _ = process.communicate("stop\n", timeout=8)
        assert len(active) == 3 and process.returncode == 0, stdout
        assert "Ready" not in stdout and "ERROR " not in stdout
        for pid in active:
            try:
                os.kill(int(pid.suffix[1:]), 0)
            except ProcessLookupError:
                continue
            raise AssertionError("Unreaped download client")
        print(f"PASS Stop reaped three downloads in {time.monotonic()-started:.2f}s")
    server.close()
    desktop.rename(home / "unavailable")
    stub.write_text("#!/bin/bash\nexit 1\n")
    for value, message in [("desktop-linux", "Your books use Docker Desktop"),
                           ("unknown", "Unknown saved environment"),
                           ("colima-ownbook-mac", "local environment is missing")]:
        marker.write_text(value)
        (marker.parent / "primary-book").write_text("test")
        result = subprocess.run(["/bin/bash", launch, "--check"],
            env={"HOME": str(home)}, capture_output=True, text=True, timeout=10)
        assert result.returncode and message in result.stdout, result.stdout
        assert marker.read_text() == value
    print("PASS saved environment protected from silent switching")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ownbook-offline-") as directory:
        check(Path(sys.argv[1]).resolve(strict=True), Path(directory))
