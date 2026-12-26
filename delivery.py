"""Opt-in invoice delivery for the single-process local server. No secrets in books."""

import hashlib
import http.client
import json
import logging
import os
import re
import shutil
import smtplib
import ssl
import subprocess
import tempfile
import threading
import uuid
from datetime import date, datetime
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from keyring.errors import KeyringError

from relationships import local_id
from operations import require, snapshot

LOCK = threading.RLock()
EMAIL = re.compile(r"[a-zA-Z0-9_+.%-]+@[a-zA-Z0-9.-]+\.[A-Za-z]{2,}")
SERVICE = "OwnBook invoice delivery"
LEGACY_SERVICE = "LedgerArchive invoice delivery"


def file_for(path):
    return path.parent / ".delivery" / (path.stem + ".json")


def state(path):
    f = file_for(path)
    if f.exists():
        return json.loads(f.read_text())
    return {
        "sender": "",
        "stripeMode": "",
        "enabled": False,
        "days": [0, 7],
        "hour": 9,
        "records": {},
        "revision": 0,
    }


def persist(path, cfg):
    f = file_for(path)
    f.parent.mkdir(exist_ok=True, mode=0o700)
    cfg["revision"] += 1
    with tempfile.NamedTemporaryFile(dir=f.parent, mode="w", delete=False) as tmp:
        json.dump(cfg, tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, f)


def secret(path, provider, value=None):
    # Force the native backend. Never fall back to a plaintext keyring.
    try:
        from keyring.backends.macOS import Keyring

        vault = Keyring()
        name = hashlib.sha256(str(path.resolve()).encode()).hexdigest() + "/" + provider
        if value == "":
            for service in (LEGACY_SERVICE, SERVICE):
                if vault.get_password(service, name):
                    vault.delete_password(service, name)
            return
        if value:
            vault.set_password(SERVICE, name, value)
        result = vault.get_password(SERVICE, name)
        if not result and not value:
            result = vault.get_password(LEGACY_SERVICE, name)
        if result and (not value or result == value):
            return result
    except (KeyringError, ImportError, OSError, RuntimeError):
        raise ValueError("Cannot access macOS Keychain. Unlock it and retry.") from None
    raise ValueError(
        "Cannot access macOS Keychain. Unlock it or reconnect in Invoice settings."
    )


def gmail(address, password, message=None):
    try:
        with smtplib.SMTP_SSL(
            "smtp.gmail.com", 465, timeout=20, context=ssl.create_default_context()
        ) as smtp:
            smtp.login(address, password)
            if message is not None:
                smtp.send_message(message)
    except smtplib.SMTPAuthenticationError:
        raise ValueError(
            "Gmail declined sign-in. Check the email and Google app password."
        ) from None
    except (OSError, ValueError):
        raise ValueError(
            "Gmail connection failed. Check Gmail and your internet connection."
        ) from None


class Declined(ValueError):
    """Stripe explicitly rejected the request before creating a link."""


def stripe(key, suffix="", fields=None, token=None):
    conn = http.client.HTTPSConnection("api.stripe.com", timeout=20)
    headers = {"Authorization": "Bearer " + key, "Stripe-Version": "2026-11-18.endive"}
    if token:
        headers["Idempotency-Key"] = token
    try:
        if fields is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        conn.request(
            "GET" if fields is None else "POST",
            "/v1/payment_links" + suffix,
            None if fields is None else urlencode(fields),
            headers,
        )
        response = conn.getresponse()
        if 200 <= response.status < 300:
            return json.loads(response.read())
        if response.status in (400, 401, 403, 404):
            raise Declined(
                "Stripe declined this request. Check the key and its permissions."
            )
    except Declined:
        raise
    except (OSError, http.client.HTTPException, json.JSONDecodeError):
        raise ValueError(
            "Could not confirm the Stripe response. Check the dashboard."
        ) from None
    finally:
        conn.close()
    raise ValueError(
        "Stripe request failed. Check connectivity and restricted key permissions in Stripe."
    )


def pdf(path, ident, port):
    node = shutil.which("node") or str(Path.home() / ".local/bin/node")
    script = Path(__file__).resolve().parent / "web/invoice-pdf.mjs"
    url = f"http://127.0.0.1:{port}/?book={path.stem}&print={ident}"
    return subprocess.run(
        [node, script, url], timeout=40, check=True, capture_output=True
    ).stdout


def eligible(a):
    return (
        a
        and a["kind"] == "Invoice"
        and a["balance"] > 0
        and a["detail"].get("invoice")
        and not any(
            a.get(k) for k in ("imported", "correction", "original", "replacedBy")
        )
    )


def preview(cfg, a, rec):
    i = a["detail"]["invoice"]
    reminder = bool(rec.get("sent"))
    amount = a.get("foreignRemaining", a["balance"])
    currency = a["detail"].get("currency") or "USD"
    business = i["branding"]["business"]
    require(
        not any(c in business + i["number"] for c in "\r\n"),
        "Check the invoice number and business name.",
    )
    title = ("Payment reminder" if reminder else "Invoice") + " " + i["number"]
    msg = (
        f"Hello {i['customer']},\n\n"
        + (
            "A reminder about your outstanding balance."
            if reminder
            else "Your invoice is attached."
        )
        + f"\n\nInvoice {i['number']}\nBalance due: {currency} {amount / 100:,.2f}\nDue date: {a['due']}"
    )
    link = rec.get("link")
    if link:
        require(
            link["amount"] == amount and currency == "USD",
            "Deactivate the old payment link first.",
        )
        msg += "\n\nPay securely with Stripe: " + link["url"]
    return {
        "to": i.get("email", "").strip(),
        "sender": cfg["sender"],
        "subject": title + " from " + business,
        "body": msg + "\n\nThank you,\n" + business,
    }


def deliver(path, cfg, a, rec, port, now, enroll=False, offset=None):
    require(eligible(a), "Select an open local invoice.")
    message = preview(cfg, a, rec)
    require(
        cfg["sender"] and EMAIL.fullmatch(message["to"]),
        "Check Gmail settings and the invoice email.",
    )
    require(
        not rec.get("pending"),
        "Check Gmail Sent before clearing the previous delivery attempt.",
    )
    today = now.date().isoformat()
    require(rec.get("last", "")[:10] != today, "Already emailed today.")
    require(not rec.get("creating"), "Check the unfinished Stripe link first.")
    if rec.get("link"):
        require(
            cfg["stripeMode"] == "live",
            "Deactivate the test link before sending an invoice.",
        )
        current = stripe(secret(path, "stripe"), "/" + rec["link"]["id"])
        require(
            current.get("active") and current.get("url") == rec["link"]["url"],
            "Stripe link is inactive or changed. Verify the payment in Stripe first.",
        )
    password = secret(path, "gmail")
    mail = EmailMessage()
    mail["From"], mail["To"], mail["Subject"] = (
        message["sender"],
        message["to"],
        message["subject"],
    )
    mail.set_content(message["body"])
    try:
        attachment = pdf(path, a["id"], port)
        require(attachment.startswith(b"%PDF"), "Invalid PDF")
    except (OSError, subprocess.SubprocessError, ValueError):
        raise ValueError(
            "Could not prepare the invoice PDF. Check local Chrome and print preview."
        ) from None
    mail.add_attachment(
        attachment,
        maintype="application",
        subtype="pdf",
        filename=f"invoice-{a['id']}.pdf",
    )
    stamp = now.isoformat(timespec="minutes")
    # Claim before SMTP. A timeout may mean the provider already accepted the mail.
    rec["pending"] = stamp
    persist(path, cfg)
    try:
        gmail(cfg["sender"], password, mail)
    except (OSError, ValueError):
        raise ValueError(
            "Delivery unconfirmed. Check Gmail Sent before retrying."
        ) from None
    del rec["pending"]
    if not rec.get("sent"):
        rec.update(
            sent=stamp,
            enrolled=bool(enroll and cfg["enabled"]),
            recipient=message["to"],
        )
    rec["last"] = stamp
    rec.setdefault("history", []).append({"at": stamp, "offset": offset})
    rec.pop("problem", None)
    persist(path, cfg)


def handle(path, p, port):
    with LOCK:
        return command(path, p, port)


def command(path, p, port):
    require(path.is_file(), "Unknown book")
    cfg = state(path)
    op = p["op"]
    require(
        cfg["revision"] == p.get("revision"),
        "Delivery changed. Refresh and review again.",
    )
    records = cfg["records"]
    if op == "gmail":
        require(not cfg["sender"], "Disconnect Gmail before switching accounts.")
        sender = p["sender"].strip().lower()
        password = p["password"].replace(" ", "")
        require(
            EMAIL.fullmatch(sender) and re.fullmatch("[a-zA-Z0-9]{16}", password),
            "Enter your Gmail address and 16-character Google app password.",
        )
        gmail(sender, password)
        secret(path, "gmail", password)
        if sender != cfg["sender"]:
            for r in records.values():
                r["enrolled"] = False
        cfg["sender"] = sender
    elif op == "stripe":
        require(not cfg["stripeMode"], "Disconnect Stripe before switching accounts.")
        key = p["key"].strip()
        require(
            re.fullmatch("rk_(test|live)_[A-Za-z0-9]{12,}", key),
            "Use a restricted Stripe key (rk_test_ or rk_live_).",
        )
        require(
            not any(r.get("link") or r.get("creating") for r in records.values()),
            "Deactivate existing payment links before switching keys.",
        )
        stripe(key, "?limit=1")
        secret(path, "stripe", key)
        cfg["stripeMode"] = key.split("_")[1]
    elif op == "disconnect":
        provider = p["provider"]
        require(provider in ("gmail", "stripe"), "Unknown provider")
        if provider == "stripe":
            require(
                not any(r.get("link") or r.get("creating") for r in records.values()),
                "Deactivate all invoice links before disconnecting Stripe.",
            )
            cfg["stripeMode"] = ""
        else:
            cfg.update(sender="", enabled=False)
            for r in records.values():
                r["enrolled"] = False
        secret(path, provider, "")
    elif op == "schedule":
        days, hour = p["days"], p["hour"]
        require(
            isinstance(days, list)
            and 1 <= len(days) <= 5
            and all(type(d) is int and -30 <= d <= 90 for d in days)
            and type(hour) is int
            and 0 <= hour <= 23,
            "Choose up to five days and a valid hour.",
        )
        require(not p["enabled"] or cfg["sender"], "Connect Gmail first.")
        cfg.update(enabled=p["enabled"] is True, days=sorted(set(days)), hour=hour)
    else:
        b = snapshot(path)
        require(
            b["company"]["version"] == p.get("version"),
            "The invoice changed. Refresh first.",
        )
        a = next((x for x in b["acts"] if x["id"] == p["id"]), None)
        require(
            a and (eligible(a) or op in ("deactivate", "pause", "resolve")),
            "Select an open local invoice.",
        )
        rec = records.setdefault(str(a["id"]), {})
        link = rec.get("link")
        if op == "preview":
            return preview(cfg, a, rec)
        if op == "createLink":
            require(
                cfg["stripeMode"]
                and not link
                and not a["detail"].get("foreignTotal")
                and 50 <= a["balance"] <= 99999999,
                "Choose a USD balance between $0.50 and $999,999.99.",
            )
            key = secret(path, "stripe")
            retry = bool(rec.get("creating"))
            if retry:
                require(
                    datetime.now().timestamp() - rec.get("started", 0) < 23 * 3600,
                    "Check Stripe and deactivate any matching link before clearing this request.",
                )
            if not retry:
                rec["started"] = datetime.now().timestamp()
                rec["creating"] = uuid.uuid4().hex
                persist(path, cfg)
            try:
                result = stripe(
                    key,
                    "",
                    {
                        "line_items[0][price_data][currency]": "usd",
                        "line_items[0][price_data][unit_amount]": str(a["balance"]),
                        "line_items[0][price_data][product_data][name]": "Invoice "
                        + a["detail"]["invoice"]["number"],
                        "line_items[0][quantity]": "1",
                        "restrictions[completed_sessions][limit]": "1",
                    },
                    rec["creating"],
                )
            except Declined:
                if not retry:
                    del rec["creating"]
                    persist(path, cfg)
                raise
            url = urlsplit(result["url"])
            require(
                re.fullmatch("plink_[A-Za-z0-9]+", result["id"])
                and url.scheme == "https"
                and url.hostname
                and result["active"]
                and result["livemode"] == (cfg["stripeMode"] == "live"),
                "Verify the new link in Stripe before continuing.",
            )
            rec["link"] = {
                "id": result["id"],
                "url": result["url"],
                "amount": a["balance"],
            }
            del rec["creating"]
        elif op == "clearLink" and rec.get("creating") and p.get("checked") is True:
            del rec["creating"]
            rec["enrolled"] = False
        elif op == "deactivate":
            require(link, "No active link")
            result = stripe(
                secret(path, "stripe"), "/" + link["id"], {"active": "false"}
            )
            require(result.get("active") is False, "Verify the payment link in Stripe.")
            del rec["link"]
            rec["enrolled"] = False
        elif op == "send":
            require(
                p.get("confirmed") == preview(cfg, a, rec),
                "Review the current email first.",
            )
            deliver(path, cfg, a, rec, port, datetime.now(), p.get("enroll") is True)
            return {"ok": True}
        elif op == "enroll":
            require(
                cfg["enabled"]
                and cfg["sender"]
                and rec.get("sent")
                and not rec.get("pending")
                and not rec.get("creating")
                and (not link or cfg["stripeMode"] == "live")
                and rec.get("recipient") == a["detail"]["invoice"]["email"].strip(),
                "Check the saved recipient, Stripe link and reminder settings.",
            )
            rec["enrolled"] = True
            rec.pop("problem", None)
        elif op == "pause":
            rec["enrolled"] = False
        elif op == "resolve" and rec.get("pending"):
            if p.get("accepted") is True:
                rec.setdefault("sent", rec["pending"])
                rec["recipient"] = a["detail"]["invoice"]["email"].strip()
                rec["last"] = rec["pending"]
            del rec["pending"]
            rec["enrolled"] = False
            rec.pop("problem", None)
        else:
            raise ValueError("Unknown delivery action")
    persist(path, cfg)
    return {"ok": True}


def guard(path, p):
    records = state(path)["records"]
    if not any(row.get("link") or row.get("creating") for row in records.values()):
        return
    ids = [local_id(l["id"]) for l in p.get("allocations") or []]
    if p.get("op") in ("editDocument", "correct"):
        ids.append(local_id(p["id"]))
        if p["op"] == "correct":
            for row in snapshot(path)["acts"]:
                if row["id"] == ids[-1] and row["kind"] == "Receipt":
                    ids.extend(link["id"] for link in row["links"] if "id" in link)
                    break
    for ident in ids:
        rec = records.get(str(ident), {})
        require(
            not rec.get("link") and not rec.get("creating"),
            "Open the invoice and deactivate its Stripe link before changing the balance.",
        )


def tick(path, port, now):
    with LOCK:
        cfg = state(path)
        if not cfg["enabled"] or not cfg["sender"] or now.hour < cfg["hour"]:
            return
        records = cfg["records"]
        if not any(r.get("enrolled") for r in records.values()):
            return
        for a in snapshot(path)["acts"]:
            rec = records.get(str(a["id"]), {})
            if (
                not eligible(a)
                or not rec.get("sent")
                or not rec.get("enrolled")
                or rec.get("pending")
                or rec.get("last", "")[:10] >= str(now.date())
                or rec.get("attempt") == str(now.date())
                or rec.get("recipient") != a["detail"]["invoice"]["email"].strip()
            ):
                continue
            offset = (now.date() - date.fromisoformat(a["due"])).days
            if offset not in cfg["days"]:
                continue
            rec["attempt"] = str(now.date())
            try:
                deliver(path, cfg, a, rec, port, now, offset=offset)
            except (ValueError, OSError, KeyError, TypeError):
                rec["problem"] = (
                    "Reminder paused. Check Gmail, the payment status and the invoice."
                )
                rec["enrolled"] = False
                persist(path, cfg)


def worker(folder, port, stop):
    while not stop.wait(60):
        for f in (folder / ".delivery").glob("*.json"):
            try:
                path = folder / (f.stem + ".sqlite")
                if path.is_file() and state(path)["enabled"]:
                    tick(path, port, datetime.now())
            except Exception:  # noqa: BLE001 - isolate each book without logging sensitive provider details
                logging.getLogger(__name__).warning(
                    "Check local invoice reminder settings for %s", f.stem
                )
