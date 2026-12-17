import base64
import json
from datetime import date, datetime

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    UserVerificationRequirement,
)

from auth import verify_password
from database import get_db
from face import best_match, face_scan, threshold as face_threshold
from main import (
    DOMAIN,
    _serializer,
    ad_authenticate,
    api_user,
    apply_punch,
    audit_log,
    client_ip,
    format_hours,
    late_seconds,
    login_blocked,
    login_failed,
    login_succeeded,
    make_token,
    normalize_login,
    on_leave_today,
    overtime_seconds,
    report_rows,
    row_seconds,
    user_payload,
)
from models import Attendance, Employee, FaceSample, LeaveRequest, User, WebAuthnCredential

router = APIRouter()

# API v1 - used by the employee app (separate container / subdomain)
# --------------------------------------------------------------------------
@router.post("/api/v1/login")
def api_login(payload: dict = Body(...), db: Session = Depends(get_db)):
    email = normalize_login(str(payload.get("email", "")))
    password = str(payload.get("password", ""))
    user = db.scalar(select(User).where(User.email == email))
    valid = bool(user and user.is_active and verify_password(password, user.password_hash))
    if not valid and ad_authenticate(email, password) and user:
        valid = True
    if not valid or user is None:
        return JSONResponse({"error": "invalid_credentials"}, status_code=401)
    audit_log(db, user, "api_login")
    return {"token": make_token(user), "user": user_payload(user)}


@router.get("/api/v1/me")
def api_me(request: Request, db: Session = Depends(get_db)):
    user = api_user(request, db)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    today_rows = []
    if user.employee_id:
        today_rows = (
            db.execute(
                select(Attendance)
                .where(
                    Attendance.employee_id == user.employee_id,
                    Attendance.work_date == date.today(),
                )
                .order_by(Attendance.check_in)
            )
            .scalars()
            .all()
        )
    return {
        "user": user_payload(user),
        "today": [
            {
                "date": r.work_date.isoformat(),
                "check_in": r.check_in.isoformat() if r.check_in else None,
                "check_out": r.check_out.isoformat() if r.check_out else None,
                "worked": format_hours(row_seconds(r)),
            }
            for r in today_rows
        ],
        "open": any(r.check_in and not r.check_out for r in today_rows),
    }


def _api_punch(request: Request, db: Session, direction: str):
    user = api_user(request, db)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    if not user.employee_id:
        return JSONResponse({"error": "no employee record"}, status_code=409)
    if on_leave_today(db, user.employee_id):
        return JSONResponse({"error": "on_leave"}, status_code=409)

    now = datetime.now()
    stamp = now.time().replace(second=0, microsecond=0)
    open_session = db.scalar(
        select(Attendance).where(
            Attendance.employee_id == user.employee_id,
            Attendance.work_date == now.date(),
            Attendance.check_in.is_not(None),
            Attendance.check_out.is_(None),
        )
    )
    if direction == "in":
        if open_session is None:
            db.add(Attendance(employee_id=user.employee_id, work_date=now.date(), check_in=stamp, source="self", created_by=user.id))
            db.commit()
    else:
        if open_session:
            open_session.check_out = stamp
            db.commit()
    return {"ok": True, "direction": direction, "time": stamp.isoformat()}


@router.post("/api/v1/attendance/checkin")
def api_checkin(request: Request, db: Session = Depends(get_db)):
    return _api_punch(request, db, "in")


@router.post("/api/v1/attendance/checkout")
def api_checkout(request: Request, db: Session = Depends(get_db)):
    return _api_punch(request, db, "out")


@router.post("/api/v1/attendance/scan")
def api_scan(request: Request, payload: dict = Body(...), db: Session = Depends(get_db)):
    """Punch by scanning a badge QR, confirmed with the employee's unique PIN.

    Employees can only punch for themselves; postmaster/manager for anyone.
    """
    user = api_user(request, db)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    code = str(payload.get("code", "")).strip().upper()
    pin = str(payload.get("pin", "")).strip()
    target = db.scalar(select(Employee).where(Employee.code == code))
    if not target:
        return JSONResponse({"error": "unknown_code"}, status_code=404)
    if user.role == "employee" and target.id != user.employee_id:
        return JSONResponse({"error": "forbidden"}, status_code=403)

    limit_key = f"pin:{client_ip(request)}"
    if login_blocked(limit_key):
        return JSONResponse({"error": "too_many_attempts"}, status_code=429)
    # Badge punches are unlocked with the password of the staff account
    # operating the terminal (dynamic: always the current password).
    if not verify_password(pin, user.password_hash):
        login_failed(limit_key)
        return JSONResponse({"error": "invalid_password", "employee": target.code}, status_code=401)
    login_succeeded(limit_key)

    now = datetime.now()
    stamp = now.time().replace(second=0, microsecond=0)
    mode = str(payload.get("mode", "auto")).strip().lower()
    direction = apply_punch(db, target.id, now.date(), stamp, mode, source="kiosk")
    db.commit()
    return {"ok": True, "employee": target.code, "direction": direction, "time": stamp.isoformat()}


@router.get("/api/v1/employees")
def api_employees(request: Request, db: Session = Depends(get_db)):
    if not api_user(request, db):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    employees = (
        db.execute(
            select(Employee)
            .where(Employee.is_active)
            .order_by(Employee.last_name, Employee.first_name)
        )
        .scalars()
        .all()
    )
    return {"employees": [{"code": e.code, "full_name": e.full_name} for e in employees]}


@router.post("/api/v1/attendance/pin")
def api_pin_punch(request: Request, payload: dict = Body(...), db: Session = Depends(get_db)):
    """Punch identified by the personal PIN (no employee selection needed)."""
    if not api_user(request, db):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    code = str(payload.get("employee_code", "")).strip().upper()
    pin = str(payload.get("pin", "")).strip()
    mode = str(payload.get("mode", "auto")).strip().lower()
    if mode not in ("auto", "in", "out"):
        mode = "auto"
    if not pin:
        return JSONResponse({"error": "invalid_pin"}, status_code=401)

    limit_key = f"pin:{client_ip(request)}"
    if login_blocked(limit_key):
        return JSONResponse({"error": "too_many_attempts"}, status_code=429)

    if code:
        candidates = [db.scalar(select(Employee).where(Employee.code == code))]
    else:
        candidates = (
            db.execute(select(Employee).where(Employee.pin_hash.is_not(None), Employee.is_active))
            .scalars()
            .all()
        )
    employee = None
    for candidate in candidates:
        if candidate and candidate.pin_hash and verify_password(pin, candidate.pin_hash):
            employee = candidate
            break
    if not employee:
        login_failed(limit_key)
        return JSONResponse({"error": "invalid_pin"}, status_code=401)
    login_succeeded(limit_key)

    if on_leave_today(db, employee.id):
        return JSONResponse({"error": "on_leave", "employee": employee.code}, status_code=409)

    now = datetime.now()
    stamp = now.time().replace(second=0, microsecond=0)
    direction = apply_punch(db, employee.id, now.date(), stamp, mode, source="kiosk")
    db.commit()
    return {
        "ok": True,
        "employee": employee.code,
        "name": employee.full_name,
        "direction": direction,
        "time": stamp.isoformat(),
    }


@router.post("/api/v1/attendance/face")
def api_face_punch(request: Request, payload: dict = Body(...), db: Session = Depends(get_db)):
    """Identify a face and punch.

    Employees can only punch for themselves; postmaster/manager operate the
    pointage terminal, so their scan identifies any enrolled employee.
    """
    user = api_user(request, db)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    images = payload.get("images") or []
    if not isinstance(images, list) or not images:
        return JSONResponse({"error": "image_invalid"}, status_code=422)
    histogram, err, _info = face_scan([str(i) for i in images])
    if err:
        return JSONResponse({"error": err}, status_code=422)

    query = select(FaceSample)
    if user.role == "employee":
        if not user.employee_id:
            return JSONResponse({"error": "no employee record"}, status_code=409)
        query = query.where(FaceSample.employee_id == user.employee_id)
    samples = [
        (s.employee_id, json.loads(s.vector)) for s in db.execute(query).scalars().all()
    ]
    if not samples:
        return JSONResponse({"error": "no_samples"}, status_code=404)
    employee_id, distance = best_match(histogram, samples, face_threshold())
    if not employee_id:
        return JSONResponse({"error": "no_match", "distance": round(distance, 1)}, status_code=404)

    employee = db.get(Employee, employee_id)
    if on_leave_today(db, employee.id):
        return JSONResponse({"error": "on_leave", "employee": employee.code}, status_code=409)

    now = datetime.now()
    stamp = now.time().replace(second=0, microsecond=0)
    mode = str(payload.get("mode", "auto")).strip().lower()
    direction = apply_punch(
        db,
        employee_id,
        now.date(),
        stamp,
        mode,
        source="self" if user.role == "employee" else "kiosk",
        created_by=user.id,
    )
    db.commit()
    return {
        "ok": True,
        "employee": employee.code,
        "direction": direction,
        "time": stamp.isoformat(),
        "distance": round(distance, 1),
    }


# --------------------------------------------------------------------------
# WebAuthn fingerprint / passkey (browser sensor)
# --------------------------------------------------------------------------
RP_NAME = "Vexel Soft"


def _b64url_decode(value: str) -> bytes:
    value += "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value)


def _origin_allowed(origin: str) -> bool:
    return origin in {f"https://{DOMAIN}", f"https://pointage.{DOMAIN}"}


@router.post("/api/v1/webauthn/register/options")
def webauthn_register_options(request: Request, db: Session = Depends(get_db)):
    user = api_user(request, db)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    existing = (
        db.execute(select(WebAuthnCredential).where(WebAuthnCredential.user_id == user.id))
        .scalars()
        .all()
    )
    options = generate_registration_options(
        rp_id=DOMAIN,
        rp_name=RP_NAME,
        user_id=str(user.id).encode(),
        user_name=user.email,
        user_display_name=user.employee.full_name if user.employee else user.email,
        exclude_credentials=[
            PublicKeyCredentialDescriptor(id=_b64url_decode(c.credential_id)) for c in existing
        ],
        authenticator_selection=AuthenticatorSelectionCriteria(
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        timeout=60000,
    )
    token = _serializer.dumps({"challenge": base64.b64encode(options.challenge).decode()})
    return {"options": json.loads(options_to_json(options)), "challenge_token": token}


@router.post("/api/v1/webauthn/register/verify")
def webauthn_register_verify(request: Request, payload: dict = Body(...), db: Session = Depends(get_db)):
    user = api_user(request, db)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    origin = str(payload.get("origin", ""))
    if not _origin_allowed(origin):
        return JSONResponse({"error": "bad_origin"}, status_code=400)
    try:
        data = _serializer.loads(str(payload.get("challenge_token", "")), max_age=300)
        verified = verify_registration_response(
            credential=payload.get("credential"),
            expected_challenge=base64.b64decode(data["challenge"]),
            expected_origin=origin,
            expected_rp_id=DOMAIN,
            require_user_verification=True,
        )
    except Exception as exc:  # noqa: BLE001 - report as a stable error code
        return JSONResponse({"error": "webauthn_failed", "detail": str(exc)[:200]}, status_code=400)
    credential = payload.get("credential") or {}
    db.add(
        WebAuthnCredential(
            user_id=user.id,
            credential_id=str(credential.get("id", "")),
            public_key=base64.b64encode(verified.credential_public_key).decode(),
            sign_count=verified.sign_count,
        )
    )
    db.commit()
    audit_log(db, user, "webauthn_register")
    return {"ok": True}


@router.post("/api/v1/webauthn/login/options")
def webauthn_login_options(request: Request, db: Session = Depends(get_db)):
    user = api_user(request, db)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    credentials = (
        db.execute(select(WebAuthnCredential).where(WebAuthnCredential.user_id == user.id))
        .scalars()
        .all()
    )
    if not credentials:
        return JSONResponse({"error": "no_credentials"}, status_code=404)
    options = generate_authentication_options(
        rp_id=DOMAIN,
        allow_credentials=[
            PublicKeyCredentialDescriptor(id=_b64url_decode(c.credential_id)) for c in credentials
        ],
        user_verification=UserVerificationRequirement.REQUIRED,
        timeout=60000,
    )
    token = _serializer.dumps({"challenge": base64.b64encode(options.challenge).decode()})
    return {"options": json.loads(options_to_json(options)), "challenge_token": token}


@router.post("/api/v1/webauthn/login/verify")
def webauthn_login_verify(request: Request, payload: dict = Body(...), db: Session = Depends(get_db)):
    user = api_user(request, db)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    origin = str(payload.get("origin", ""))
    if not _origin_allowed(origin):
        return JSONResponse({"error": "bad_origin"}, status_code=400)
    credential = payload.get("credential") or {}
    stored = db.scalar(
        select(WebAuthnCredential).where(
            WebAuthnCredential.user_id == user.id,
            WebAuthnCredential.credential_id == str(credential.get("id", "")),
        )
    )
    if not stored:
        return JSONResponse({"error": "unknown_credential"}, status_code=404)
    try:
        data = _serializer.loads(str(payload.get("challenge_token", "")), max_age=300)
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=base64.b64decode(data["challenge"]),
            expected_origin=origin,
            expected_rp_id=DOMAIN,
            credential_public_key=base64.b64decode(stored.public_key),
            credential_current_sign_count=stored.sign_count,
            require_user_verification=True,
        )
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": "webauthn_failed", "detail": str(exc)[:200]}, status_code=400)
    stored.sign_count = verified.new_sign_count
    db.commit()

    if not user.employee_id:
        return JSONResponse({"error": "no employee record"}, status_code=409)
    now = datetime.now()
    stamp = now.time().replace(second=0, microsecond=0)
    mode = str(payload.get("mode", "auto")).strip().lower()
    direction = apply_punch(db, user.employee_id, now.date(), stamp, mode, source="self", created_by=user.id)
    db.commit()
    audit_log(db, user, "fingerprint_punch", direction)
    return {"ok": True, "direction": direction, "time": stamp.isoformat()}


@router.get("/api/v1/attendance/me")
def api_my_attendance(request: Request, dfrom: str | None = None, dto: str | None = None, db: Session = Depends(get_db)):
    user = api_user(request, db)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    if not user.employee_id:
        return {"rows": [], "totals": {"worked": "0h 00m", "late": "0h 00m", "overtime": "0h 00m"}}
    start = date.fromisoformat(dfrom) if dfrom else date.today().replace(day=1)
    end = date.fromisoformat(dto) if dto else date.today()
    rows, totals = report_rows(db, user.employee_id, start, end)
    return {
        "dfrom": start.isoformat(),
        "dto": end.isoformat(),
        "rows": [
            {
                "date": r.work_date.isoformat(),
                "check_in": r.check_in.isoformat() if r.check_in else None,
                "check_out": r.check_out.isoformat() if r.check_out else None,
                "worked": format_hours(row_seconds(r)),
                "late": format_hours(late_seconds(r)),
                "overtime": format_hours(overtime_seconds(r)),
            }
            for r in rows
        ],
        "totals": {
            "worked": format_hours(totals["worked"]),
            "late": format_hours(totals["late"]),
            "overtime": format_hours(totals["overtime"]),
        },
    }


# --------------------------------------------------------------------------
