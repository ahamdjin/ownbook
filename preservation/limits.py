"""Shared policy for original files, request envelopes and restored inventories."""
import json
from pathlib import Path

_POLICY = json.loads(Path(__file__).with_name("import_limits.json").read_bytes())
BATCH_FILES = _POLICY["files"]
BATCH_BYTES = _POLICY["mib"] * 1024**2
# Base64 plus padding, escaped file names and metadata.
REQUEST_BYTES = 4 * ((BATCH_BYTES + 2) // 3) + 2 * 1024**2
LIMIT_MESSAGE = f"Choose up to {BATCH_FILES} files totaling {_POLICY['mib']} MiB."
