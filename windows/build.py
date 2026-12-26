"""Cross-compile the Windows launcher with the shared release's portable files only."""
from pathlib import Path
import ast
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import tarfile
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
os.chdir(root)
win = root / "windows"
sys.path.insert(0, str(root))
from desktop.payload import stage_application, stage_dependencies
from macos.verify_stage import verify_stage
from twenty.workspace_config import CONFIG

out = root / "output/windows"
out.mkdir(exist_ok=True, parents=True)
stage = Path(tempfile.mkdtemp(prefix="build-", dir=out))
print(stage, flush=True)
src = stage / "payload"
stage_application(src)
stage_dependencies(src)
verify_stage(src)
files = {}
for path in src.rglob("*"):
    name = path.relative_to(src).as_posix()
    if name.split("/")[0] in {"tools","engine","python","notices"} or name.startswith("twenty/node_modules/"):
        continue
    if path.is_dir():
        continue
    assert not path.is_symlink(), name
    assert path.suffix not in {".dylib",".so",".node",".sqlite",".pem",".key",".token",".env",".pyc"}
    assert path.name not in {".npmrc",".env","twenty-login.txt"}
    data = path.read_bytes()
    assert str(Path.home()).encode() not in data and data[:4] not in (b"\xcf\xfa\xed\xfe", b"\x7fELF"), name
    files[name] = data
for name in ("application.lock","engine.lock"):
    files[name] = (win/name).read_bytes()

def patch(name, old, new):
    assert files[name].count(old.encode()) == 1, (name,old)
    files[name] = files[name].replace(old.encode(), new.encode())

patch("first_run.py",'context not in ("desktop-linux", "colima-ownbook-mac", "colima-ledgerarchive-mac")','context != "default"')
patch("first_run.py",'run("/usr/bin/open", url)','print("OPEN " + url, flush=True)')
patch("first_run.py","Mac beta","Windows preview")
patch("twenty/launch.py","Mac launcher","Windows launcher")
patch("twenty/launch.py",'subprocess.run(["/usr/bin/open", url], check=True)','print("OPEN " + url, flush=True)')
# The Linux wheel is checked by its lockfile hash. Source pins remain independently verified.
pins = json.loads(files["sources.json"])
for _, manifest in pins.values():
    for name, expected in manifest.items():
        assert hashlib.sha256(files[name]).hexdigest() == expected
patch("verify_sources.py",'    if repo == "upstream/beancount":\n        folders.append(ROOT / "python/lib/python3.13/site-packages/beancount")\n',"")
files["verify_sources.py"] = files["verify_sources.py"].replace(b"Mac build", b"Windows build")
# Never substitute an unencrypted secret backend on Windows.
d = files["delivery.py"]
start = d.index(b"    # Force the native backend.")
end = d.index(b"\n\ndef ", start)
files["delivery.py"] = d[:start] + b'    raise ValueError("Saving Gmail and Stripe credentials is unavailable in this Windows preview.")\n' + d[end:]
for name, content in files.items():
    if name.endswith(".py"):
        ast.parse(content, filename=name)
    if name in ("twenty/compose","twenty/cli","tryton_engine/start.sh"):
        subprocess.run(["bash","-n"],input=content,check=True)
for name in ("provision.sh","start.sh","main.go"):
    shutil.copyfile(win/name,stage/name)
    if name.endswith(".sh"):
        subprocess.run(["bash","-n",stage/name],check=True)
payload=stage/"payload.tar.gz"
with tarfile.open(payload,"w:gz") as tar:
    for name, content in sorted(files.items()):
        meta=tarfile.TarInfo(name)
        meta.size=len(content)
        meta.mode=0o755 if name in ("twenty/cli","twenty/compose","tryton_engine/start.sh") else 0o644
        tar.addfile(meta,io.BytesIO(content))
exe=stage/"OwnBook-0.1.9-Windows-x64.exe"
env=dict(os.environ, GOOS="windows", GOARCH="amd64", CGO_ENABLED="0", GOTOOLCHAIN="local", GOCACHE=str(out/"cache"))
subprocess.run([out/"go/bin/go","build","-trimpath","-buildvcs=false",f"-ldflags=-s -w -X main.setupURL={CONFIG['support']['windows']} -X main.reportURL={CONFIG['support']['report']}","-o",exe,"main.go"],cwd=stage,env=env,check=True)
binary=exe.read_bytes()
pe=struct.unpack_from("<I",binary,60)[0]
assert binary[:2]==b"MZ" and binary[pe:pe+6]==b"PE\0\0\x64\x86"
assert struct.unpack_from("<H",binary,pe+24)[0]==0x20b
assert payload.read_bytes() in binary
for key in ("windows", "report"):
    assert CONFIG["support"][key].encode() in binary
assert str(Path.home()).encode() not in binary
with tarfile.open(payload) as tar:
    assert set(tar.getnames())==set(files)
    for entry in tar:
        assert entry.isfile() and tar.extractfile(entry).read()==files[entry.name]
print(len(files),"verified payload files",hashlib.sha256(binary).hexdigest(),exe)
