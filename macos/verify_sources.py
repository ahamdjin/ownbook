"""Portable integrity check for the Git-free Mac build."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def verify(repo, pin):
    revision, expected = json.loads((ROOT / "sources.json").read_text())[repo]
    folders = [ROOT / repo]
    if repo == "upstream/beancount":
        folders.append(ROOT / "python/lib/python3.13/site-packages/beancount")
    actual = {}
    for folder in folders:
        for path in folder.rglob("*"):
            if path.is_file() and path.suffix != ".pyc":
                with path.open("rb") as f:
                    actual[str(path.relative_to(ROOT))] = hashlib.file_digest(
                        f, "sha256"
                    ).hexdigest()
    if pin != revision or actual != expected:
        raise ValueError(
            "The installed connector files do not match the Mac build. Reinstall OwnBook."
        )
