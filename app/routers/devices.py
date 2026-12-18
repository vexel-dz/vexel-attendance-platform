import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime

from fastapi import APIRouter, Body, Depends, Form, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from auth import verify_password
from database import get_db
from face import best_match, face_scan, threshold as face_threshold
from main import client_ip, login_blocked, login_failed, login_succeeded, redirect_login, require_postmaster
from models import Attendance, DeviceEvent, DeviceKey, Employee, FaceSample
from services.punch import apply_punch

router = APIRouter()

# Hardware device API: fingerprint bridge, barcode terminal, turnstile...
# POST /api/device/punch  with header  X-Device-Key: <DEVICE_API_KEY>
# body: {"employee_code": "EMP-0001", "direction": "in" | "out", "at": "2026-12-16T08:30:00"}
# --------------------------------------------------------------------------
@router.post("/api/device/punch")
def device_punch(request: Request, payload: dict = Body(...), db: Session = Depends(get_db)):
    expected = os.environ.get("DEVICE_API_KEY", "")
    if not expected or not hmac.compare_digest(request.headers.get("x-device-key", ""), expected):
        return JSONResponse({"error": "unauthorized"}, status_code=401)

    code = str(payload.get("employee_code", "")).strip().upper()
    direction = str(payload.get("direction", "")).strip().lower()
    if direction not in ("in", "out"):
        return JSONResponse({"error": "direction must be 'in' or 'out'"}, status_code=422)

    employee = db.scalar(select(Employee).where(Employee.code == code))
    if not employee:
        return JSONResponse({"error": f"unknown employee code {code}"}, status_code=404)

    at = datetime.now()
    if payload.get("at"):
        try:
            at = datetime.fromisoformat(str(payload["at"]))
        except ValueError:
            return JSONResponse({"error": "invalid 'at' datetime"}, status_code=422)

    row = db.scalar(
        select(Attendance).where(
            Attendance.employee_id == employee.id, Attendance.work_date == at.date()
        )
    )
    stamp = at.time().replace(second=0, microsecond=0)
    open_session = db.scalar(
        select(Attendance).where(
            Attendance.employee_id == employee.id,
            Attendance.work_date == at.date(),
            Attendance.check_in.is_not(None),
            Attendance.check_out.is_(None),
        )
    )
    if direction == "in":
        if open_session is not None:
            return {"ok": True, "employee": employee.code, "direction": "in", "time": stamp.isoformat(), "duplicate": True}
        db.add(Attendance(employee_id=employee.id, work_date=at.date(), check_in=stamp, source="device"))
    else:
        if open_session is not None:
            open_session.check_out = stamp
        else:
            db.add(Attendance(employee_id=employee.id, work_date=at.date(), check_out=stamp, source="device"))
    db.add(DeviceEvent(kind="punch", detail=f"{employee.code} {direction}", ip=client_ip(request)))
    db.commit()
    return {"ok": True, "employee": employee.code, "direction": direction, "time": stamp.isoformat()}


@router.post("/api/device/register")
def device_register(request: Request, payload: dict = Body(...), db: Session = Depends(get_db)):
    """Bridges/devices announce themselves so the portal can show what is connected."""
    expected = os.environ.get("DEVICE_API_KEY", "")
    if not expected or not hmac.compare_digest(request.headers.get("x-device-key", ""), expected):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    name = str(payload.get("name", "device"))[:60]
    source = str(payload.get("source", "?"))[:20]
    port = str(payload.get("port", ""))[:60]
    db.add(DeviceEvent(kind="register", detail=f"{name} · {source} · {port}", ip=client_ip(request)))
    db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------


# ZKTeco devices - ADMS / push protocol (iclock)
# Configure on the device: Cloud Server / ADMS -> server IP 10.10.10.50,
# port 80 (or 443 with https), no path. The device pushes its attendance log
# here and the PIN is matched to the employee "device PIN".
# --------------------------------------------------------------------------
def _zkteco_allowed(sn: str) -> bool:
    allowed = os.environ.get("ZKTECO_ALLOWED_SNS", "").strip()
    return not allowed or sn in [s.strip() for s in allowed.split(",")]


@router.get("/iclock/cdata")
def iclock_handshake(request: Request, SN: str = ""):
    if not _zkteco_allowed(SN):
        return PlainTextResponse("OK")
    return PlainTextResponse(
        f"GET OPTION FROM: {SN}\n"
        "ErrorDelay=30\nDelay=10\nTransTimes=00:00;14:05\nTransInterval=1\n"
        "TransFlag=TransData AttLog\nTimeZone=1\nRealtime=1\nEncrypt=None"
    )


@router.get("/iclock/getrequest")
def iclock_getrequest():
    return PlainTextResponse("OK")


@router.post("/iclock/devicecmd")
def iclock_devicecmd():
    return PlainTextResponse("OK")


@router.post("/iclock/cdata")
async def iclock_attlog(request: Request, SN: str = "", table: str = "", db: Session = Depends(get_db)):
    body = (await request.body()).decode(errors="ignore")
    if not _zkteco_allowed(SN):
        db.add(DeviceEvent(kind="zkteco_blocked", detail=f"SN {SN}", ip=client_ip(request)))
        db.commit()
        return PlainTextResponse("OK")

    handled = 0
    if "ATTLOG" in (table or request.url.query).upper():
        for line in body.splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            pin, stamp_raw = parts[0].strip(), parts[1].strip()
            status = parts[2].strip() if len(parts) > 2 else ""
            employee = db.scalar(select(Employee).where(Employee.device_pin == pin))
            if not employee:
                continue
            try:
                at = datetime.strptime(stamp_raw, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
            row = db.scalar(
                select(Attendance).where(
                    Attendance.employee_id == employee.id, Attendance.work_date == at.date()
                )
            )
            if row is None:
                row = Attendance(employee_id=employee.id, work_date=at.date())
                db.add(row)
            direction = "in" if status == "0" else "out" if status == "1" else (
                "out" if row.check_in and not row.check_out else "in"
            )
            if direction == "in":
                row.check_in = at.time()
            else:
                row.check_out = at.time()
            row.source = "device"
            handled += 1
        db.add(DeviceEvent(kind="zkteco", detail=f"SN {SN}: {handled} punches", ip=client_ip(request)))
        db.commit()
    return PlainTextResponse("OK")


# --------------------------------------------------------------------------


def _device_key_ok(request: Request, db: Session) -> bool:
    provided = request.headers.get("x-device-key", "")
    if not provided:
        return False
    expected = os.environ.get("DEVICE_API_KEY", "")
    if expected and hmac.compare_digest(provided, expected):
        return True
    digest = hashlib.sha256(provided.encode()).hexdigest()
    key = db.scalar(select(DeviceKey).where(DeviceKey.key_hash == digest, DeviceKey.is_active))
    if key:
        key.last_seen = datetime.now()
        return True
    return False


@router.post("/api/device/face")
def device_face(request: Request, payload: dict = Body(...), db: Session = Depends(get_db)):
    """Identify an employee by face and punch - for the bridge container / camera devices."""
    if not _device_key_ok(request, db):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    images = payload.get("images") or []
    if not isinstance(images, list) or not images:
        return JSONResponse({"error": "image_invalid"}, status_code=422)
    histogram, err, _info = face_scan([str(i) for i in images])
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
    mode = str(payload.get("mode", "auto")).strip().lower()
    direction = apply_punch(db, employee_id, now.date(), stamp, mode, source="device")
    db.add(DeviceEvent(kind="face", detail=f"{employee.code} {direction}", ip=client_ip(request)))
    db.commit()
    return {
        "ok": True,
        "employee": employee.code,
        "name": employee.full_name,
        "direction": direction,
        "time": stamp.isoformat(),
        "distance": round(distance, 1),
    }


@router.post("/api/device/pin")
def device_pin(request: Request, payload: dict = Body(...), db: Session = Depends(get_db)):
    """Punch by PIN from a hardware keypad / bridge."""
    if not _device_key_ok(request, db):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    pin = str(payload.get("pin", "")).strip()
    mode = str(payload.get("mode", "auto")).strip().lower()
    if not pin:
        return JSONResponse({"error": "invalid_pin"}, status_code=401)
    limit_key = f"pin:{client_ip(request)}"
    if login_blocked(limit_key):
        return JSONResponse({"error": "too_many_attempts"}, status_code=429)
    employee = None
    for candidate in (
        db.execute(select(Employee).where(Employee.pin_hash.is_not(None), Employee.is_active))
        .scalars()
        .all()
    ):
        if candidate.pin_hash and verify_password(pin, candidate.pin_hash):
            employee = candidate
            break
    if not employee:
        login_failed(limit_key)
        return JSONResponse({"error": "invalid_pin"}, status_code=401)
    login_succeeded(limit_key)
    now = datetime.now()
    stamp = now.time().replace(second=0, microsecond=0)
    direction = apply_punch(db, employee.id, now.date(), stamp, mode, source="device")
    db.add(DeviceEvent(kind="pin", detail=f"{employee.code} {direction}", ip=client_ip(request)))
    db.commit()
    return {
        "ok": True,
        "employee": employee.code,
        "name": employee.full_name,
        "direction": direction,
        "time": stamp.isoformat(),
    }


@router.post("/admin/device-keys")
def device_key_create(request: Request, name: str = Form(...), db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    raw = "vxk_" + secrets.token_hex(20)
    db.add(DeviceKey(name=name.strip()[:50], key_hash=hashlib.sha256(raw.encode()).hexdigest()))
    db.commit()
    return RedirectResponse(f"/admin/devices?new_key={raw}", status_code=303)


@router.post("/admin/device-keys/{key_id}/toggle")
def device_key_toggle(key_id: int, request: Request, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    key = db.get(DeviceKey, key_id)
    if key:
        key.is_active = not key.is_active
        db.commit()
    return RedirectResponse("/admin/devices", status_code=303)
