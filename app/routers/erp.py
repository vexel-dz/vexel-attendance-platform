from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from database import get_db
from main import audit_log, redirect_login, render, require_superadmin
from models import ErpOutbox

import erp
import sso

router = APIRouter()


@router.get("/admin/erp", response_class=HTMLResponse)
def erp_page(request: Request, saved: str = "", db: Session = Depends(get_db)):
    admin = require_superadmin(request, db)
    if not admin:
        return redirect_login()
    cfg = erp.load_config(db)
    masked = dict(cfg)
    masked["api_key"] = sso.mask(cfg["api_key"])
    outbox = (
        db.execute(select(ErpOutbox).order_by(ErpOutbox.id.desc()).limit(50)).scalars().all()
    )
    summary = dict(
        db.execute(select(ErpOutbox.status, func.count()).group_by(ErpOutbox.status)).all()
    )
    return render(request, db, "erp.html", cfg=masked, outbox=outbox, summary=summary, saved=saved)


@router.post("/admin/erp/save")
def erp_save(
    request: Request,
    mode: str = Form("disabled"),
    url: str = Form(""),
    api_key: str = Form(""),
    db_name: str = Form(""),
    login: str = Form(""),
    db: Session = Depends(get_db),
):
    admin = require_superadmin(request, db)
    if not admin:
        return redirect_login()
    if url.strip() and not erp.is_lan_url(url.strip()):
        return RedirectResponse("/admin/erp?saved=invalid_url", status_code=303)
    if mode not in erp.ERP_MODES:
        mode = "disabled"
    for key, value in {
        "erp_mode": mode,
        "erp_url": url.strip().rstrip("/"),
        "erp_db_name": db_name.strip(),
        "erp_login": login.strip(),
    }.items():
        sso.set_setting(db, key, value)
    if api_key.strip() and not api_key.startswith("••"):
        sso.set_setting(db, "erp_api_key", sso.encrypt_secret(api_key.strip()))
    audit_log(db, admin, "erp_settings", mode)
    return RedirectResponse("/admin/erp?saved=1", status_code=303)


@router.get("/admin/erp/test")
def erp_test(request: Request, db: Session = Depends(get_db)):
    admin = require_superadmin(request, db)
    if not admin:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    try:
        latency, mode = erp.test_connection(db)
        return {"ok": True, "mode": mode, "latency_ms": latency}
    except Exception as exc:  # noqa: BLE001 - surfaced to the admin UI
        return {"ok": False, "error": str(exc)}


@router.post("/admin/erp/import")
def erp_import(request: Request, db: Session = Depends(get_db)):
    admin = require_superadmin(request, db)
    if not admin:
        return redirect_login()
    try:
        count = erp.import_employees(db)
    except Exception as exc:  # noqa: BLE001
        audit_log(db, admin, "erp_import_failed", str(exc)[:200])
        return RedirectResponse("/admin/erp?saved=error", status_code=303)
    audit_log(db, admin, "erp_import", f"{count} employees")
    return RedirectResponse(f"/admin/erp?saved=imported_{count}", status_code=303)


@router.get("/admin/erp/outbox")
def erp_outbox(request: Request, db: Session = Depends(get_db)):
    admin = require_superadmin(request, db)
    if not admin:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    rows = (
        db.execute(select(ErpOutbox).order_by(ErpOutbox.id.desc()).limit(200)).scalars().all()
    )
    return {
        "items": [
            {
                "id": row.id,
                "event": row.event,
                "status": row.status,
                "attempts": row.attempts,
                "last_error": row.last_error,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ]
    }


@router.post("/admin/erp/retry")
def erp_retry(request: Request, db: Session = Depends(get_db)):
    admin = require_superadmin(request, db)
    if not admin:
        return redirect_login()
    for row in (
        db.execute(select(ErpOutbox).where(ErpOutbox.status.in_(("failed", "pending"))))
        .scalars()
        .all()
    ):
        row.status = "pending"
        row.attempts = 0
        row.next_attempt_at = datetime.now()
    db.commit()
    delivered = erp.process_batch(db)
    audit_log(db, admin, "erp_retry", f"delivered {delivered}")
    return RedirectResponse(f"/admin/erp?saved=retried_{delivered}", status_code=303)
