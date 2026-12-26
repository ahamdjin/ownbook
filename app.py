"""Local-only OwnBook server. Serves standalone books and local Twenty workspace views."""

import hashlib
import tempfile
import workspace
from twenty.workspace_config import BOOK_PORT, SECTIONS, TWENTY_ORIGIN
import argparse
import json
import logging
import os
import re
import threading
import uuid
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    Response,
    RedirectResponse,
    StreamingResponse,
)
from starlette.background import BackgroundTask
from contextlib import closing
import archive
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError

import accounting_api
import crm
import delivery
import import_review
import company_sources
import credit_groups
import invoicing
import ledger_views
import invoice_requests
from operations import book, check, initialize, mutate, require, snapshot

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"


def create_app(folder, port, archives, *, registry=None):
    @asynccontextmanager
    async def lifespan(_app):
        stop = threading.Event()
        jobs = threading.Thread(
            target=delivery.worker, args=(folder, port, stop), daemon=True
        )
        jobs.start()
        if integrated:
            threading.Thread(
                target=invoice_requests.worker, args=(registry, stop), daemon=True
            ).start()
        try:
            yield
        finally:
            stop.set()

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)
    folder.mkdir(exist_ok=True, parents=True)

    integrated = (
        folder.resolve() == (ROOT / "data/workspaces").resolve()
        and port == BOOK_PORT
        and (ROOT / "data/twenty.env").is_file()
    )
    publish = (
        folder.resolve() == (ROOT / "data/workspaces").resolve()
        and port == BOOK_PORT
        and ledger_views.KEY.exists()
    )

    def after_save(key, result):
        if publish:
            try:
                ledger_views.sync(path(key))
            except Exception:
                logging.getLogger(__name__).warning("OwnBook views pending for %s", key)
                result["warning"] = (
                    "Saved to the ledger. Lists may be out of date. "
                    "Use Settings → Book details → Refresh views. Do not save again."
                )
        return result

    def books():
        listing = []
        for f in sorted(
            folder.glob("*.sqlite"), key=lambda p: p.stat().st_mtime, reverse=True
        ):
            if not re.fullmatch("[0-9a-f]{32}", f.stem):
                continue
            with book.readonly(f) as db:
                name, sample, source, version = db.execute(
                    "SELECT name,sample,source,version FROM company"
                ).fetchone()
                binding = company_sources.read(db) if source else None
            row = {"id": f.stem, "name": name, "sample": sample, "version": version,
                   "_snapshot": source, "_binding": binding}
            if integrated:
                row["origin"] = registry.origin(f.stem)
            listing.append(row)
        return listing

    creating = threading.Lock()

    def has_book():
        return any(re.fullmatch("[0-9a-f]{32}", p.stem) for p in folder.glob("*.sqlite"))

    def ensure_default_book():
        # Provisioning another company can take minutes. Existing books can
        # serve their pages immediately. Serialize only the first creation.
        if has_book():
            return
        with creating:
            if not has_book():
                initialize(folder, "Northstar Studio", True)

    # Twenty needs its primary book on startup. The standalone archive
    # and import API must work with zero books.
    if integrated:
        ensure_default_book()

    if registry is None:
        registry = workspace.Registry(folder, integrated)
    else:
        require(
            registry.folder.resolve() == folder.resolve(),
            "Mismatched workspace registry",
        )
        integrated = registry.enabled
        publish = integrated

    def path(key):
        require(re.fullmatch("[0-9a-f]{32}", key), "Unknown book")
        return folder / (key + ".sqlite")

    backup_folder = folder / "imports"
    backup_file = backup_folder / "archive.sqlite"
    archives = list(archives)
    if not any(f.resolve() == backup_file.resolve() for f, _ in archives):
        archives.append((backup_file, None))
    backup_lock = threading.Lock()
    active_run = None

    def started_capture(run_id):
        nonlocal active_run
        active_run = run_id

    @app.get("/api/books/imports/progress")
    def import_progress():
        # Read only committed checkpoint counts for the active request. Older
        # interrupted runs are deliberately excluded, even for the same period.
        run_id = active_run
        if not run_id:
            return {"running": False}
        with book.readonly(backup_file) as db:
            row = db.execute(
                "SELECT responses, ready, saved FROM qbo_progress WHERE id=?", (run_id,)
            ).fetchone()
        responses, ready, saved = row or (0, 0, 0)
        return dict(running=True, responses=responses, recordsFinished=bool(ready), savedFiles=saved)

    def sources():
        entries = {}
        for j, (file, mapping) in enumerate(archives):
            if not file.is_file():
                continue
            with book.readonly(file) as db:
                if not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='results'"
                ).fetchone():
                    continue
                approved = None
                if file.resolve() == backup_file.resolve():
                    approved = set()
                    if db.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='workspace_checks'"
                    ).fetchone():
                        approved = {
                            row[0]
                            for row in db.execute(
                                "SELECT snapshot FROM workspace_checks WHERE version=1"
                            )
                        }
                for key, controls in db.execute(
                    "SELECT s.id,s.controls FROM sources s JOIN results r ON s.id=r.id WHERE r.error IS NULL"
                ):
                    c = json.loads(controls)
                    if approved is not None and ("qbo" in c or "xero" in c) and key not in approved:
                        continue
                    roles = c.get("qbo", c.get("xero", {})).get("roles") or mapping
                    if roles and set(roles) == set(c["movement"]):
                        c["_company_key"] = company_sources.identity(db, c)
                        entries[f"{j}-{key}"] = (file, key, roles, c)
        return entries

    @app.middleware("http")
    async def local(req: Request, next_call):
        host = req.headers.get("host")
        integration = req.url.path.startswith(accounting_api.BASE + "/")
        upload = bool(
            re.fullmatch(
                r"/api/(?:books|v1)/imports/restore/[a-f0-9]{64}", req.url.path
            )
        )
        content_type = "application/zip" if upload else "application/json"
        if req.method == "POST" and ("/imports/supplements/" in req.url.path or req.url.path.endswith(("/imports/quickbooks-files","/imports/xero-files"))):
            from preservation.limits import REQUEST_BYTES, LIMIT_MESSAGE
            length = req.headers.get("content-length", "")
            if not length.isdecimal() or len(length) > 9 or int(length) > REQUEST_BYTES:
                return JSONResponse({"error": LIMIT_MESSAGE}, 413)
        if integration:
            if (
                host != f"127.0.0.1:{port}"
                or req.headers.get("origin")
                or req.headers.get("sec-fetch-site")
            ):
                return JSONResponse({"error": "Local integration clients only"}, 403)
            code = accounting_api.authorize(folder, req)
            if code != 200:
                return JSONResponse(
                    {"error": "Invalid key or insufficient scope"}, code
                )
            if (
                req.method == "POST"
                and req.headers.get("content-type", "").partition(";")[0]
                != content_type
            ):
                return JSONResponse({"error": "Expected " + content_type}, 415)
        embedded = req.url.path in {"/twenty/" + section for section in SECTIONS}
        ref = req.headers.get("referer", "").split("/", 3)
        parent = "/".join(ref[:3]) if len(ref) >= 4 else ""
        if (
            host == f"127.0.0.1:{port}"
            and req.method == "GET"
            and req.url.path.startswith("/open/")
            and req.headers.get("sec-fetch-dest") == "document"
            and registry.allowed(parent)
        ):
            target = registry.redeem(req.url.path[6:])
            if target:
                return RedirectResponse(
                    target,
                    status_code=303,
                    headers={
                        "Cache-Control": "no-store",
                        "Referrer-Policy": "no-referrer",
                    },
                )
            return JSONResponse({"error": "Workspace link expired. Switch again."}, 403)
        frame_load = (
            embedded
            and req.method == "GET"
            and req.headers.get("sec-fetch-site") == "same-site"
            and req.headers.get("sec-fetch-dest") == "iframe"
            and registry.allowed(parent)
        )
        if (
            host != f"127.0.0.1:{port}"
            or (
                not frame_load
                and req.headers.get("sec-fetch-site", "none")
                not in ("same-origin", "none")
            )
            or (
                not integration
                and req.method != "GET"
                and (
                    req.headers.get("origin") != "http://" + host
                    or req.headers.get("x-ledger") != "local"
                    or req.headers.get("content-type") != content_type
                )
            )
        ):
            return JSONResponse({"error": "Local requests only"}, 403)
        try:
            match = re.match(r"^/api/(?:v1/)?books/([0-9a-f]{32})(?:/|$)", req.url.path)
            bound = registry.business(match[1]) if match else None
            token = workspace.active.set(bound)
            try:
                response = await next_call(req)
            finally:
                workspace.active.reset(token)
        except Exception as exc:
            if isinstance(exc, ValueError):
                msg = str(exc)[:250]
            elif isinstance(exc, IntegrityError):
                msg = "Duplicate name or conflicting record"
            elif isinstance(exc, (KeyError, TypeError, StopIteration)):
                msg = "Select valid records and complete all required fields."
            elif type(exc).__module__.startswith("python_accounting"):
                msg = str(exc)[:250]
            else:
                logging.getLogger(__name__).exception("Local request failed")
                return JSONResponse(
                    {
                        "error": "Unable to process this request. Check the local server log."
                    },
                    500,
                )
            return JSONResponse({"error": msg}, 400)
        response.headers["Cache-Control"] = "no-store"
        ancestors = (parent if frame_load else TWENTY_ORIGIN) if embedded else "'none'"
        response.headers["Content-Security-Policy"] = (
            f"default-src 'self'; frame-ancestors {ancestors}; object-src 'none'; img-src 'self' data:; base-uri 'none'; style-src 'self' 'unsafe-inline'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/backups")
    def backup_home():
        return FileResponse(WEB / "index.html")

    @app.get("/")
    def index():
        ensure_default_book()
        return FileResponse(WEB / "index.html")

    @app.get("/twenty/{section}")
    def section_view(section: str):
        if section not in SECTIONS:
            return JSONResponse({"error": "Unknown accounting section"}, 404)
        ensure_default_book()
        return FileResponse(WEB / "index.html")

    @app.websocket("/workspace-tab")
    async def workspace_tab(socket: WebSocket):
        # Only a secondary host needs protection from capacity management.
        origin = socket.headers.get("origin", "")
        if (socket.headers.get("host") != f"127.0.0.1:{port}"
                or origin == TWENTY_ORIGIN or not registry.allowed(origin)):
            await socket.close()
            return
        with registry.tab(origin, socket.query_params.get("arrival")) as token:
            try:
                await socket.accept()
                await socket.send_text(token)
                await socket.receive_text()  # A host holds the connection until pagehide.
            except WebSocketDisconnect:
                pass

    @app.get("/api/books")
    def listing():
        candidates = sources()
        rows = books()
        index = company_sources.WorkspaceIndex(rows, candidates)
        return {
            "books": [{k: v for k,v in row.items() if not k.startswith("_")} for row in rows],
            "sources": [
                {
                    "id": i,
                    "name": c["company"],
                    "snapshot": _snapshot,
                    "workspaces": index.matches(_snapshot),
                    "count": c["transactions"],
                    "through": c["through"],
                    "demo": "qbo-demo" in f.parts
                    or c.get("qbo", {}).get("sample", False),
                    "kind": "QBO" if "qbo" in c else "Xero" if "xero" in c else "CSV",
                }
                for i, (f, _snapshot, _, c) in candidates.items()
            ],
        }

    @app.post("/api/books")
    def create(p: dict):
        if not creating.acquire(blocking=False):
            raise ValueError("A workspace is already being created. Please wait.")
        try:
            # Admit before building the book and release only after the
            # initial native projection. Browser and versioned API share this.
            with registry.switching(tab=p.get("workspaceTab")):
                return create_workspace(p)
        finally:
            creating.release()

    def create_workspace(p):
        name = str(p.get("name") or "").strip()
        require(name and len(name) <= 50, "Enter a workspace name up to 50 characters")
        current = books()
        source = None
        if p.get("source") not in (None, ""):
            require(isinstance(p["source"], str), "Choose a verified backup from Import data.")
            candidates = sources()
            source = candidates.get(p["source"])
            require(source, "Choose a verified backup from Import data.")
            company_sources.WorkspaceIndex(current, candidates).check(source[1], p.get("copyOf"))
        else:
            require(p.get("copyOf") is None, "Choose a verified backup before copying.")
        require(
            all(x["name"].casefold() != name.casefold() for x in current),
            "A workspace with that name already exists",
        )
        p = dict(p, name=name)
        if not integrated:
            return {"id": build(p, folder, source)}
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            # Staging SQLite alone does not stage Tryton. A permanent database
            # must only be created once the new workspace can accept the book.
            workspace_id = uuid.uuid4()
            key = workspace_id.hex

            def finish_book(business):
                workspace.private(business.root / "workflow-setup.pending", key)
                build(p, Path(tmp), source, workspace_id=workspace_id)

            business = registry.provision(key, name, before_ready=finish_book)
            os.link(Path(tmp) / (key + ".sqlite"), path(key))
        token = workspace.active.set(business)
        try:
            return after_save(key, {"id": key, "origin": business.origin})
        finally:
            workspace.active.reset(token)

    @app.post("/api/books/{key}/open")
    def switch_workspace(key: str, p: dict | None = None):
        require(path(key).is_file(), "Unknown workspace")
        ticket = registry.open(key, lambda: after_save(key, {}), tab=(p or {}).get("workspaceTab"))
        return {"ticket": ticket}

    def build(p, destination, source, *, workspace_id=None):
        if source:
            f, key, roles, controls = source
            with book.readonly(f) as db:
                created = initialize(
                    destination,
                    p["name"],
                    sample="qbo-demo" in f.parts
                    or controls.get("qbo", {}).get("sample", False),
                    source=(db, key, roles),
                    workspace_id=workspace_id,
                )
        else:
            created = initialize(destination, p["name"], workspace_id=workspace_id)
        return created

    @app.get("/api/books/{key}/crm/fields")
    @app.get("/api/books/crm/fields")
    def directory_fields():
        return crm.field_catalog() if workspace.target(crm.KEY)[1].exists() else []

    @app.get("/api/books/{key}/fields/{kind}/{uid}")
    def directory_values(key: str, kind: str, uid: str):
        from operations import transaction, cf

        with transaction(path(key), False) as (conn, _):
            definitions = cf.definitions(conn)
        return crm.field_values(kind, uid, definitions)

    @app.get("/api/books/{key}/crm/{kind}/{uid}/opportunities")
    def related_opportunities(key: str, kind: str, uid: str):
        return list(crm.deals(customer=(kind, uid)))

    @app.get("/api/books/{key}/crm/opportunities/{uid}")
    def opportunity(key: str, uid: str):
        return crm.opportunity(uid)

    @app.get("/api/books/{key}/crm/{kind}")
    @app.get("/api/books/crm/{kind}")
    def crm_records(kind: str, cursor: str | None = None):
        from crm import lookup

        return lookup(kind, cursor)

    def captures():
        for index, (file, _) in enumerate(archives):
            if file.is_file():
                with book.readonly(file) as db:
                    for cid, captured in import_review.captures(db):
                        yield f"{index}-{cid}", file, cid, captured

    def qbo_environment():
        import qbo_backup
        env = os.getenv("OWNBOOK_QBO_ENVIRONMENT", os.getenv("LEDGERARCHIVE_QBO_ENVIRONMENT", "sandbox"))
        require(env in ("sandbox", "production"), "Unknown QuickBooks environment")
        require(env == "sandbox" or qbo_backup._sandbox is None,
                "Production needs separate production credentials.")
        return env

    @app.get("/api/books/imports/connection")
    def connection():
        from qbo_backup import configured

        realm = os.getenv("QBO_REALM_ID", "")
        ready = bool(configured() and re.fullmatch("[0-9]+", realm))
        return dict(
            environment=qbo_environment(),
            ready=ready,
            companyHint=realm[-4:] if ready and len(realm) > 4 else None,
        )

    @app.get("/api/books/imports/interrupted")
    def interrupted():
        from qbo_recovery import pending

        if not backup_file.is_file() or backup_lock.locked():
            return []
        with book.readonly(backup_file) as db:
            return pending(db)

    def resume_local(run=None, token=None):
        from qbo_recovery import recover, retry_files

        require(backup_file.is_file(), "No local backups")
        require(backup_lock.acquire(False), "A backup is in progress")
        try:
            with closing(archive.connect(backup_file)) as db:
                if run is not None:
                    key, meta = recover(db, run)
                else:
                    require(qbo_environment()=="sandbox" and connection()["ready"], "Connect the local Intuit sandbox")
                    realm = os.environ["QBO_REALM_ID"]
                    parent = next(
                        (
                            cid
                            for t, f, cid, _ in captures()
                            if t == token and f == backup_file
                        ),
                        None,
                    )
                    require(parent, "Unknown local archive")
                    key, meta = retry_files(
                        db, parent, realm, backup_folder / f"sandbox-{realm}.token"
                    )
            return dict(
                id=next(
                    t for t, f, cid, _ in captures() if f == backup_file and cid == key
                ),
                capture=key,
                blocked=meta["blocked"],
                documents=meta["documents"],
                incompleteRecords=bool(meta.get("incompleteRecords")),
            )
        finally:
            backup_lock.release()

    @app.post("/api/books/imports/recover/{run}")
    def recover_import(run: str, p: dict):
        return resume_local(run=run)

    @app.post("/api/books/imports/retry-files/{token}")
    def retry_import(token: str, p: dict):
        return resume_local(token=token)

    @app.get("/api/books/imports/xero-connection")
    def xero_connection():
        from xero_files.connection import configured
        ready = configured()
        return {"ready":ready, "tenantId":(os.getenv("OWNBOOK_XERO_TENANT") or os.environ["LEDGERARCHIVE_XERO_TENANT"]) if ready else None}

    @app.post("/api/books/imports/xero-backup")
    def xero_backup(p: dict):
        from xero_files.connection import save_connected
        return save_capture(p,save_connected)

    @app.post("/api/books/imports/revise")
    def revise_import(p: dict):
        from preservation.mapping import revise
        return save_capture(p, revise)

    @app.post("/api/books/imports/xero-files")
    def xero_files(p: dict):
        from xero_files import save
        return save_capture(p,save)

    @app.post("/api/books/imports/quickbooks-files")
    def file_import(p: dict):
        from qbo_files import save
        return save_capture(p,save)

    def save_capture(p,save):
        require(backup_lock.acquire(False), "Another import is running")
        try:
            backup_folder.mkdir(mode=0o700, exist_ok=True)
            with closing(archive.connect(backup_file)) as db:
                key, review = save(db,p)
            return dict(id=next(t for t,f,cid,_ in captures() if f==backup_file and cid==key),
                        capture=key, fileReview=review)
        finally:
            backup_lock.release()

    @app.post("/api/books/imports/backup")
    def run_backup(p: dict):
        import qbo_backup

        require(
            connection()["ready"],
            "Configure QuickBooks credentials and authorize the company before connecting",
        )
        environment = qbo_environment()
        if environment == "production":
            require(p.get("environment") == environment, "Confirm the production company before reading.")
        require(backup_lock.acquire(False), "A QuickBooks backup is already running")
        try:
            backup_folder.mkdir(mode=0o700, exist_ok=True)
            realm = os.environ["QBO_REALM_ID"]
            with closing(archive.connect(backup_file)) as db:
                key, meta = qbo_backup.backup(
                    db,
                    realm,
                    environment,
                    p["from"],
                    p["through"],
                    backup_folder / f"{environment}-{realm}.token",
                    on_start=started_capture,
                )
                return dict(
                    id=next(
                        t
                        for t, f, cid, _ in captures()
                        if f == backup_file and cid == key
                    ),
                    capture=key,
                    blocked=meta["blocked"],
                )
        finally:
            started_capture(None)
            backup_lock.release()

    @app.post("/api/books/imports/verify/{token}")
    def verify_import(token: str, p: dict):
        for current, file, cid, _ in captures():
            if current == token:
                require(
                    file == backup_file,
                    "Only locally captured backups can be converted here",
                )
                with (
                    closing(archive.connect(file)) as db,
                    tempfile.TemporaryDirectory(dir=backup_folder) as d,
                ):
                    require(backup_lock.acquire(False), "Another backup is in progress")
                    try:
                        return import_review.verify_workspace(db, cid, Path(d))
                    finally:
                        backup_lock.release()
        raise ValueError("Unknown archive")

    @app.post("/api/books/imports/restore/{expected}")
    async def restore_backup(expected: str, request: Request):
        from starlette.concurrency import run_in_threadpool
        from zipfile import BadZipFile
        from portable import import_zip

        require(re.fullmatch("[a-f0-9]{64}", expected), "Enter the saved capture ID")
        require(backup_lock.acquire(False), "Another backup is in progress")
        try:
            backup_folder.mkdir(mode=0o700, exist_ok=True)
            with tempfile.TemporaryFile() as stream:
                async for block in request.stream():
                    if block:
                        await run_in_threadpool(stream.write, block)
                stream.seek(0)

                def restore_local():
                    with closing(archive.connect(backup_file)) as db:
                        key = import_zip(db, stream, expected)
                    return dict(
                        id=next(
                            t
                            for t, f, cid, _ in captures()
                            if f == backup_file and cid == key
                        ),
                        capture=key,
                    )

                return await run_in_threadpool(restore_local)
        except (
            BadZipFile,
            KeyError,
            RuntimeError,
            UnicodeDecodeError,
            TypeError,
        ) as exc:
            raise ValueError("Invalid or damaged OwnBook ZIP") from exc
        finally:
            backup_lock.release()

    @app.post("/api/books/imports/supplements/{token}")
    def add_exports(token: str, p: dict):
        from preservation import supplements

        for current, file, cid, _ in captures():
            if current != token:
                continue
            require(file == backup_file, "Choose a local QuickBooks backup")
            require(backup_lock.acquire(False), "Another backup is in progress")
            try:
                with closing(archive.connect(file)) as db:
                    key, added = supplements.add(db, cid, p)
                return dict(id=current.split("-")[0] + "-" + key, capture=key, added=added)
            finally:
                backup_lock.release()
        raise ValueError("Unknown archive")

    @app.get("/api/books/imports/supplements/{token}/{position}")
    def export_file(token: str, position: int):
        from preservation import supplements

        for current, file, cid, _ in captures():
            if current == token:
                with book.readonly(file) as db:
                    body, headers = supplements.download(db, cid, position)
                return Response(body, media_type="application/octet-stream", headers=headers)
        raise ValueError("Unknown archive")

    @app.get("/api/books/imports/reconciliation/{token}")
    def reconciliation(token: str):
        from preservation.reconciliation import ledger
        for current, file, cid, _ in captures():
            if current == token:
                with book.readonly(file) as db:
                    rows = ledger(db, cid, import_review.provider(db,cid))
                return StreamingResponse(rows, media_type="application/json", headers={
                    "Content-Disposition": 'attachment; filename="OwnBook-reconciliation.json"',
                    "Cache-Control": "no-store",
                })
        raise ValueError("Unknown archive")

    @app.get("/api/books/imports/report-fields/{token}/{index}")
    def report_fields(token: str, index: int, page: int = 0, search: str = "",
                      column: int = 0, export: bool = False, unmatched: bool = False):
        from preservation.report_fields import inspect
        for current, file, cid, _ in captures():
            if current == token:
                with book.readonly(file) as db:
                    result = inspect(db, cid, import_review.provider(db, cid), index,
                                     page=page, search=search, column=column, export=export, unmatched=unmatched)
                if export:
                    return StreamingResponse(result, media_type="application/json", headers={
                        "Content-Disposition": f'attachment; filename="OwnBook-report-{index+1}.json"',
                        "Cache-Control": "no-store",
                    })
                return result
        raise ValueError("Unknown archive")

    @app.get("/api/books/imports/originals/{token}/{digest}")
    def original_upload(token: str, digest: str):
        from qbo_files import original

        for current, file, cid, _ in captures():
            if current == token:
                with book.readonly(file) as db:
                    if import_review.provider(db,cid) == import_review.XERO:
                        from xero_files import download as original
                    body, headers = original(db, cid, digest)
                return Response(body, media_type="application/octet-stream", headers=headers)
        raise ValueError("Unknown archive")

    @app.get("/api/books/imports/documents/{token}/{position}")
    def source_document(token: str, position: int):
        import source_documents

        for current, file, cid, _ in captures():
            if current == token:
                with book.readonly(file) as db:
                    body, headers = source_documents.download(db, cid, position)
                return Response(
                    body, media_type="application/octet-stream", headers=headers
                )
        raise ValueError("Unknown archive")

    @app.get("/api/books/imports/download/{token}")
    def download(token: str):
        from portable import write_zip

        for current, file, cid, _ in captures():
            if current == token:
                stream = tempfile.TemporaryFile()
                try:
                    with book.readonly(file) as db:
                        brand = (
                            "Xero"
                            if import_review.provider(db, cid) == import_review.XERO
                            else "QuickBooks"
                        )
                        write_zip(db, cid, stream)
                    length = stream.tell()
                    stream.seek(0)
                except BaseException:
                    stream.close()
                    raise
                return StreamingResponse(
                    iter(lambda: stream.read(256 * 1024), b""),
                    media_type="application/zip",
                    background=BackgroundTask(stream.close),
                    headers={
                        "Content-Length": str(length),
                        "Content-Disposition": f'attachment; filename="{brand}-{cid}.zip"',
                    },
                )
        raise ValueError("Unknown archive")

    @app.get("/api/books/imports/catalog")
    def catalog():
        from qbo_recovery import retry_allowed
        from migration import cents
        from qbo_deposits import summary as deposit_summary

        candidates = sources()
        index = company_sources.WorkspaceIndex(books(), candidates)
        result = []
        for token, file, cid, captured in captures():
            matching = next(
                (
                    (k, c)
                    for k, (f, _, _, c) in candidates.items()
                    if f == file and c.get("qbo", c.get("xero", {})).get("capture") == cid
                ),
                None,
            )
            key, c = matching or (None, {})
            with book.readonly(file) as db:
                repo = import_review.provider(db, cid)
                xero = repo == import_review.XERO
                if xero:
                    from xero_migration import available
                    has_journals = available([r[0] for r in db.execute(
                        "SELECT file FROM artifacts WHERE capture=?", (cid,))])
                row = db.execute(
                    "SELECT payload FROM artifacts WHERE capture=? AND file=?",
                    (cid, "tenant.json" if xero else "source.json"),
                ).fetchone()
                meta = json.loads(row[0]) if row else {}
                from qbo_migration import missing_inputs
                blocker = None if xero else missing_inputs(meta)
                if xero and meta.get("failedCategories"):
                    blocker = "Check Xero access and retry the backup. Unavailable categories include " + ", ".join(
                        meta["failedCategories"][:3]
                    ) + "."
                retry = (
                    not xero
                    and os.getenv("OWNBOOK_QBO_ENVIRONMENT", os.getenv("LEDGERARCHIVE_QBO_ENVIRONMENT","sandbox")) == "sandbox"
                    and file == backup_file
                    and retry_allowed(db, cid, os.getenv("QBO_REALM_ID"))
                )
                forms = import_review.form_summary(
                    db, cid, candidates[key][1] if key else None
                )
            result.append(
                dict(
                    id=token,
                    source=key,
                    workspaces=index.matches(candidates[key][1]) if key else [],
                    provider=import_review.PROVIDERS[repo],
                    name=c.get("company")
                    or meta.get("tenantName" if xero else "company")
                    or ("Xero organisation" if xero else "QuickBooks capture"),
                    canRetryFiles=retry,
                    canAddExports=file == backup_file and (xero or meta.get("profile") == "qbo-backup-v2"),
                    fileImport=meta.get("profile") == "qbo-files-v1",
                    xeroUpload=meta.get("profile") == "xero-files-v1",
                    dateChecks=meta.get("fileReview", {}).get("dateChecks"),
                    verificationBlocker=blocker,
                    canVerify=file == backup_file and not blocker and (
                        has_journals and not meta.get("incompleteRecords") and
                        not meta.get("fileReview",{}).get("blocked") if xero else not meta.get("incompleteRecords")
                        and meta.get("profile") in ("qbo-backup-v2", "qbo-files-v1")
                        and not meta.get("fileReview",{}).get("blocked")
                    ),
                    outstandingCents={
                        kind: sum(cents(doc["balance"]) for doc in c["documents"].values()
                                  if doc["kind"] == kind)
                        for kind in ("Invoice", "Bill")
                    } if key and "documents" in c else None,
                    trialVerified=import_review.closing_trial_verified(c, meta, cid),
                    aging=c.get("qbo", {}).get("aging"),
                    history=c.get("qbo", {}).get("history"),
                    rollovers=c.get("qbo", {}).get("rollovers", []),
                    inventory=c.get("qbo", {}).get("inventory"),
                    deposits=deposit_summary(c.get("qbo", {}).get("deposits")),
                    nonposting=c.get("qbo", {}).get("nonposting", []),
                    credits=credit_groups.summary(c),
                    forms=forms,
                    demo="qbo-demo" in file.parts or meta.get("sample") is True,
                    captured=captured,
                    count=c.get("transactions"),
                    lines=c.get("lines"),
                )
            )
        return result

    @app.get("/api/books/imports/fields/{token}")
    def field_values(token: str):
        for current, archive_path, cid, _ in captures():
            if current == token:
                with book.readonly(archive_path) as db:
                    return import_review.review(db, cid, include_outcomes=False, field_entries=True)
        raise ValueError("Unknown archive")

    @app.get("/api/books/imports/links/{token}")
    def archived_links(token: str):
        for current, archive_path, cid, _ in captures():
            if current == token:
                with book.readonly(archive_path) as db:
                    return import_review.review(db, cid, include_outcomes=False, link_entries=True)
        raise ValueError("Unknown archive")

    @app.get("/api/books/imports/review/{token}")
    def review(
        token: str, file: str = "", search: str = "", page: int = 0, record: int = 0
    ):
        for current, archive_path, cid, _ in captures():
            if current == token:
                with book.readonly(archive_path) as db:
                    result = import_review.review(db, cid, file, search, page, record)
                    if archive_path == backup_file:
                        from saved_uploads import available
                        result["receipt"]["savedUploads"] = available(db, cid, import_review.provider(db, cid))
                    return result
        raise ValueError("Unknown archive")

    # Each of the two running workspaces has its own host, key and read lock.
    # A switch cannot share contacts with another book or block its lookup.
    @lru_cache(maxsize=2)
    def directory_reads(book_id, target):
        return crm.DirectoryReads()

    @app.get("/api/books/{key}")
    def view(key: str, start: str | None = None, end: str | None = None, native: bool = False):
        data = snapshot(path(key), start, end)
        from twenty.records import REPORTS
        data["reportRows"] = [
            dict(recordId=ledger_views.record_id(key, "Report", title), title=title, group=group, basis=basis)
            for title, group, basis in REPORTS
        ]
        if native:
            bank_ids = {a["id"] for a in data["accounts"] if a["role"] == "BANK"}
            for row in data["acts"]:
                row["bankRows"] = {
                    ledger_views.record_id(key, "BankLine", f'{row["id"]}/{account}'): account
                    for account in {line["account"] for line in row.get("lines", [])} & bank_ids
                }
                row["reconciliationRows"] = {
                    ledger_views.record_id(key, "ReconciliationLine", f'{row["id"]}/{account}'): account
                    for account in row["bankRows"].values()
                }
                row["recordId"] = ledger_views.record_id(key, "entry", row["id"])
            for collection, kind, prefix in (
                ("schedules", "Schedule", ""), ("holdings", "Holding", ""),
                ("openingStock", "StockItem", ""), ("jobs", "Plan", "job/"),
                ("loans", "Plan", "loan/"), ("sourceEmployees", "WorkRecord", "Employee/"),
                ("sourceTime", "WorkRecord", "Time/"),
            ):
                for item in data.get(collection, []):
                    item["recordId"] = ledger_views.record_id(key, kind, prefix + str(item["id"]))
            for item in data.get("budgets", []):
                item["recordId"] = ledger_views.record_id(key, "Plan", f'budget/{item["account"]}/{item["month"]}')
            for source in data.get("sourceForms", []):
                source["recordId"] = ledger_views.record_id(key, "SourceForm", source["id"])
            for account in data["reports"]["trial"]:
                account["recordId"] = ledger_views.record_id(key, "account", account["id"])
        data["delivery"] = delivery.state(path(key))
        if workspace.target(crm.KEY)[1].exists():
            try:
                crm.attach_directory(data, directory_reads(key, workspace.target(crm.KEY)).read())
            except ValueError:
                data["directoryWarning"] = (
                    "OwnBook is unavailable. Showing saved names from this book."
                )
        return data

    @app.get("/api/books/{key}/invoice-pdf/{ident}")
    def download_invoice(key: str, ident: int):
        # Use the exact same local renderer as invoice delivery. Never send email.
        rows = snapshot(path(key))["acts"]
        if not any(a["id"] == ident and a["kind"] == "Invoice" and not a.get("imported")
                   and not a.get("original") for a in rows):
            raise ValueError("Use the source document for an imported invoice.")
        content = delivery.pdf(path(key), ident, port)
        if not content.startswith(b"%PDF-"):
            raise ValueError("Cannot render this invoice.")
        return Response(content, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="invoice-{ident}.pdf"'})

    @app.get("/api/books/{key}/files/{digest}")
    def invoice_file(key: str, digest: str):
        require(re.fullmatch("[0-9a-f]{64}", digest), "Invalid file")
        with book.readonly(path(key)) as db:
            row = db.execute(
                "SELECT mime,content FROM invoice_files WHERE id=?", (digest,)
            ).fetchone()
            require(row and (row[0] in invoicing.TYPES or row[0] == invoicing.SOURCE_DOWNLOAD), "File unavailable")
            require(
                hashlib.sha256(row[1]).hexdigest() == digest,
                "Damaged file. Recover it from the original backup.",
            )
            return Response(
                row[1],
                media_type=row[0],
                headers={
                    "Content-Disposition": "attachment" if row[0] == invoicing.SOURCE_DOWNLOAD else "inline",
                    "Cache-Control": "private, no-store",
                    "X-Content-Type-Options": "nosniff",
                },
            )

    # UI only. Never expose credential management through /api/v1.
    @app.post("/api/books/{key}/access-keys")
    def book_keys(key: str, p: dict):
        import key_settings

        require(path(key).is_file(), "Unknown workspace")
        return key_settings.manage(folder, key, p)

    @app.post("/api/books/{key}/delivery")
    def deliver_invoice(key: str, p: dict):
        with registry.saving(key):
            return delivery.handle(path(key), p, port)

    @app.post("/api/books/{key}/preview")
    def preview(key: str, p: dict):
        if p.get("op") == "importProducts":
            from operations import transaction, chart
            from migration_tools import catalog

            with transaction(path(key), False) as (conn, _):
                return catalog.prepare(conn, p, chart(conn))
        if p.get("op") == "invoiceQuote":
            return invoicing.price(p, preview=True)
        if p.get("op") == "loan":
            from workflows import amortize

            return amortize(p)
        from bankfiles import preview

        return preview(path(key), p)

    @app.get("/api/books/{key}/check")
    def inspect_book(key: str):
        return check(path(key))

    @app.post("/api/books/{key}")
    def write(key: str, p: dict):
        with registry.saving(key):
            return write_and_sync(key, p)

    def write_and_sync(key, p):
        if p.get("op") == "syncViews":
            require(publish, "Publishing disabled for this book")
            return {"changed": ledger_views.sync(path(key))}
        deal = None
        if p.get("opportunityId") and p.get("kind") == "Invoice":
            deal = crm.deal_link(crm.opportunity(p["opportunityId"]))
        party = None
        if isinstance(p.get("contact"), str) and p["contact"].startswith("crm:"):
            party = crm.directory().get(p["contact"][4:])
            require(party, "This record is unavailable in OwnBook")
        if p.get("op") == "contact" and workspace.target(crm.KEY)[1].exists():
            raise ValueError("Manage people and companies in OwnBook")
        with delivery.LOCK:
            delivery.guard(path(key), p)
            result = {"id": mutate(path(key), p, party=party, deal=deal)}
        if p.get("op") in {
            "invoiceSettings",
            "product",
            "importProducts",
            "stockCount",
            "invoiceCustomer",
            "draft",
            "customField",
        }:
            return result
        return after_save(key, result)

    accounting_api.mount(
        app,
        port,
        path,
        view,
        write,
        [
            ("GET", "/books", listing),
            ("POST", "/books", create),
            ("GET", "/imports/connection", connection),
            ("POST", "/imports/backup", run_backup),
            ("POST", "/imports/quickbooks-files", file_import),
            ("POST", "/imports/revise", revise_import),
            ("POST", "/imports/xero-files", xero_files),
            ("GET", "/imports/xero-connection", xero_connection),
            ("POST", "/imports/xero-backup", xero_backup),
            ("GET","/imports/interrupted",interrupted),
            ("GET", "/imports/progress", import_progress),
            ("POST","/imports/recover/{run}",recover_import),
            ("POST","/imports/retry-files/{token}",retry_import),
            ("POST", "/imports/verify/{token}", verify_import),
            ("GET", "/imports/download/{token}", download),
            ("GET", "/imports/reconciliation/{token}", reconciliation),
            ("GET", "/imports/report-fields/{token}/{index}", report_fields),
            ("GET", "/imports/originals/{token}/{digest}", original_upload),
            ("GET", "/imports/documents/{token}/{position}", source_document),
            ("POST", "/imports/supplements/{token}", add_exports),
            ("GET", "/imports/supplements/{token}/{position}", export_file),
            ("POST", "/imports/restore/{expected}", restore_backup),
            ("GET", "/imports/catalog", catalog),
            ("GET", "/imports/review/{token}", review),
            ("GET", "/imports/fields/{token}", field_values),
            ("GET", "/imports/links/{token}", archived_links),
            ("GET", "/books/{key}", view),
            ("GET", "/books/{key}/check", inspect_book),
            ("GET", "/books/{key}/files/{digest}", invoice_file),
            ("GET", "/books/{key}/crm/fields", directory_fields),
            ("GET", "/books/{key}/fields/{kind}/{uid}", directory_values),
            (
                "GET",
                "/books/{key}/crm/{kind}/{uid}/opportunities",
                related_opportunities,
            ),
            ("GET", "/books/{key}/crm/opportunities/{uid}", opportunity),
            ("GET", "/books/{key}/crm/{kind}", crm_records),
            ("POST", "/books/{key}/preview", preview),
            ("POST", "/books/{key}/delivery", deliver_invoice),
        ],
    )
    app.mount("/assets", StaticFiles(directory=WEB / "dist"), name="static")
    return app


if __name__ == "__main__":
    os.umask(0o077)
    os.environ["OWNBOOK_ENGINE"] = "tryton"
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=BOOK_PORT)
    parser.add_argument("--folder", type=Path, default=ROOT / "data/workspaces")
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--roles", type=Path)
    args = parser.parse_args()
    if args.folder.resolve() == (ROOT / "data/workspaces").resolve() and args.port == BOOK_PORT:
        import qbo_backup

        try:
            if os.getenv("OWNBOOK_QBO_ENVIRONMENT", os.getenv("LEDGERARCHIVE_QBO_ENVIRONMENT","sandbox")) == "sandbox":
                qbo_backup.use_local_sandbox(ROOT / "data/qbo-sandbox-account")
        except Exception:
            print("QuickBooks sandbox unavailable. Check the local Keychain item.")
    demo = ROOT / "data/qbo-demo"
    archives = [
        (demo / "archive.sqlite", None),
        (
            demo / "csv-archive.sqlite",
            json.loads((ROOT / "examples/accounts.json").read_text()),
        ),
    ]
    if args.archive:
        archives.append(
            (args.archive, json.loads(args.roles.read_text()) if args.roles else None)
        )
    uvicorn.run(
        create_app(args.folder, args.port, archives),
        access_log=False,
        host="127.0.0.1",
        port=args.port,
    )
