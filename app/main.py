import base64
import calendar
import csv
import hashlib
import io
import json
import logging
import os
import re
import smtplib
import ssl
import threading
import time as _time
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from email.message import EmailMessage
from pathlib import Path

import pyotp
import qrcode
import qrcode.image.svg
from fastapi import Body, Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pypdf import PdfReader
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware
from weasyprint import HTML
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

from auth import hash_password, verify_password
from database import SessionLocal, engine, get_db
from face import best_match, face_histogram, face_scan, threshold as face_threshold
from config import BASE_DIR, DOMAIN, SECRET_KEY, WORK_END, WORK_START
from i18n import LANGS, is_rtl, translator
from models import Attendance, AuditLog, Base, DeviceEvent, Employee, FaceSample, Holiday, LeaveRequest, Notification, Shift, User, WebAuthnCredential
from services.punch import (apply_punch, expected_seconds, format_hours, format_signed, late_seconds, overtime_seconds, row_seconds)


app = FastAPI(title="Vexel Attendance Portal", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    max_age=60 * 60 * 24 * 30,
)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
_serializer = URLSafeTimedSerializer(SECRET_KEY, salt="api-token")

# Login rate limiting (in-memory, per client IP + email)
_login_failures: dict[str, list[float]] = defaultdict(list)
_login_lock = threading.Lock()
MAX_LOGIN_FAILURES = 6
LOGIN_WINDOW_SECONDS = 300


def login_blocked(key: str) -> bool:
    now = _time.time()
    with _login_lock:
        attempts = [a for a in _login_failures[key] if now - a < LOGIN_WINDOW_SECONDS]
        _login_failures[key] = attempts
        return len(attempts) >= MAX_LOGIN_FAILURES


def login_failed(key: str) -> None:
    with _login_lock:
        _login_failures[key].append(_time.time())


def login_succeeded(key: str) -> None:
    with _login_lock:
        _login_failures.pop(key, None)


def client_ip(request: Request) -> str:
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "")


def normalize_login(value: str) -> str:
    """Accept 'postmaster' as well as 'postmaster@vexel-soft.dz'."""
    value = value.strip().lower()
    if value and "@" not in value:
        value = f"{value}@{os.environ.get('LOGIN_DOMAIN', DOMAIN)}"
    return value


def queue_mailbox(email: str, password: str) -> None:
    """Create the mailbox through the mail-admin HTTP API (same credentials as the portal)."""
    _mail_admin_request("/mailbox", {"email": email, "password": password, "quota": "1G"})


def sync_mailbox_password(email: str, password: str) -> None:
    """Keep the webmail password in sync with the portal password."""
    _mail_admin_request("/mailbox/password", {"email": email, "password": password})


def _mail_admin_request(path: str, payload: dict) -> None:
    url = os.environ.get("MAIL_ADMIN_URL", "").strip()
    key = os.environ.get("MAIL_ADMIN_KEY", "").strip()
    if not url or not key:
        return
    try:
        import urllib.request

        req = urllib.request.Request(
            url.rstrip("/") + path,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "X-Api-Key": key},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=120)
    except Exception:
        pass


@app.middleware("http")
async def setup_guard(request: Request, call_next):
    # First run: no postmaster exists yet -> force the setup page.
    path = request.url.path
    if not path.startswith(("/setup", "/static", "/api/health", "/ca.crt")):
        with SessionLocal() as db:
            has_admin = (
                db.scalar(select(func.count(User.id)).where(User.role == "postmaster")) or 0
            )
        if not has_admin:
            return RedirectResponse("/setup", status_code=303)
    return await call_next(request)


@app.middleware("http")
async def origin_guard(request: Request, call_next):
    # Simple CSRF defense for browser form posts: reject cross-origin POSTs.
    if request.method == "POST" and not request.url.path.startswith("/api/"):
        origin = request.headers.get("origin") or request.headers.get("referer") or ""
        host = request.headers.get("host", "")
        if origin and host and host not in origin:
            return JSONResponse({"error": "cross-origin request blocked"}, status_code=403)
    return await call_next(request)


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("vexel")


@app.middleware("http")
async def log_requests(request: Request, call_next):
    started = _time.time()
    response = await call_next(request)
    logger.info(
        "%s %s %s %.0fms",
        request.method,
        request.url.path,
        response.status_code,
        (_time.time() - started) * 1000,
    )
    return response


# --------------------------------------------------------------------------
# Startup / seed
# --------------------------------------------------------------------------
def seed_postmaster() -> None:
    """No-op: the postmaster is created from the first-run /setup page."""
    return


@app.on_event("startup")
def on_startup() -> None:
    if os.environ.get("DIGEST_ENABLED", "1") == "1":
        threading.Thread(target=digest_loop, daemon=True).start()
    import erp as erp_engine

    erp_engine.spawn_worker()
    if os.environ.get("ANVIL_RPC_URL"):
        from services import anchor as anchor_service

        anchor_service.spawn_worker()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def current_user(request: Request, db: Session) -> User | None:
    uid = request.session.get("uid")
    if not uid:
        return None
    user = db.get(User, uid)
    return user if user and user.is_active else None


def render(request: Request, db: Session, name: str, **extra) -> HTMLResponse:
    user = current_user(request, db)
    lang = request.session.get("lang") or (user.locale if user else "fr")
    context = {
        "request": request,
        "user": user,
        "lang": lang,
        "rtl": is_rtl(lang),
        "langs": LANGS,
        "t": translator(lang),
        "webmail_url": os.environ.get("WEBMAIL_URL", f"https://mail.{DOMAIN}"),
        "netdata_url": os.environ.get("NETDATA_URL", f"https://netdata.{DOMAIN}"),
        "employee_app_url": os.environ.get("EMPLOYEE_APP_URL", f"https://pointage.{DOMAIN}"),
        "domain": DOMAIN,
        "year": date.today().year,
    }
    if user:
        context["unread_count"] = (
            db.scalar(
                select(func.count(Notification.id)).where(
                    Notification.user_id == user.id, Notification.read_at.is_(None)
                )
            )
            or 0
        )
    context.update(extra)
    return templates.TemplateResponse(request, name, context)


def redirect_login() -> RedirectResponse:
    return RedirectResponse("/login", status_code=303)


# 5-tier RBAC groups (legacy roles kept so existing accounts keep working).
ROLE_GROUP_SUPERADMIN = {"postmaster", "SuperAdmin"}
ROLE_GROUP_HR = {"postmaster", "SuperAdmin", "manager", "HRAdmin"}
ROLE_GROUP_APPROVER = ROLE_GROUP_HR | {"DeptSupervisor"}
ROLE_GROUP_PAYROLL = ROLE_GROUP_HR | {"PayrollOfficer"}
ROLE_GROUP_MEMBER = {"employee", "Member"}
ROLE_GROUP_STAFF = ROLE_GROUP_APPROVER | {"PayrollOfficer"}
ROLE_CHOICES = [
    "postmaster",
    "SuperAdmin",
    "manager",
    "HRAdmin",
    "DeptSupervisor",
    "PayrollOfficer",
    "employee",
    "Member",
]

ADMIN_ONLY_PREFIXES = (
    "/admin/employees",
    "/admin/users",
    "/admin/shifts",
    "/admin/holidays",
    "/admin/audit",
    "/admin/devices",
)


def is_superadmin(user: User | None) -> bool:
    return bool(user and user.role in ROLE_GROUP_SUPERADMIN)


def is_staff(user: User | None) -> bool:
    return bool(user and user.role in ROLE_GROUP_STAFF)


def is_approver(user: User | None) -> bool:
    return bool(user and user.role in ROLE_GROUP_APPROVER)


def is_payroll(user: User | None) -> bool:
    return bool(user and user.role in ROLE_GROUP_PAYROLL)


def is_member(user: User | None) -> bool:
    return bool(user and user.role in ROLE_GROUP_MEMBER)


def department_scope(user: User | None) -> str | None:
    """Department a DeptSupervisor is scoped to (None = unrestricted)."""
    if user and user.role == "DeptSupervisor":
        return user.department_scope
    return None


def require_postmaster(request: Request, db: Session) -> User | None:
    """Staff access: super admins everything; HR/approvers/payroll except admin-only sections."""
    user = current_user(request, db)
    if not user:
        return None
    if user.role in ROLE_GROUP_SUPERADMIN:
        return user
    if user.role in ROLE_GROUP_STAFF:
        if not any(request.url.path.startswith(prefix) for prefix in ADMIN_ONLY_PREFIXES):
            return user
    return None


def require_superadmin(request: Request, db: Session) -> User | None:
    user = current_user(request, db)
    return user if is_superadmin(user) else None


# Pending face scans (in memory, short lived): user id -> (timestamp, histogram)
_face_pending: dict[int, tuple[float, list]] = {}


def pop_pending_face(user: User | None) -> list | None:
    if not user:
        return None
    entry = _face_pending.pop(user.id, None)
    if not entry:
        return None
    at, histogram = entry
    if _time.time() - at > 600:
        return None
    return histogram


templates.env.filters["hours"] = lambda row: format_hours(row_seconds(row))
templates.env.filters["late_hours"] = lambda row: format_hours(late_seconds(row))
templates.env.filters["overtime_hours"] = lambda row: format_hours(overtime_seconds(row))
templates.env.filters["hhmm"] = lambda value: value.strftime("%H:%M") if value else "-"


def next_employee_code(db: Session) -> str:
    last = db.scalar(select(func.max(Employee.id))) or 0
    return "EMP-%04d" % (last + 1)


def report_rows(db: Session, employee_id: int, dfrom: date, dto: date):
    rows = (
        db.execute(
            select(Attendance)
            .where(
                Attendance.employee_id == employee_id,
                Attendance.work_date >= dfrom,
                Attendance.work_date <= dto,
            )
            .order_by(Attendance.work_date)
        )
        .scalars()
        .all()
    )
    totals = {
        "worked": sum(row_seconds(r) for r in rows),
        "late": sum(late_seconds(r) for r in rows),
        "overtime": sum(overtime_seconds(r) for r in rows),
    }
    return rows, totals


def leave_balance(db: Session, employee_id: int) -> tuple[int, int, int]:
    """Return (balance, used_days, entitlement) for the current year."""
    year = date.today().year
    approved = (
        db.execute(
            select(LeaveRequest).where(
                LeaveRequest.employee_id == employee_id,
                LeaveRequest.status == "approved",
                LeaveRequest.date_from >= date(year, 1, 1),
            )
        )
        .scalars()
        .all()
    )
    used = sum(l.days for l in approved)
    entitlement = int(os.environ.get("LEAVE_DAYS", "30"))
    return entitlement - used, used, entitlement


def on_leave_today(db: Session, employee_id: int) -> bool:
    today = date.today()
    return (
        db.scalar(
            select(LeaveRequest).where(
                LeaveRequest.employee_id == employee_id,
                LeaveRequest.status == "approved",
                LeaveRequest.date_from <= today,
                LeaveRequest.date_to >= today,
            )
        )
        is not None
    )


GENESIS_HASH = "0" * 64


def audit_chain_hash(prev_hash: str, at: str, action: str, detail: str) -> str:
    payload = f"{prev_hash}|{at}|{action}|{detail}"
    return hashlib.sha256(payload.encode()).hexdigest()


def audit_log(db: Session, user: User | None, action: str, detail: str | None = None) -> None:
    """Append one entry to the tamper-evident audit hash chain."""
    prev = (
        db.scalar(
            select(AuditLog.hash)
            .where(AuditLog.hash.is_not(None))
            .order_by(AuditLog.id.desc())
            .limit(1)
        )
        or GENESIS_HASH
    )
    at = datetime.now()
    entry = AuditLog(
        at=at,
        user_id=user.id if user else None,
        action=action,
        detail=detail,
        prev_hash=prev,
    )
    entry.hash = audit_chain_hash(prev, at.isoformat(), action, detail or "")
    db.add(entry)
    db.commit()


def verify_audit_chain(db: Session) -> tuple[bool, int, int | None]:
    """Recompute the chain; legacy pre-chain rows (hash NULL) are skipped.

    Returns (ok, checked_entries, first_bad_id).
    """
    rows = (
        db.execute(select(AuditLog).where(AuditLog.hash.is_not(None)).order_by(AuditLog.id))
        .scalars()
        .all()
    )
    if not rows:
        return True, 0, None
    prev = rows[0].prev_hash or GENESIS_HASH
    checked = 0
    for row in rows:
        if row.prev_hash != prev:
            return False, checked, row.id
        expected = audit_chain_hash(prev, row.at.isoformat(), row.action, row.detail or "")
        if row.hash != expected:
            return False, checked, row.id
        prev = row.hash
        checked += 1
    return True, checked, None


def notify(db: Session, user_id: int | None, text: str, link: str | None = None) -> None:
    if not user_id:
        return
    db.add(Notification(user_id=user_id, text=text, link=link))


def send_mail(to_addr: str | None, subject: str, body: str) -> None:
    """Best-effort email notification through the local mail server."""
    host = os.environ.get("SMTP_HOST", "")
    if not host or not to_addr:
        return
    try:
        msg = EmailMessage()
        msg["From"] = os.environ.get("SMTP_FROM", f"postmaster@{DOMAIN}")
        msg["To"] = to_addr
        msg["Subject"] = subject
        msg.set_content(body)
        with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587")), timeout=5) as smtp:
            smtp.starttls(context=ssl._create_unverified_context())
            smtp.send_message(msg)
    except Exception:
        pass  # never block the request on mail delivery


def digest_loop() -> None:
    """Send one summary email per day at DIGEST_HOUR (best effort)."""
    last_sent = None
    while True:
        try:
            now = datetime.now()
            hour = int(os.environ.get("DIGEST_HOUR", "17"))
            if now.hour == hour and last_sent != now.date():
                last_sent = now.date()
                with SessionLocal() as db:
                    rows = (
                        db.execute(select(Attendance).where(Attendance.work_date == now.date()))
                        .scalars()
                        .all()
                    )
                    open_rows = [r for r in rows if r.check_in and not r.check_out]
                    late = sum(1 for r in rows if late_seconds(r) > 0)
                    pending = (
                        db.scalar(
                            select(func.count(LeaveRequest.id)).where(LeaveRequest.status == "pending")
                        )
                        or 0
                    )
                lines = [
                    f"Vexel daily digest - {now.date()}",
                    f"Punches today: {len(rows)}",
                    f"Open sessions (no check-out): {len(open_rows)}",
                    f"Late arrivals: {late}",
                    f"Pending leave requests: {pending}",
                ]
                send_mail(os.environ.get("ADMIN_EMAIL"), "[Vexel] Daily digest", "\n".join(lines))
                if now.day == 1:
                    try:
                        with SessionLocal() as db:
                            prev_last = now.date().replace(day=1) - timedelta(days=1)
                            prev_first = prev_last.replace(day=1)
                            employees = db.execute(select(Employee)).scalars().all()
                            report = [f"Monthly report {prev_first} -> {prev_last}"]
                            for emp in employees:
                                _rows, tot = report_rows(db, emp.id, prev_first, prev_last)
                                report.append(
                                    f"{emp.code} {emp.full_name}: worked {format_hours(tot['worked'])}, "
                                    f"late {format_hours(tot['late'])}, overtime {format_hours(tot['overtime'])}"
                                )
                        send_mail(os.environ.get("ADMIN_EMAIL"), "[Vexel] Monthly report", "\n".join(report))
                    except Exception:
                        pass
        except Exception:
            pass
        _time.sleep(60)


def qr_svg(data: str) -> str:
    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage)
    return img.to_string().decode("utf-8")


def ad_authenticate(email: str, password: str) -> bool:
    """Optional Active Directory / LDAP bind. Disabled unless AD_SERVER is set."""
    server_url = os.environ.get("AD_SERVER", "").strip()
    if not server_url or not password:
        return False
    try:
        from ldap3 import Connection, Server

        conn = Connection(Server(server_url, connect_timeout=5), user=email, password=password, auto_bind=True)
        conn.unbind()
        return True
    except Exception:
        return False


def make_token(user: User) -> str:
    return _serializer.dumps({"uid": user.id, "role": user.role})


def read_token(token: str) -> dict | None:
    try:
        return _serializer.loads(token, max_age=60 * 60 * 24 * 30)
    except (BadSignature, SignatureExpired):
        return None


def api_user(request: Request, db: Session) -> User | None:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    data = read_token(header[7:].strip())
    if not data:
        return None
    user = db.get(User, data.get("uid"))
    return user if user and user.is_active else None


def user_payload(user: User) -> dict:
    employee = user.employee
    return {
        "email": user.email,
        "role": user.role,
        "locale": user.locale,
        "employee": (
            {
                "id": employee.id,
                "code": employee.code,
                "full_name": employee.full_name,
                "position": employee.position,
                "department": employee.department,
            }
            if employee
            else None
        ),
    }


# --------------------------------------------------------------------------
# Health (for monitoring)
# --------------------------------------------------------------------------
@app.get("/api/health")
def health():
    return {"status": "ok", "service": "attendance-portal"}


@app.get("/sw.js")
def service_worker():
    return FileResponse(
        BASE_DIR / "static" / "sw.js",
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )


# --------------------------------------------------------------------------
# Live attendance wall (postmaster) - auto-refreshing status board
# --------------------------------------------------------------------------
# First-run setup: create the postmaster (super admin)
# --------------------------------------------------------------------------
@app.get("/setup", response_class=HTMLResponse)
def setup_page(request: Request, db: Session = Depends(get_db)):
    if db.scalar(select(func.count(User.id)).where(User.role == "postmaster")):
        return RedirectResponse("/login", status_code=303)
    return render(request, db, "setup.html", error=None)


@app.post("/setup")
def setup_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    if db.scalar(select(func.count(User.id)).where(User.role == "postmaster")):
        return RedirectResponse("/login", status_code=303)
    email = email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        return render(request, db, "setup.html", error="email_invalid")
    if len(password) < 8:
        return render(request, db, "setup.html", error="password_short")
    db.add(
        User(
            email=email,
            password_hash=hash_password(password),
            role="postmaster",
            locale="fr",
            is_active=True,
        )
    )
    db.commit()
    return RedirectResponse("/login", status_code=303)


# --------------------------------------------------------------------------
# Dashboard
# --------------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, dept: str | None = None, on_leave: int = 0, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect_login()

    if is_staff(user):
        scope = department_scope(user)
        employee_count_query = select(func.count(Employee.id))
        if scope:
            employee_count_query = employee_count_query.where(Employee.department == scope)
        employee_count = db.scalar(employee_count_query) or 0
        today_rows = (
            db.execute(select(Attendance).where(Attendance.work_date == date.today()))
            .scalars()
            .all()
        )
        departments = [
            d for d in db.execute(select(Employee.department).distinct()).scalars().all() if d
        ]
        if scope:
            departments = [d for d in departments if d == scope]
        if dept:
            today_rows = [r for r in today_rows if r.employee.department == dept]
        if scope:
            today_rows = [r for r in today_rows if r.employee and r.employee.department == scope]
        open_count = sum(1 for r in today_rows if r.check_in and not r.check_out)
        late_count = sum(1 for r in today_rows if late_seconds(r) > 0)
        pending_leaves = (
            db.scalar(select(func.count(LeaveRequest.id)).where(LeaveRequest.status == "pending")) or 0
        )
        anomalies = []
        week_ago = date.today() - timedelta(days=7)
        open_old = (
            db.execute(
                select(Attendance).where(
                    Attendance.check_in.is_not(None),
                    Attendance.check_out.is_(None),
                    Attendance.work_date < date.today(),
                    Attendance.work_date >= week_ago,
                )
            )
            .scalars()
            .all()
        )
        if open_old:
            anomalies.append({"key": "missing_checkout", "count": len(open_old), "name": None})
        late_counts = defaultdict(int)
        for row in db.execute(select(Attendance).where(Attendance.work_date >= week_ago)).scalars().all():
            if late_seconds(row) > 0:
                late_counts[row.employee_id] += 1
        for employee_id, count in late_counts.items():
            if count >= 3:
                emp = db.get(Employee, employee_id)
                anomalies.append(
                    {"key": "late_streak", "count": count, "name": emp.full_name if emp else str(employee_id)}
                )
        return render(
            request,
            db,
            "dashboard.html",
            employee_count=employee_count,
            today_rows=today_rows,
            open_count=open_count,
            late_count=late_count,
            pending_leaves=pending_leaves,
            anomalies=anomalies,
            departments=departments,
            dept=dept,
            today=date.today(),
        )

    today_rows = []
    rows = []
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
        rows = (
            db.execute(
                select(Attendance)
                .where(
                    Attendance.employee_id == user.employee_id,
                    Attendance.work_date >= date.today().replace(day=1),
                    Attendance.work_date <= date.today(),
                )
                .order_by(Attendance.work_date.desc())
            )
            .scalars()
            .all()
        )
    balance, used, entitlement = leave_balance(db, user.employee_id) if user.employee_id else (0, 0, 0)
    week_days = [date.today() - timedelta(days=i) for i in range(6, -1, -1)]
    week_rows = (
        db.execute(
            select(Attendance).where(
                Attendance.employee_id == user.employee_id,
                Attendance.work_date >= week_days[0],
                Attendance.work_date <= date.today(),
            )
        )
        .scalars()
        .all()
        if user.employee_id
        else []
    )
    by_day: dict = defaultdict(int)
    for r in week_rows:
        by_day[r.work_date] += row_seconds(r)
    peak = max(list(by_day.values()) + [1])
    week = [
        {
            "label": d.strftime("%a"),
            "hours": format_hours(by_day.get(d, 0)),
            "pct": max(2, int(100 * by_day.get(d, 0) / peak)),
        }
        for d in week_days
    ]
    return render(
        request,
        db,
        "dashboard.html",
        today_rows=today_rows,
        rows=rows,
        week=week,
        month_hours=format_hours(sum(row_seconds(r) for r in rows)),
        month_late=format_hours(sum(late_seconds(r) for r in rows)),
        month_overtime=format_hours(sum(overtime_seconds(r) for r in rows)),
        leave_balance=balance,
        leave_used=used,
        leave_entitlement=entitlement,
        on_leave_notice=bool(on_leave),
        today=date.today(),
    )


# --------------------------------------------------------------------------
# Employee self attendance
# --------------------------------------------------------------------------
@app.get("/my-attendance", response_class=HTMLResponse)
def my_attendance(
    request: Request,
    dfrom: str | None = None,
    dto: str | None = None,
    db: Session = Depends(get_db),
):
    user = current_user(request, db)
    if not user:
        return redirect_login()
    rows = []
    totals = {"worked": 0, "late": 0, "overtime": 0}
    if user.employee_id:
        start = date.fromisoformat(dfrom) if dfrom else date.today().replace(day=1)
        end = date.fromisoformat(dto) if dto else date.today()
        rows, totals = report_rows(db, user.employee_id, start, end)
        dfrom, dto = start.isoformat(), end.isoformat()
    return render(
        request,
        db,
        "my_attendance.html",
        rows=rows,
        total=format_hours(totals["worked"]),
        total_late=format_hours(totals["late"]),
        total_overtime=format_hours(totals["overtime"]),
        dfrom=dfrom,
        dto=dto,
    )


@app.get("/my-attendance/pdf")
def my_attendance_pdf(
    request: Request,
    dfrom: str | None = None,
    dto: str | None = None,
    db: Session = Depends(get_db),
):
    user = current_user(request, db)
    if not user:
        return redirect_login()
    if not user.employee:
        return RedirectResponse("/", status_code=303)
    start = date.fromisoformat(dfrom) if dfrom else date.today().replace(day=1)
    end = date.fromisoformat(dto) if dto else date.today()
    rows, totals = report_rows(db, user.employee.id, start, end)
    expected = expected_seconds(db, user.employee, start, end)
    lang = request.session.get("lang") or user.locale
    html = templates.env.get_template("statement_pdf.html").render(
        employee=user.employee,
        rows=rows,
        total=format_hours(totals["worked"]),
        total_late=format_hours(totals["late"]),
        total_overtime=format_hours(totals["overtime"]),
        expected=format_hours(expected),
        difference=format_signed(totals["worked"] - expected),
        dfrom=start,
        dto=end,
        t=translator(lang),
        lang=lang,
        rtl=is_rtl(lang),
        generated=datetime.now(),
    )
    pdf = HTML(string=html, base_url=str(BASE_DIR)).write_pdf()
    filename = f"my_attendance_{start.isoformat()}_{end.isoformat()}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --------------------------------------------------------------------------
# Admin: manual attendance
# --------------------------------------------------------------------------
@app.get("/admin/attendance", response_class=HTMLResponse)
def attendance_admin(request: Request, saved: int = 0, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    employees = (
        db.execute(select(Employee).where(Employee.is_active).order_by(Employee.last_name))
        .scalars()
        .all()
    )
    rows = (
        db.execute(select(Attendance).order_by(Attendance.work_date.desc()).limit(50))
        .scalars()
        .all()
    )
    return render(
        request,
        db,
        "attendance_admin.html",
        employees=employees,
        rows=rows,
        saved=bool(saved),
        error=None,
        today=date.today().isoformat(),
    )


@app.post("/admin/attendance")
def attendance_manual(
    request: Request,
    employee_id: int = Form(...),
    work_date: str = Form(...),
    check_in: str = Form(""),
    check_out: str = Form(""),
    note: str = Form(""),
    db: Session = Depends(get_db),
):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()

    day = date.fromisoformat(work_date)
    ci = time.fromisoformat(check_in) if check_in else None
    co = time.fromisoformat(check_out) if check_out else None
    if ci and co and co <= ci:
        employees = db.execute(select(Employee).order_by(Employee.last_name)).scalars().all()
        rows = (
            db.execute(select(Attendance).order_by(Attendance.work_date.desc()).limit(50))
            .scalars()
            .all()
        )
        return render(
            request,
            db,
            "attendance_admin.html",
            employees=employees,
            rows=rows,
            saved=False,
            error="checkout_before_checkin",
            today=date.today().isoformat(),
        )

    row = db.scalar(
        select(Attendance).where(
            Attendance.employee_id == employee_id, Attendance.work_date == day
        )
    )
    db.add(
        Attendance(
            employee_id=employee_id,
            work_date=day,
            check_in=ci,
            check_out=co,
            note=note.strip() or None,
            source="manual",
            created_by=admin.id,
        )
    )
    db.commit()
    audit_log(db, admin, "attendance_manual", f"employee {employee_id} {day}")
    return RedirectResponse("/admin/attendance?saved=1", status_code=303)


# --------------------------------------------------------------------------
# Profile / password
# --------------------------------------------------------------------------
from routers.assistant import router as assistant_router
from routers.wall import router as wall_router
app.include_router(assistant_router)
app.include_router(wall_router)
from routers.auth import router as auth_router
app.include_router(auth_router)
from routers.profile import router as profile_router
app.include_router(profile_router)
from routers.employees import router as employees_router
app.include_router(employees_router)
from routers.kiosk import router as kiosk_router
app.include_router(kiosk_router)
from routers.reports import router as reports_router
app.include_router(reports_router)
from routers.leaves import router as leaves_router
app.include_router(leaves_router)
from routers.shifts import router as shifts_router
app.include_router(shifts_router)
from routers.admin_misc import router as admin_misc_router
app.include_router(admin_misc_router)
from routers.devices import router as devices_router
app.include_router(devices_router)
from routers.api_v1 import router as api_v1_router
app.include_router(api_v1_router)
from routers.notifications import router as notifications_router
app.include_router(notifications_router)
from routers.sso import router as sso_router
app.include_router(sso_router)
from routers.erp import router as erp_router
app.include_router(erp_router)
