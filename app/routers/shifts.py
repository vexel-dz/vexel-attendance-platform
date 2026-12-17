from datetime import date, datetime, time

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import get_db
from main import audit_log, format_hours, overtime_seconds, redirect_login, render, require_postmaster
from models import Attendance, Employee, Shift, ShiftAssignment

router = APIRouter()

# Shifts
# --------------------------------------------------------------------------
@router.get("/admin/shifts", response_class=HTMLResponse)
def shifts_page(request: Request, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    shifts = db.execute(select(Shift).order_by(Shift.name)).scalars().all()
    employees = db.execute(select(Employee).order_by(Employee.last_name)).scalars().all()
    assignments = (
        db.execute(select(ShiftAssignment).order_by(ShiftAssignment.date_from.desc()))
        .scalars()
        .all()
    )
    employees_map = {e.id: f"{e.code} · {e.full_name}" for e in employees}
    return render(
        request,
        db,
        "shifts.html",
        shifts=shifts,
        employees=employees,
        assignments=assignments,
        employees_map=employees_map,
    )


@router.post("/admin/shifts")
def shift_add(
    request: Request,
    name: str = Form(...),
    start_time: str = Form(...),
    end_time: str = Form(...),
    db: Session = Depends(get_db),
):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    if db.scalar(select(Shift).where(Shift.name == name.strip())) is None:
        db.add(
            Shift(
                name=name.strip(),
                start_time=time.fromisoformat(start_time),
                end_time=time.fromisoformat(end_time),
            )
        )
        db.commit()
        audit_log(db, admin, "shift_add", name.strip())
    return RedirectResponse("/admin/shifts", status_code=303)


@router.post("/admin/shifts/assign")
def shift_assign(
    request: Request,
    employee_id: int = Form(...),
    shift_id: str = Form(""),
    db: Session = Depends(get_db),
):
    if not require_postmaster(request, db):
        return redirect_login()
    employee = db.get(Employee, employee_id)
    if employee:
        employee.shift_id = int(shift_id) if shift_id else None
        db.commit()
    return RedirectResponse("/admin/shifts", status_code=303)


@router.post("/admin/shifts/{shift_id}/delete")
def shift_remove(shift_id: int, request: Request, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    shift = db.get(Shift, shift_id)
    if shift:
        for employee in shift.employees:
            employee.shift_id = None
        db.delete(shift)
        db.commit()
    return RedirectResponse("/admin/shifts", status_code=303)


# --------------------------------------------------------------------------
# Overtime approval
# --------------------------------------------------------------------------
@router.get("/admin/overtime", response_class=HTMLResponse)
def overtime_page(
    request: Request,
    dfrom: str | None = None,
    dto: str | None = None,
    db: Session = Depends(get_db),
):
    if not require_postmaster(request, db):
        return redirect_login()
    start = date.fromisoformat(dfrom) if dfrom else date.today().replace(day=1)
    end = date.fromisoformat(dto) if dto else date.today()
    all_rows = (
        db.execute(
            select(Attendance)
            .where(Attendance.work_date >= start, Attendance.work_date <= end)
            .order_by(Attendance.work_date.desc())
        )
        .scalars()
        .all()
    )
    rows = [r for r in all_rows if overtime_seconds(r) > 0]
    totals = {"pending": 0, "approved": 0, "rejected": 0}
    for row in rows:
        totals[row.overtime_status] = totals.get(row.overtime_status, 0) + overtime_seconds(row)
    return render(
        request,
        db,
        "overtime.html",
        rows=rows,
        totals={k: format_hours(v) for k, v in totals.items()},
        dfrom=start.isoformat(),
        dto=end.isoformat(),
    )


@router.post("/admin/overtime/{attendance_id}/{decision}")
def overtime_decide(attendance_id: int, decision: str, request: Request, db: Session = Depends(get_db)):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    if decision not in ("approve", "reject"):
        return RedirectResponse("/admin/overtime", status_code=303)
    row = db.get(Attendance, attendance_id)
    if row:
        row.overtime_status = "approved" if decision == "approve" else "rejected"
        db.commit()
        audit_log(db, admin, f"overtime_{decision}", f"attendance {attendance_id}")
    return RedirectResponse("/admin/overtime", status_code=303)


# --------------------------------------------------------------------------


@router.post("/admin/shifts/rotate")
def shift_rotate(
    request: Request,
    employee_id: int = Form(...),
    shift_id: int = Form(...),
    date_from: str = Form(...),
    date_to: str = Form(""),
    db: Session = Depends(get_db),
):
    if not require_postmaster(request, db):
        return redirect_login()
    db.add(
        ShiftAssignment(
            employee_id=employee_id,
            shift_id=shift_id,
            date_from=date.fromisoformat(date_from),
            date_to=date.fromisoformat(date_to) if date_to else None,
        )
    )
    db.commit()
    return RedirectResponse("/admin/shifts", status_code=303)


@router.post("/admin/shifts/rotation/{assignment_id}/delete")
def shift_rotation_delete(assignment_id: int, request: Request, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    assignment = db.get(ShiftAssignment, assignment_id)
    if assignment:
        db.delete(assignment)
        db.commit()
    return RedirectResponse("/admin/shifts", status_code=303)
