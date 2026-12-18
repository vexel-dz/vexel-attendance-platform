import hashlib
import json
import os
import time as _time
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from auth import verify_password
from database import get_db
from face import best_match, face_histogram, threshold as face_threshold
from main import redirect_login, render, require_postmaster
from models import AppSetting, Attendance, Employee, FaceSample, KioskToken
from services.punch import apply_punch
from services.totp import STEP_SECONDS, code_at, seconds_left

router = APIRouter()

# Admin: kiosk terminal (badge / PIN / camera)
# --------------------------------------------------------------------------
@router.get("/kiosk", response_class=HTMLResponse)
def kiosk_page(request: Request, ok: str | None = None, err: str | None = None, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    if request.session.get("kiosk_locked"):
        return render(request, db, "kiosk_lock.html")
    last = (
        db.execute(select(Attendance).order_by(Attendance.work_date.desc()).limit(8))
        .scalars()
        .all()
    )
    return render(request, db, "kiosk.html", ok=ok, err=err, last=last)


@router.post("/kiosk/punch")
def kiosk_punch(
    request: Request,
    employee_code: str = Form(...),
    direction: str = Form(""),
    db: Session = Depends(get_db),
):
    if not require_postmaster(request, db):
        return redirect_login()
    scanned = employee_code.strip().upper()
    employee = db.scalar(
        select(Employee).where((Employee.code == scanned) | (Employee.device_pin == scanned))
    )
    if not employee:
        return RedirectResponse("/kiosk?err=unknown_code", status_code=303)

    now = datetime.now()
    stamp = now.time().replace(second=0, microsecond=0)
    open_session = db.scalar(
        select(Attendance).where(
            Attendance.employee_id == employee.id,
            Attendance.work_date == now.date(),
            Attendance.check_in.is_not(None),
            Attendance.check_out.is_(None),
        )
    )
    if direction == "in":
        if open_session is None:
            db.add(Attendance(employee_id=employee.id, work_date=now.date(), check_in=stamp, source="kiosk"))
        result = "in"
    elif direction == "out":
        if open_session:
            open_session.check_out = stamp
        result = "out"
    elif open_session:
        open_session.check_out = stamp
        result = "out"
    else:
        db.add(Attendance(employee_id=employee.id, work_date=now.date(), check_in=stamp, source="kiosk"))
        result = "in"
    db.commit()
    return RedirectResponse(f"/kiosk?ok={employee.code}&dir={result}", status_code=303)


@router.post("/kiosk/lock")
def kiosk_lock(request: Request):
    request.session["kiosk_locked"] = True
    return RedirectResponse("/kiosk", status_code=303)


@router.post("/kiosk/unlock")
def kiosk_unlock(request: Request, password: str = Form(...), db: Session = Depends(get_db)):
    user = require_postmaster(request, db)
    if not user:
        return redirect_login()
    if verify_password(password, user.password_hash):
        request.session.pop("kiosk_locked", None)
    return RedirectResponse("/kiosk", status_code=303)


@router.post("/kiosk/face")
def kiosk_face(
    request: Request,
    image: str = Form(...),
    direction: str = Form(""),
    db: Session = Depends(get_db),
):
    """Identify an employee from a camera frame and punch in/out (postmaster terminal)."""
    if not require_postmaster(request, db):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    histogram, err = face_histogram(image)
    if err:
        return JSONResponse({"error": err}, status_code=422)
    samples = [
        (s.employee_id, json.loads(s.vector))
        for s in db.execute(select(FaceSample)).scalars().all()
    ]
    if not samples:
        return JSONResponse({"error": "no_samples"}, status_code=404)
    employee_id, distance = best_match(histogram, samples, face_threshold())
    if not employee_id:
        return JSONResponse({"error": "no_match", "distance": round(distance, 1)}, status_code=404)

    employee = db.get(Employee, employee_id)
    now = datetime.now()
    stamp = now.time().replace(second=0, microsecond=0)
    open_session = db.scalar(
        select(Attendance).where(
            Attendance.employee_id == employee_id,
            Attendance.work_date == now.date(),
            Attendance.check_in.is_not(None),
            Attendance.check_out.is_(None),
        )
    )
    if direction == "in":
        if open_session is None:
            db.add(Attendance(employee_id=employee_id, work_date=now.date(), check_in=stamp, source="kiosk"))
        result = "in"
    elif direction == "out":
        if open_session:
            open_session.check_out = stamp
        result = "out"
    elif open_session:
        open_session.check_out = stamp
        result = "out"
    else:
        db.add(Attendance(employee_id=employee_id, work_date=now.date(), check_in=stamp, source="kiosk"))
        result = "in"
    db.commit()
    return {
        "ok": True,
        "employee": employee.code,
        "direction": result,
        "time": stamp.isoformat(),
        "distance": round(distance, 1),
    }


# --------------------------------------------------------------------------
# Kiosk device tokens, rotating TOTP QR, break and on-duty tracking
# --------------------------------------------------------------------------
def _kiosk_secret(db: Session) -> bytes:
    row = db.get(AppSetting, "kiosk_totp_secret")
    if row is None:
        value = os.urandom(32).hex()
        db.add(AppSetting(key="kiosk_totp_secret", value=value))
        db.commit()
        return bytes.fromhex(value)
    return bytes.fromhex(row.value)


def kiosk_token_ok(request: Request, db: Session) -> bool:
    provided = request.headers.get("x-kiosk-token", "")
    if not provided:
        return False
    digest = hashlib.sha256(provided.encode()).hexdigest()
    row = db.scalar(
        select(KioskToken).where(KioskToken.token_hash == digest, KioskToken.is_active)
    )
    if row is None:
        return False
    row.last_seen = datetime.now()
    db.commit()
    return True


@router.get("/kiosk/qr")
def kiosk_qr(request: Request, db: Session = Depends(get_db)):
    """Rotating 15s HMAC-SHA256 TOTP code for the kiosk QR fallback."""
    if not require_postmaster(request, db):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    secret = _kiosk_secret(db)
    now = int(_time.time())
    return {
        "code": code_at(secret, now),
        "seconds_left": seconds_left(now),
        "period": STEP_SECONDS,
    }


@router.post("/admin/kiosk-tokens")
def kiosk_token_create(
    request: Request,
    label: str = Form(...),
    db: Session = Depends(get_db),
):
    """Create a kiosk token. The raw token is returned exactly once."""
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    raw = os.urandom(24).hex()
    db.add(KioskToken(label=label.strip()[:60], token_hash=hashlib.sha256(raw.encode()).hexdigest()))
    db.commit()
    return {"ok": True, "label": label.strip(), "token": raw, "note": "store it in the kiosk browser; it is shown once"}


def _open_session(db: Session, employee_code: str) -> Attendance | None:
    employee = db.scalar(
        select(Employee).where(Employee.code == employee_code.strip().upper())
    )
    if not employee:
        return None
    return db.scalar(
        select(Attendance)
        .where(
            Attendance.employee_id == employee.id,
            Attendance.work_date == date.today(),
            Attendance.check_in.is_not(None),
            Attendance.check_out.is_(None),
        )
        .order_by(Attendance.id.desc())
    )


@router.post("/kiosk/break/start")
def kiosk_break_start(
    request: Request,
    employee_code: str = Form(...),
    db: Session = Depends(get_db),
):
    if not require_postmaster(request, db):
        return redirect_login()
    row = _open_session(db, employee_code)
    if row is None:
        return RedirectResponse("/kiosk?err=no_open_session", status_code=303)
    row.break_start = datetime.now().time().replace(second=0, microsecond=0)
    db.commit()
    return RedirectResponse("/kiosk?ok=break_start", status_code=303)


@router.post("/kiosk/break/end")
def kiosk_break_end(
    request: Request,
    employee_code: str = Form(...),
    db: Session = Depends(get_db),
):
    if not require_postmaster(request, db):
        return redirect_login()
    row = _open_session(db, employee_code)
    if row is None or row.break_start is None:
        return RedirectResponse("/kiosk?err=no_break", status_code=303)
    now = datetime.now()
    start = datetime.combine(now.date(), row.break_start)
    if now < start:
        start -= timedelta(days=1)  # break started before midnight
    row.break_seconds = (row.break_seconds or 0) + int((now - start).total_seconds())
    row.break_end = now.time().replace(second=0, microsecond=0)
    row.break_start = None
    db.commit()
    return RedirectResponse("/kiosk?ok=break_end", status_code=303)


@router.post("/kiosk/on-duty")
def kiosk_on_duty(
    request: Request,
    employee_code: str = Form(...),
    on: str = Form("1"),
    db: Session = Depends(get_db),
):
    """Field mission / external visit flag for the open session."""
    if not require_postmaster(request, db):
        return redirect_login()
    row = _open_session(db, employee_code)
    if row is None:
        return RedirectResponse("/kiosk?err=no_open_session", status_code=303)
    row.on_duty = on == "1"
    db.commit()
    return RedirectResponse("/kiosk?ok=on_duty", status_code=303)


# --------------------------------------------------------------------------
