"""Public frame registry shared by Twenty, the React client and FastAPI."""
import json
from urllib.parse import urlsplit
from pathlib import Path

CONFIG = json.loads(Path(__file__).with_name("workspace.json").read_text(encoding="utf-8"))
BOOK_ORIGIN = CONFIG["bookOrigin"]
TWENTY_ORIGIN = CONFIG["defaultHost"]
BOOK_PORT = urlsplit(BOOK_ORIGIN).port
TWENTY_PORT = urlsplit(TWENTY_ORIGIN).port
SECTIONS = frozenset(frame for frame, p in CONFIG["pages"].items() if not p.get("standaloneOnly"))
