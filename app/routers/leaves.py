from datetime import date, datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import get_db
from main import (
    ROLE_CHOICES,
    audit_log,
    current_user,
    department_scope as department_scope_of,
    leave_balance,
    notify,
    redirect_login,
    render,
    require_postmaster,
    require_superadmin,
    send_mail,
)
from models import DeviceEvent, DeviceKey, LeaveRequest, User

router = APIRouter()

# Leaves: employee side
# --------------------------------------------------------------------------
@router.get("/leaves", response_class=HTMLResponse)
def leaves_page(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect_login()
    rows = []
    if user.employee_id:
        rows = (
            db.execute(
                select(LeaveRequest)
                .where(LeaveRequest.employee_id == user.employee_id)
                .order_by(LeaveRequest.created_at.desc())
            )
            .scalars()
            .all()
        )
    balance, used, entitlement = leave_balance(db, user.employee_id) if user.employee_id else (0, 0, 0)
    by_type = {"vacation": 0, "sick": 0, "unpaid": 0, "other": 0}
    for leave in rows:
        if leave.status == "approved" and leave.date_from.year == date.today().year:
            by_type[leave.leave_type] = by_type.get(leave.leave_type, 0) + leave.days
    return render(request, db, "leaves.html", rows=rows, error=None, balance=balance, used=used, entitlement=entitlement, by_type=by_type)


@router.post("/leaves")
def leave_request(
    request: Request,
    leave_type: str = Form(...),
    date_from: str = Form(...),
    date_to: str = Form(...),
    reason: str = Form(""),
    db: Session = Depends(get_db),
):
    user = current_user(request, db)
    if not user:
        return redirect_login()
    if not user.employee_id:
        return RedirectResponse("/", status_code=303)
    dfrom, dto = date.fromisoformat(date_from), date.fromisoformat(date_to)
    if dto < dfrom:
        rows = (
            db.execute(
                select(LeaveRequest)
                .where(LeaveRequest.employee_id == user.employee_id)
                .order_by(LeaveRequest.created_at.desc())
            )
            .scalars()
            .all()
        )
        balance, used, entitlement = leave_balance(db, user.employee_id)
        return render(request, db, "leaves.html", rows=rows, error="leave_dates_invalid", balance=balance, used=used, entitlement=entitlement)
    db.add(
        LeaveRequest(
            employee_id=user.employee_id,
            leave_type=leave_type,
            date_from=dfrom,
            date_to=dto,
            reason=reason.strip() or None,
        )
    )
    db.commit()
    audit_log(db, user, "leave_request", f"{leave_type} {dfrom}->{dto}")
    return RedirectResponse("/leaves", status_code=303)


# --------------------------------------------------------------------------
# Leaves: admin side
# --------------------------------------------------------------------------
@router.get("/admin/leaves", response_class=HTMLResponse)
def admin_leaves(request: Request, db: Session = Depends(get_db)):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    rows = (
        db.execute(select(LeaveRequest).order_by(LeaveRequest.status, LeaveRequest.created_at.desc()))
        .scalars()
        .all()
    )
    scope = department_scope_of(admin)
    if scope:
        rows = [r for r in rows if r.employee and r.employee.department == scope]
    return render(request, db, "admin_leaves.html", rows=rows)


@router.post("/admin/leaves/{leave_id}/{decision}")
def leave_decide(leave_id: int, decision: str, request: Request, db: Session = Depends(get_db)):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    if decision not in ("approve", "reject"):
        return RedirectResponse("/admin/leaves", status_code=303)
    leave = db.get(LeaveRequest, leave_id)
    if leave:
        scope = department_scope_of(admin)
        if scope and (not leave.employee or leave.employee.department != scope):
            return redirect_login()
        leave.status = "approved" if decision == "approve" else "rejected"
        leave.decided_by = admin.id
        leave.decided_at = datetime.now()
        db.commit()
        audit_log(db, admin, f"leave_{decision}", f"leave {leave_id} employee {leave.employee_id}")
        send_mail(
            leave.employee.email,
            f"[Vexel] Leave {leave.status}",
            f"Your leave request {leave.date_from} -> {leave.date_to} was {leave.status}.",
        )
        owner = db.scalar(select(User).where(User.employee_id == leave.employee_id))
        if owner:
            notify(db, owner.id, f"Leave {leave.status}: {leave.date_from} -> {leave.date_to}", "/leaves")
            db.commit()
    return RedirectResponse("/admin/leaves", status_code=303)


# --------------------------------------------------------------------------
# Devices - connected readers, bridges and their events
# --------------------------------------------------------------------------
@router.get("/admin/devices", response_class=HTMLResponse)
def devices_page(request: Request, new_key: str | None = None, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    events = (
        db.execute(select(DeviceEvent).order_by(DeviceEvent.at.desc()).limit(200))
        .scalars()
        .all()
    )
    keys = (
        db.execute(select(DeviceKey).order_by(DeviceKey.created_at.desc()))
        .scalars()
        .all()
    )
    return render(request, db, "devices.html", events=events, keys=keys, new_key=new_key)


# --------------------------------------------------------------------------
# Users & roles (super admin only)
# --------------------------------------------------------------------------
@router.get("/admin/users", response_class=HTMLResponse)
def users_page(request: Request, db: Session = Depends(get_db)):
    if not require_superadmin(request, db):
        return redirect_login()
    users = db.execute(select(User).order_by(User.email)).scalars().all()
    return render(request, db, "users.html", users=users, roles=ROLE_CHOICES)


@router.post("/admin/users/{user_id}/role")
def user_set_role(user_id: int, request: Request, role: str = Form(...), db: Session = Depends(get_db)):
    admin = require_superadmin(request, db)
    if not admin:
        return redirect_login()
    target = db.get(User, user_id)
    if target and target.id != admin.id and role in ROLE_CHOICES:
        target.role = role
        db.commit()
        audit_log(db, admin, "user_role", f"{target.email} -> {role}")
    return RedirectResponse("/admin/users", status_code=303)


@router.post("/admin/users/{user_id}/scope")
def user_set_scope(
    user_id: int,
    request: Request,
    department_scope: str = Form(""),
    db: Session = Depends(get_db),
):
    admin = require_superadmin(request, db)
    if not admin:
        return redirect_login()
    target = db.get(User, user_id)
    if target:
        target.department_scope = department_scope.strip() or None
        db.commit()
        audit_log(db, admin, "user_scope", f"{target.email} -> {target.department_scope}")
    return RedirectResponse("/admin/users", status_code=303)


@router.post("/admin/users/{user_id}/active")
def user_toggle_active(user_id: int, request: Request, db: Session = Depends(get_db)):
    admin = require_superadmin(request, db)
    if not admin:
        return redirect_login()
    target = db.get(User, user_id)
    if target and target.id != admin.id:
        target.is_active = not target.is_active
        db.commit()
        audit_log(db, admin, "user_active", f"{target.email} -> {target.is_active}")
    return RedirectResponse("/admin/users", status_code=303)


# --------------------------------------------------------------------------


@router.post("/admin/leaves/approve-all")
def approve_all_leaves(request: Request, db: Session = Depends(get_db)):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    pending = (
        db.execute(select(LeaveRequest).where(LeaveRequest.status == "pending"))
        .scalars()
        .all()
    )
    for leave in pending:
        leave.status = "approved"
        leave.decided_by = admin.id
        leave.decided_at = datetime.now()
        owner = db.scalar(select(User).where(User.employee_id == leave.employee_id))
        if owner:
            notify(db, owner.id, f"Leave approved: {leave.date_from} -> {leave.date_to}", "/leaves")
    db.commit()
    audit_log(db, admin, "leave_approve_all", f"{len(pending)} leaves")
    return RedirectResponse("/admin/leaves", status_code=303)
