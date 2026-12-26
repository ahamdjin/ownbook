"""Standalone browser entry point. The desktop launcher owns the CRM services."""
import os
from pathlib import Path

os.umask(0o077)
os.environ["OWNBOOK_ENGINE"] = "tryton"
os.environ["OWNBOOK_QBO_EXTRAS"] = "0"
import uvicorn
from app import create_app
from twenty.workspace_config import BOOK_PORT

root = Path(__file__).resolve().parent
uvicorn.run(create_app(root / "data/workspaces", BOOK_PORT, []),
            host="0.0.0.0", port=BOOK_PORT, proxy_headers=False, access_log=False)
