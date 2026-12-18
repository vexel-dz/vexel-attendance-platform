import base64
import csv
import io
import json
import re
import time as _time
from datetime import date

from fastapi import APIRouter, Body, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pypdf import PdfReader
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from webauthn import generate_registration_options, options_to_json, verify_registration_response
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    UserVerificationRequirement,
)

from auth import hash_password
from database import get_db
from face import face_scan
from main import (
    DOMAIN,
    _face_pending,
    _serializer,
    audit_log,
    current_user,
    next_employee_code,
    pop_pending_face,
    qr_svg,
    queue_mailbox,
    redirect_login,
    render,
    require_postmaster,
    require_superadmin,
    send_mail,
)
from models import Attendance, Employee, FaceSample, LeaveRequest, User, WebAuthnCredential

router = APIRouter()

# Admin: employees + badge
# --------------------------------------------------------------------------
@router.get("/admin/employees", response_class=HTMLResponse)
def employees_page(request: Request, dept: str | None = None, err: str | None = None, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    query = select(Employee).order_by(Employee.last_name, Employee.first_name)
    if dept:
        query = query.where(Employee.department == dept)
    employees = db.execute(query).scalars().all()
    departments = [
        d
        for d in db.execute(select(Employee.department).distinct()).scalars().all()
        if d
    ]
    face_counts = dict(
        db.execute(select(FaceSample.employee_id, func.count()).group_by(FaceSample.employee_id)).all()
    )
    cred_counts = dict(
        db.execute(
            select(User.employee_id, func.count(WebAuthnCredential.id))
            .join(WebAuthnCredential, WebAuthnCredential.user_id == User.id)
            .where(User.employee_id.is_not(None))
            .group_by(User.employee_id)
        ).all()
    )
    account_ids = {
        employee_id
        for (employee_id,) in db.execute(select(User.employee_id).where(User.employee_id.is_not(None))).all()
    }
    return render(
        request,
        db,
        "employees.html",
        employees=employees,
        departments=departments,
        dept=dept,
        error=err,
        face_counts=face_counts,
        cred_counts=cred_counts,
        account_ids=account_ids,
    )


@router.post("/admin/employees")
def employee_add(
    request: Request,
    first_name: str = Form(...),
    last_name: str = Form(...),
    email: str = Form(...),
    position: str = Form(""),
    department: str = Form(""),
    hire_date: str = Form(""),
    pin: str = Form(""),
    device_pin: str = Form(""),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    if email.strip() and db.scalar(select(Employee).where(Employee.email == email.strip().lower())):
        return RedirectResponse("/admin/employees?err=email_exists", status_code=303)
    employee = Employee(
        code=next_employee_code(db),
        first_name=first_name.strip(),
        last_name=last_name.strip(),
        email=email.strip().lower() or None,
        position=position.strip() or None,
        department=department.strip() or None,
        hire_date=date.fromisoformat(hire_date) if hire_date else None,
        pin_hash=hash_password(pin.strip()) if pin.strip() else None,
        device_pin=device_pin.strip() or None,
    )
    db.add(employee)
    db.flush()
    pending = pop_pending_face(admin)
    if pending:
        db.add(FaceSample(employee_id=employee.id, vector=json.dumps(pending)))
    create_account = bool(employee.email and password.strip())
    if create_account:
        existing_user = db.scalar(select(User).where(User.email == employee.email))
        if existing_user is None:
            db.add(
                User(
                    email=employee.email,
                    password_hash=hash_password(password.strip()),
                    role="employee",
                    locale="fr",
                    employee=employee,
                )
            )
        else:
            # re-hire / re-add: reactivate the account and relink it
            existing_user.employee = employee
            existing_user.is_active = True
            existing_user.role = "employee"
            existing_user.password_hash = hash_password(password.strip())
    db.commit()
    if create_account:
        queue_mailbox(employee.email, password.strip())
        send_mail(
            employee.email,
            "[Vexel] Welcome",
            f"Your Vexel account is ready.\nLogin (portal & webmail): {employee.email}\nPortal: https://{DOMAIN}\n",
        )
    audit_log(db, admin, "employee_add", f"{employee.code} {employee.full_name}")
    return RedirectResponse("/admin/employees", status_code=303)


@router.post("/admin/employees/import")
def employee_import(request: Request, csv_text: str = Form(...), db: Session = Depends(get_db)):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    text = csv_text.strip()
    if not text:
        return RedirectResponse("/admin/employees", status_code=303)
    header = text.splitlines()[0]
    delimiter = ";" if ";" in header else ","
    count = 0
    for item in csv.DictReader(io.StringIO(text), delimiter=delimiter):
        first = (item.get("first_name") or "").strip()
        last = (item.get("last_name") or "").strip()
        if not first and not last:
            continue
        pin = (item.get("pin") or "").strip()
        db.add(
            Employee(
                code=next_employee_code(db),
                first_name=first,
                last_name=last,
                email=(item.get("email") or "").strip().lower() or None,
                position=(item.get("position") or "").strip() or None,
                department=(item.get("department") or "").strip() or None,
                pin_hash=hash_password(pin) if pin else None,
            )
        )
        db.flush()
        count += 1
    db.commit()
    audit_log(db, admin, "employee_import", f"{count} employees")
    return RedirectResponse("/admin/employees", status_code=303)


def parse_employee_line(line: str) -> dict | None:
    """Heuristic parser for one line of an employees PDF.

    Supported shapes:
      First;Last;email;position;department;pin
      First Last <email@domain>
      First Last
    """
    line = line.strip()
    if not line or len(line) < 3:
        return None
    lower = line.lower()
    if any(hint in lower for hint in ("first_name", "prénom", "prenom", "nom complet", "full name")):
        return None

    if ";" in line:
        parts = [p.strip() for p in line.split(";")]
        if len(parts) >= 2 and parts[0] and parts[1]:
            return {
                "first_name": parts[0],
                "last_name": parts[1],
                "email": parts[2] if len(parts) > 2 else "",
                "position": parts[3] if len(parts) > 3 else "",
                "department": parts[4] if len(parts) > 4 else "",
                "pin": parts[5] if len(parts) > 5 else "",
            }

    match = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", line)
    if match:
        name = line[: match.start()].strip(" -,\t")
        words = name.split()
        if words:
            return {
                "first_name": words[0],
                "last_name": " ".join(words[1:]),
                "email": match.group(0),
                "position": "",
                "department": "",
                "pin": "",
            }

    words = line.split()
    if len(words) >= 2 and sum(1 for w in words[:2] if w.replace("-", "").replace("'", "").isalpha()) == 2:
        return {
            "first_name": words[0],
            "last_name": " ".join(words[1:]),
            "email": "",
            "position": "",
            "department": "",
            "pin": "",
        }
    return None


@router.post("/admin/employees/import-pdf")
def employee_import_pdf(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    try:
        reader = PdfReader(io.BytesIO(file.file.read()))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception:
        return RedirectResponse("/admin/employees?err=pdf_invalid", status_code=303)

    count = 0
    for line in text.splitlines():
        data = parse_employee_line(line)
        if not data:
            continue
        db.add(
            Employee(
                code=next_employee_code(db),
                first_name=data["first_name"],
                last_name=data["last_name"],
                email=data["email"].lower() or None,
                position=data["position"] or None,
                department=data["department"] or None,
                pin_hash=hash_password(data["pin"]) if data["pin"] else None,
            )
        )
        db.flush()
        count += 1
    db.commit()
    audit_log(db, admin, "employee_import_pdf", f"{count} employees")
    return RedirectResponse("/admin/employees", status_code=303)


@router.post("/admin/employees/{employee_id}/delete")
def employee_remove(employee_id: int, request: Request, db: Session = Depends(get_db)):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    employee = db.get(Employee, employee_id)
    if employee:
        for user in employee.users:
            user.employee_id = None
            user.is_active = False  # block portal + pointage login
        detail = f"{employee.code} {employee.full_name}"
        db.delete(employee)
        db.commit()
        audit_log(db, admin, "employee_remove", detail)
    return RedirectResponse("/admin/employees", status_code=303)


@router.get("/admin/employees/{employee_id}/badge", response_class=HTMLResponse)
def employee_badge(employee_id: int, request: Request, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    employee = db.get(Employee, employee_id)
    if not employee:
        return RedirectResponse("/admin/employees", status_code=303)
    return render(request, db, "badge.html", employee=employee, qr=qr_svg(employee.code))


@router.get("/badge", response_class=HTMLResponse)
def my_badge(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect_login()
    if not user.employee:
        return RedirectResponse("/", status_code=303)
    return render(request, db, "badge.html", employee=user.employee, qr=qr_svg(user.employee.code))


# --------------------------------------------------------------------------
# Face enrollment (postmaster): guided multi-frame scan, histograms only
# --------------------------------------------------------------------------
@router.post("/admin/face/scan")
def admin_face_scan(request: Request, payload: dict = Body(...), db: Session = Depends(get_db)):
    admin = require_postmaster(request, db)
    if not admin:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    images = payload.get("images") or []
    if not isinstance(images, list) or not images:
        return JSONResponse({"error": "image_invalid"}, status_code=422)
    histogram, err, info = face_scan([str(i) for i in images])
    if err:
        return JSONResponse({"error": err, "frames": info["frames"]}, status_code=422)
    _face_pending[admin.id] = (_time.time(), histogram)
    return {"ok": True, "frames": info["frames"]}


@router.get("/admin/employees/{employee_id}/face", response_class=HTMLResponse)
def employee_face_page(employee_id: int, request: Request, saved: int = 0, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    employee = db.get(Employee, employee_id)
    if not employee:
        return RedirectResponse("/admin/employees", status_code=303)
    samples = (
        db.execute(select(FaceSample).where(FaceSample.employee_id == employee_id))
        .scalars()
        .all()
    )
    credentials = (
        db.execute(
            select(WebAuthnCredential)
            .join(User, WebAuthnCredential.user_id == User.id)
            .where(User.employee_id == employee_id)
            .order_by(WebAuthnCredential.created_at)
        )
        .scalars()
        .all()
    )
    return render(
        request,
        db,
        "face_admin.html",
        employee=employee,
        samples=samples,
        credentials=credentials,
        saved=bool(saved),
        error=None,
    )


@router.post("/admin/employees/{employee_id}/face")
def employee_face_enroll(
    employee_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    employee = db.get(Employee, employee_id)
    if not employee:
        return RedirectResponse("/admin/employees", status_code=303)
    histogram = pop_pending_face(admin)
    samples = (
        db.execute(select(FaceSample).where(FaceSample.employee_id == employee_id))
        .scalars()
        .all()
    )
    if not histogram:
        return render(request, db, "face_admin.html", employee=employee, samples=samples, saved=False, error="scan_required")
    db.add(FaceSample(employee_id=employee_id, vector=json.dumps(histogram)))
    db.commit()
    audit_log(db, admin, "face_enroll", employee.code)
    return RedirectResponse(f"/admin/employees/{employee_id}/face?saved=1", status_code=303)


@router.post("/admin/employees/{employee_id}/face/delete")
def employee_face_clear(employee_id: int, request: Request, db: Session = Depends(get_db)):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    for sample in (
        db.execute(select(FaceSample).where(FaceSample.employee_id == employee_id))
        .scalars()
        .all()
    ):
        db.delete(sample)
    db.commit()
    audit_log(db, admin, "face_clear", f"employee {employee_id}")
    return RedirectResponse(f"/admin/employees/{employee_id}/face", status_code=303)


@router.post("/admin/employees/{employee_id}/face/delete-credential/{credential_id}")
def employee_credential_delete(
    employee_id: int, credential_id: int, request: Request, db: Session = Depends(get_db)
):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    credential = db.get(WebAuthnCredential, credential_id)
    if credential:
        owner = db.get(User, credential.user_id)
        if owner and owner.employee_id == employee_id:
            db.delete(credential)
            db.commit()
            audit_log(db, admin, "credential_delete", f"employee {employee_id} cred {credential_id}")
    return RedirectResponse(f"/admin/employees/{employee_id}/face", status_code=303)


# --------------------------------------------------------------------------


def _b64url_decode(value: str) -> bytes:
    value += "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value)


@router.post("/admin/employees/{employee_id}/fingerprint/options")
def employee_fingerprint_options(employee_id: int, request: Request, db: Session = Depends(get_db)):
    if not require_superadmin(request, db):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    employee = db.get(Employee, employee_id)
    if not employee:
        return JSONResponse({"error": "not_found"}, status_code=404)
    owner = db.scalar(select(User).where(User.employee_id == employee_id))
    if not owner:
        return JSONResponse({"error": "no_account"}, status_code=409)
    existing = (
        db.execute(select(WebAuthnCredential).where(WebAuthnCredential.user_id == owner.id))
        .scalars()
        .all()
    )
    options = generate_registration_options(
        rp_id=DOMAIN,
        rp_name="Vexel Soft",
        user_id=str(owner.id).encode(),
        user_name=owner.email,
        user_display_name=employee.full_name,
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


@router.post("/admin/employees/{employee_id}/fingerprint/verify")
def employee_fingerprint_verify(
    employee_id: int,
    request: Request,
    payload: dict = Body(...),
    db: Session = Depends(get_db),
):
    admin = require_superadmin(request, db)
    if not admin:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    employee = db.get(Employee, employee_id)
    owner = db.scalar(select(User).where(User.employee_id == employee_id))
    if not employee or not owner:
        return JSONResponse({"error": "no_account"}, status_code=409)
    origin = str(payload.get("origin", ""))
    if origin not in {f"https://{DOMAIN}", f"https://pointage.{DOMAIN}"}:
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
    except Exception as exc:  # noqa: BLE001
        return JSONResponse({"error": "webauthn_failed", "detail": str(exc)[:200]}, status_code=400)
    credential = payload.get("credential") or {}
    db.add(
        WebAuthnCredential(
            user_id=owner.id,
            credential_id=str(credential.get("id", "")),
            public_key=base64.b64encode(verified.credential_public_key).decode(),
            sign_count=verified.sign_count,
        )
    )
    db.commit()
    audit_log(db, admin, "fingerprint_enroll", f"{employee.code} via admin")
    return {"ok": True}


@router.get("/admin/employees/{employee_id}/fingerprint", response_class=HTMLResponse)
def employee_fingerprint_page(employee_id: int, request: Request, db: Session = Depends(get_db)):
    if not require_superadmin(request, db):
        return redirect_login()
    employee = db.get(Employee, employee_id)
    if not employee:
        return RedirectResponse("/admin/employees", status_code=303)
    credentials = (
        db.execute(
            select(WebAuthnCredential)
            .join(User, WebAuthnCredential.user_id == User.id)
            .where(User.employee_id == employee_id)
            .order_by(WebAuthnCredential.created_at)
        )
        .scalars()
        .all()
    )
    return render(request, db, "fingerprint_admin.html", employee=employee, credentials=credentials)


@router.get("/admin/employees/{employee_id}/export")
def employee_export(employee_id: int, request: Request, db: Session = Depends(get_db)):
    """Full data export for one employee (identity, attendance, leaves) as CSV."""
    if not require_postmaster(request, db):
        return redirect_login()
    employee = db.get(Employee, employee_id)
    if not employee:
        return RedirectResponse("/admin/employees", status_code=303)

    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(["=== employee ==="])
    writer.writerow(["code", "full_name", "email", "position", "department", "hire_date"])
    writer.writerow([
        employee.code,
        employee.full_name,
        employee.email or "",
        employee.position or "",
        employee.department or "",
        employee.hire_date.isoformat() if employee.hire_date else "",
    ])
    writer.writerow([])
    writer.writerow(["=== attendance ==="])
    writer.writerow(["date", "check_in", "check_out", "source", "note"])
    for row in (
        db.execute(
            select(Attendance)
            .where(Attendance.employee_id == employee_id)
            .order_by(Attendance.work_date)
        )
        .scalars()
        .all()
    ):
        writer.writerow([
            row.work_date.isoformat(),
            row.check_in.isoformat() if row.check_in else "",
            row.check_out.isoformat() if row.check_out else "",
            row.source,
            (row.note or "").replace("\n", " "),
        ])
    writer.writerow([])
    writer.writerow(["=== leaves ==="])
    writer.writerow(["type", "from", "to", "days", "status", "reason"])
    for leave in (
        db.execute(select(LeaveRequest).where(LeaveRequest.employee_id == employee_id))
        .scalars()
        .all()
    ):
        writer.writerow([
            leave.leave_type,
            leave.date_from.isoformat(),
            leave.date_to.isoformat(),
            leave.days,
            leave.status,
            leave.reason or "",
        ])

    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="export_{employee.code}.csv"'},
    )
