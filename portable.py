"""Portable accounting archives. Verify all files before releasing a download."""

import hashlib
import json
import re
import tempfile
import zipfile
from pathlib import Path

from capture import identity, verified_files
from preservation import offline, supplements
from migration import require
from qbo_migration import PROVIDER


def allowed(name, repo=PROVIDER):
    from connectors import XERO

    if repo == XERO:
        return bool(
            re.fullmatch(r"(?:tenant\.json|latest\.json|[A-Za-z0-9_-]+\.jsonl|files/[a-f0-9]{64}\.bin)", name)
        )
    return supplements.allowed(name) or bool(
        re.fullmatch(
            r"(?:source\.json|[A-Za-z0-9_]+\.jsonl|raw/[0-9]{6,}-[A-Za-z]+\.json|raw/[0-9]{6,}-Entitlements\.xml|files/[a-f0-9]{64}\.(?:bin|pdf))",
            name,
        )
    )


def write_zip(db, key, stream):
    from import_review import review, provider, checked_receipt

    repo = provider(db, key)

    values = []
    link_entries = []
    # Reading copies must never be a prerequisite for rescuing the original
    # files. The inventory and every byte are still checked below.
    try:
        review_data = review(db, key, include_outcomes=False, field_entries=values, link_entries=link_entries)
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        ArithmeticError,
    ):
        review_data = {
            "receipt": {
                "capture": key,
                "originalsOnly": True,
                "verificationWarning": "Could not build the review. Check the original files in capture before relying on this backup.",
            }
        }
    if repo == PROVIDER and not review_data["receipt"].get("originalsOnly"):
        try:
            checked = checked_receipt(db, key)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            # A damaged derived journal must not block recovery of the originals.
            checked = None
            review_data["receipt"]["verificationWarning"] = (
                "The local snapshot could not be rechecked. Reverify after restoring."
            )
        if checked:
            review_data["receipt"]["workspaceVerification"] = checked
    rev = db.execute("SELECT revision FROM captures WHERE id=?", (key,)).fetchone()[0]
    inventory = db.execute(
        "SELECT file,sha256,records FROM artifacts WHERE capture=? ORDER BY file",
        (key,),
    ).fetchall()
    manifest = dict(
        capture=key,
        provider=repo,
        revision=rev,
        inventory=[list(r) for r in inventory],
    )
    with zipfile.ZipFile(
        stream, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True
    ) as bundle:
        bundle.writestr("manifest.json", json.dumps(manifest, indent=2))
        receipt = review_data["receipt"]
        if repo == PROVIDER and not receipt.get("originalsOnly"):
            lists = {
                name
                for name, _, _ in inventory
                if name.endswith(".jsonl") and "/" not in name
            }
            try:
                offline.write(
                    bundle, receipt, values, verified_files(db, key, repo, only=lists), link_entries
                )
            except (
                ValueError,
                TypeError,
                KeyError,
                IndexError,
                AttributeError,
                ArithmeticError,
            ):
                receipt.update(
                    originalsOnly=True,
                    verificationWarning="Reading copies incomplete. Use the originals in capture.",
                )
        if (
            repo == PROVIDER
            and receipt.get("originalsOnly")
            and offline.INDEX not in bundle.namelist()
        ):
            bundle.writestr(
                offline.INDEX,
                offline.html(
                    "Original files only",
                    "<p>"
                    + offline.h(receipt["verificationWarning"])
                    + "</p><code>"
                    + offline.h(key)
                    + "</code>",
                    True,
                ),
            )
        bundle.writestr("receipt.json", json.dumps(receipt, indent=2))
        for name, data in verified_files(db, key, repo):
            require(allowed(name, repo), "Unexpected backup path")
            bundle.writestr("capture/" + name, data)


def import_zip(db, stream, expected):
    """Only accept an archive matching an independently retained capture ID."""
    import connectors as c

    with zipfile.ZipFile(stream) as bundle, tempfile.TemporaryDirectory() as stage:
        require(
            len(bundle.namelist()) == len(set(bundle.namelist())),
            "Duplicate backup member",
        )
        info = json.loads(bundle.read("manifest.json"))
        repo = info["provider"]
        files = info["inventory"]
        require(
            repo in (PROVIDER, c.XERO)
            and info["capture"] == expected
            and identity(repo, info["revision"], files) == expected,
            "Wrong or damaged backup",
        )
        names = {"capture/" + r[0] for r in files}
        require(
            len(names) == len(files)
            and {
                n
                for n in bundle.namelist()
                if not (repo == PROVIDER and offline.generated(n))
            }
            == names | {"manifest.json", "receipt.json"},
            "Unexpected backup inventory",
        )
        for name, sha, _ in files:
            require(allowed(name, repo), "Invalid backup path")
            path = Path(stage) / name
            path.parent.mkdir(exist_ok=True)
            with bundle.open("capture/" + name) as src, path.open("xb") as dst:
                h = hashlib.sha256()
                while block := src.read(1024 * 1024):
                    h.update(block)
                    dst.write(block)
            require(h.hexdigest() == sha, "Damaged backup file " + name)
        if repo == PROVIDER:
            index = Path(stage) / supplements.INDEX
            doc = supplements.validate(index.read_bytes() if index.exists() else None,
                                       files, info["revision"])
            if doc:
                require(all((Path(stage) / r["path"]).stat().st_size == r["bytes"]
                            for r in doc["files"]), "Additional file size mismatch")
        return c.store(
            db, repo, Path(stage), revision=info["revision"], expected=expected
        )
