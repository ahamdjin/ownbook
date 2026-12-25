"""Cache untouched source distributions for the exact Tryton trial versions."""

import hashlib
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEST = HERE.parent / "work/tryton/sources"
DEST.mkdir(mode=0o700, exist_ok=True, parents=True)


def cache(line):
    name, version = line.split("==")
    with urllib.request.urlopen(
        f"https://pypi.org/pypi/{name}/{version}/json", timeout=30
    ) as r:
        (dist,) = [d for d in json.load(r)["urls"] if d["packagetype"] == "sdist"]
    file = dist["filename"]
    assert file == Path(file).name and dist["url"].startswith(
        "https://files.pythonhosted.org/"
    )
    path = DEST / file
    if not path.exists():
        with urllib.request.urlopen(dist["url"], timeout=60) as r:
            data = r.read()
        assert hashlib.sha256(data).hexdigest() == dist["digests"]["sha256"]
        with path.open("xb") as out:
            out.write(data)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest == dist["digests"]["sha256"]
    return f"{digest}  {file}"


if __name__ == "__main__":
    packages = [
        l
        for l in (HERE / "requirements.lock").read_text().splitlines()
        if re.match(r"(trytond|proteus)", l)
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        hashes = list(pool.map(cache, packages))
    manifest = HERE / "sources.sha256"
    contents = "\n".join(hashes) + "\n"
    if manifest.exists():
        assert manifest.read_text() == contents
    else:
        manifest.write_text(contents)
    print(len(hashes), "source distributions verified")
