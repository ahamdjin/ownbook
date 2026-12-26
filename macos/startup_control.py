"""Own the launcher command pipe. Only pre-database downloads are interruptible."""
import os
import select
import signal
import subprocess
import sys
import threading


class StopRequested(SystemExit):
    def __init__(self):
        super().__init__(0)


class StartupControl:
    def __init__(self):
        self.stream = None
        self.lock = threading.Lock()
        self.stopped = False
        self.buffer = b""

    def take_stdin(self):
        # Compose and other children can otherwise consume the launcher's Stop.
        # dup is non-inheritable. Give every subprocess an empty stdin by default.
        self.stream = os.dup(0)
        with open(os.devnull, "rb") as empty:
            os.dup2(empty.fileno(), 0)

    def command(self, timeout=0):
        with self.lock:
            if self.stopped:
                raise StopRequested()
            if self.stream is None:
                return None
            if b"\n" not in self.buffer:
                if not select.select([self.stream], [], [], timeout)[0]:
                    return None
                chunk = os.read(self.stream, 4096)
                if not chunk:
                    self.stopped = True
                    raise StopRequested()
                self.buffer += chunk
            if b"\n" in self.buffer:
                line, self.buffer = self.buffer.split(b"\n", 1)
                if line.strip() == b"open":
                    return "open"
                self.stopped = True
                raise StopRequested()
            return None

    def checkpoint(self):
        # The UI only requests Open once Ready has been emitted.
        while self.command() == "open":
            pass

    def download(self, *args):
        self.checkpoint()
        with subprocess.Popen(args, stdin=subprocess.DEVNULL, start_new_session=True) as child:
            try:
                while child.poll() is None:
                    self.checkpoint()
                    try:
                        child.wait(timeout=0.15)
                    except subprocess.TimeoutExpired:
                        continue
            except StopRequested:
                # Only our own foreground download group, never the Docker
                # daemon, a running VM, Compose or a database migration.
                for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
                    if child.poll() is not None:
                        break
                    try:
                        os.killpg(child.pid, sig)
                        child.wait(timeout=2)
                        break
                    except ProcessLookupError:
                        break
                    except subprocess.TimeoutExpired:
                        continue
                raise
            self.checkpoint()
            if child.returncode:
                raise subprocess.CalledProcessError(child.returncode, args)


if __name__ == "__main__":
    control = StartupControl()
    if sys.argv[1] != "--check":
        control.take_stdin()
    try:
        control.download(*sys.argv[2:])
    except StopRequested:
        sys.exit(125)
    except subprocess.CalledProcessError:
        sys.exit(1)
