from collections import defaultdict
from datetime import date, datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import get_db
from main import department_scope as department_scope_of, redirect_login, render, require_postmaster
from models import Attendance, Employee, LeaveRequest

router = APIRouter()


@router.get("/api/v1/wall")
def api_wall(request: Request, db: Session = Depends(get_db)):
    admin = require_postmaster(request, db)
    if not admin:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    scope = department_scope_of(admin)
    employees_query = select(Employee).where(Employee.is_active).order_by(Employee.last_name)
    if scope:
        employees_query = employees_query.where(Employee.department == scope)
    employees = db.execute(employees_query).scalars().all()
    today = date.today()
    today_rows = db.execute(select(Attendance).where(Attendance.work_date == today)).scalars().all()
    by_employee: dict = defaultdict(list)
    for r in today_rows:
        by_employee[r.employee_id].append(r)
    on_leave = {
        l.employee_id
        for l in db.execute(
            select(LeaveRequest).where(
                LeaveRequest.status == "approved",
                LeaveRequest.date_from <= today,
                LeaveRequest.date_to >= today,
            )
        )
        .scalars()
        .all()
    }
    items = []
    for e in employees:
        day_rows = by_employee.get(e.id, [])
        open_session = any(r.check_in and not r.check_out for r in day_rows)
        if e.id in on_leave:
            status = "leave"
        elif open_session:
            status = "in"
        elif day_rows:
            status = "out"
        else:
            status = "absent"
        first_in = min((r.check_in for r in day_rows if r.check_in), default=None)
        last_out = max((r.check_out for r in day_rows if r.check_out), default=None)
        items.append(
            {
                "code": e.code,
                "name": e.full_name,
                "status": status,
                "check_in": first_in.strftime("%H:%M") if first_in else None,
                "check_out": last_out.strftime("%H:%M") if last_out else None,
            }
        )
    summary = {
        "total": len(items),
        "in": sum(1 for i in items if i["status"] == "in"),
        "out": sum(1 for i in items if i["status"] == "out"),
        "absent": sum(1 for i in items if i["status"] == "absent"),
        "leave": sum(1 for i in items if i["status"] == "leave"),
    }
    return {"items": items, "summary": summary, "at": datetime.now().strftime("%H:%M:%S")}


@router.get("/wall", response_class=HTMLResponse)
def wall_page(request: Request, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    return render(request, db, "wall.html")


# --------------------------------------------------------------------------
