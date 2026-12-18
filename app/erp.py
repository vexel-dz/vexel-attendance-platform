"""Bi-directional local ERP integration (Dolibarr / Odoo) with a resilient
SQLite outbox queue.

Every outbound event is queued first, so a biometric check-in never blocks on
an unreachable ERP server. The worker retries with exponential backoff.
LAN-only: ERP URLs must resolve to the local network (public hosts rejected).
"""

import ipaddress
import json
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

import sso
from config import DOMAIN
from database import SessionLocal
from models import Employee, ErpOutbox

BACKOFF_BASE_SECONDS = 30
BACKOFF_MAX_SECONDS = 3600
MAX_ATTEMPTS = 15
ERP_MODES = ("disabled", "dolibarr", "odoo")


def backoff_seconds(attempts: int) -> int:
    return min(BACKOFF_BASE_SECONDS * (2 ** max(attempts - 1, 0)), BACKOFF_MAX_SECONDS)


def is_lan_url(url: str) -> bool:
    """True only for private/LAN HTTP(S) endpoints."""
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    if host == "localhost" or host.endswith(".local") or host.endswith(".lan"):
        return True
    if DOMAIN and (host == DOMAIN or host.endswith("." + DOMAIN)):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback
    except ValueError:
        return False


def load_config(db: Session) -> dict:
    mode = sso.get_setting(db, "erp_mode", "disabled").lower()
    return {
        "mode": mode if mode in ERP_MODES else "disabled",
        "url": sso.get_setting(db, "erp_url", "").rstrip("/"),
        "api_key": sso.decrypt_secret(sso.get_setting(db, "erp_api_key", "")),
        "db_name": sso.get_setting(db, "erp_db_name", ""),
        "login": sso.get_setting(db, "erp_login", ""),
    }


def _request(url: str, *, data: bytes | None = None, headers: dict | None = None):
    request = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(request, timeout=15) as response:
        raw = response.read().decode()
    return json.loads(raw) if raw.strip() else None


def dolibarr_call(cfg: dict, path: str, payload: dict | None = None):
    url = f"{cfg['url']}/api/index.php{path}"
    headers = {"DOLAPIKEY": cfg["api_key"], "Content-Type": "application/json"}
    if payload is None:
        return _request(url, headers=headers)
    return _request(url, data=json.dumps(payload).encode(), headers=headers)


def odoo_rpc(cfg: dict, service: str, method: str, args: list):
    body = json.dumps(
        {
            "jsonrpc": "2.0",
            "method": "call",
            "id": 1,
            "params": {"service": service, "method": method, "args": args},
        }
    ).encode()
    result = _request(
        f"{cfg['url']}/jsonrpc", data=body, headers={"Content-Type": "application/json"}
    )
    if result.get("error"):
        message = (result["error"].get("data") or {}).get("message", "Odoo error")
        raise RuntimeError(message)
    return result.get("result")


def odoo_uid(cfg: dict) -> int:
    uid = odoo_rpc(cfg, "common", "login", [cfg["db_name"], cfg["login"], cfg["api_key"]])
    if not uid:
        raise RuntimeError("Odoo authentication failed (database/login/password)")
    return int(uid)


def test_connection(db: Session) -> tuple[int, str]:
    cfg = load_config(db)
    if not is_lan_url(cfg["url"]):
        raise RuntimeError(f"{cfg['url'] or '(no URL)'} is not a LAN address")
    started = time.time()
    if cfg["mode"] == "dolibarr":
        dolibarr_call(cfg, "/users?limit=1")
    elif cfg["mode"] == "odoo":
        odoo_uid(cfg)
    else:
        raise RuntimeError("ERP integration is disabled")
    return int((time.time() - started) * 1000), cfg["mode"]


def _upsert_employee(db: Session, code: str, name: str, email: str | None) -> None:
    if db.scalar(select(Employee).where(Employee.code == code)):
        return
    first, _, last = name.partition(" ")
    db.add(Employee(code=code, first_name=first or name, last_name=last, email=email or None))
    db.flush()


def import_employees(db: Session) -> int:
    cfg = load_config(db)
    imported = 0
    if cfg["mode"] == "dolibarr":
        for user in dolibarr_call(cfg, "/users?limit=500") or []:
            if str(user.get("employee")) not in ("1", "True", "true"):
                continue
            login = (user.get("login") or "").strip()
            if not login:
                continue
            name = f"{user.get('firstname') or ''} {user.get('lastname') or ''}".strip() or login
            _upsert_employee(db, login.upper()[:32], name, user.get("email"))
            imported += 1
    elif cfg["mode"] == "odoo":
        uid = odoo_uid(cfg)
        records = (
            odoo_rpc(
                cfg,
                "object",
                "execute_kw",
                [
                    cfg["db_name"],
                    uid,
                    cfg["api_key"],
                    "hr.employee",
                    "search_read",
                    [[], ["name", "work_email", "barcode"]],
                ],
            )
            or []
        )
        for record in records:
            name = record.get("name") or "employee"
            code = (record.get("barcode") or name).upper().replace(" ", "-")[:32]
            _upsert_employee(db, code, name, record.get("work_email"))
            imported += 1
    db.commit()
    return imported


def enqueue(db: Session, event: str, payload: dict) -> None:
    db.add(ErpOutbox(event=event, payload=json.dumps(payload)))
    db.commit()


def deliver(db: Session, cfg: dict, event: str, payload: dict) -> None:
    if cfg["mode"] == "dolibarr":
        path = "/holidays" if event == "leave" else "/timesheets"
        dolibarr_call(cfg, path, payload)
    elif cfg["mode"] == "odoo":
        uid = odoo_uid(cfg)
        model = "hr.leave" if event == "leave" else "hr.attendance"
        odoo_rpc(
            cfg,
            "object",
            "execute_kw",
            [cfg["db_name"], uid, cfg["api_key"], model, "create", [payload]],
        )
    else:
        raise RuntimeError("ERP integration is disabled")


def process_batch(db: Session) -> int:
    cfg = load_config(db)
    if cfg["mode"] not in ("dolibarr", "odoo"):
        return 0
    rows = (
        db.execute(
            select(ErpOutbox)
            .where(ErpOutbox.status == "pending", ErpOutbox.next_attempt_at <= datetime.now())
            .order_by(ErpOutbox.id)
            .limit(10)
        )
        .scalars()
        .all()
    )
    delivered = 0
    for row in rows:
        try:
            deliver(db, cfg, row.event, json.loads(row.payload))
            row.status = "sent"
            row.sent_at = datetime.now()
            delivered += 1
        except Exception as exc:  # noqa: BLE001 - recorded, retried later
            row.attempts += 1
            row.last_error = str(exc)[:400]
            row.status = "failed" if row.attempts >= MAX_ATTEMPTS else "pending"
            row.next_attempt_at = datetime.now() + timedelta(seconds=backoff_seconds(row.attempts))
    db.commit()
    return delivered


def _worker_loop() -> None:
    while True:
        try:
            with SessionLocal() as db:
                process_batch(db)
        except Exception:  # noqa: BLE001 - the worker must never die
            pass
        time.sleep(60)


def spawn_worker() -> None:
    threading.Thread(target=_worker_loop, daemon=True).start()
