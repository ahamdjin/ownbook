"""Rotate order for three smaller serial passes, each with a fresh database."""

import json
import subprocess
import sys
from pathlib import Path
from statistics import median

prefix = sys.argv[1] if len(sys.argv) > 1 else "repeat"

base = Path(__file__).resolve().parent
engines = ["python-accounting", "django-ledger", "beancount"]
out = {n: [] for n in engines}
digests = set()
for i in range(3):
    for n in engines[i:] + engines[:i]:
        run = prefix + "-" + str(i + 1) + "-" + n
        subprocess.run(["sh", "launch.sh", n, "2000", run], cwd=base, check=True)
        record = json.loads((base / "results" / f"{run}.json").read_text())
        assert record["matched"] == 4000
        digests.add(record["fixture"])
        out[n].append(record["post_s"])
assert len(digests) == 1
summary = {n: dict(post_s=times, median_s=median(times)) for n, times in out.items()}
print(summary)
(base / "results" / (prefix + "s.json")).write_text(
    json.dumps(summary, indent=2) + "\n"
)
