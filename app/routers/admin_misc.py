import calendar
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from database import get_db
from main import redirect_login, render, require_postmaster, verify_audit_chain
from models import AuditLog, Holiday, LeaveRequest, User

router = APIRouter()

# Holidays
# --------------------------------------------------------------------------
@router.get("/admin/holidays", response_class=HTMLResponse)
def holidays_page(request: Request, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    rows = db.execute(select(Holiday).order_by(Holiday.day)).scalars().all()
    return render(request, db, "holidays.html", rows=rows)


@router.post("/admin/holidays")
def holiday_add(
    request: Request,
    day: str = Form(...),
    name: str = Form(...),
    db: Session = Depends(get_db),
):
    if not require_postmaster(request, db):
        return redirect_login()
    d = date.fromisoformat(day)
    if db.scalar(select(Holiday).where(Holiday.day == d)) is None:
        db.add(Holiday(day=d, name=name.strip()))
        db.commit()
    return RedirectResponse("/admin/holidays", status_code=303)


@router.post("/admin/holidays/{holiday_id}/delete")
def holiday_remove(holiday_id: int, request: Request, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    row = db.get(Holiday, holiday_id)
    if row:
        db.delete(row)
        db.commit()
    return RedirectResponse("/admin/holidays", status_code=303)


# --------------------------------------------------------------------------
# Audit log
# --------------------------------------------------------------------------
@router.get("/admin/audit", response_class=HTMLResponse)
def audit_page(request: Request, page: int = 1, verify: int = 0, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    per_page = 100
    total = db.scalar(select(func.count(AuditLog.id))) or 0
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(max(1, page), pages)
    rows = (
        db.execute(
            select(AuditLog)
            .order_by(AuditLog.at.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
        )
        .scalars()
        .all()
    )
    users = {u.id: u.email for u in db.execute(select(User)).scalars().all()}
    chain = None
    if verify:
        ok, checked, bad_id = verify_audit_chain(db)
        chain = {"ok": ok, "checked": checked, "bad_id": bad_id}
    return render(request, db, "audit.html", rows=rows, users=users, page=page, pages=pages, chain=chain)


# --------------------------------------------------------------------------


@router.get("/admin/calendar", response_class=HTMLResponse)
def leave_calendar(request: Request, month: str | None = None, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    try:
        first = date.fromisoformat((month or date.today().strftime("%Y-%m")) + "-01")
    except ValueError:
        first = date.today().replace(day=1)
    last = date(first.year, first.month, calendar.monthrange(first.year, first.month)[1])

    leaves = (
        db.execute(
            select(LeaveRequest).where(
                LeaveRequest.status == "approved",
                LeaveRequest.date_to >= first,
                LeaveRequest.date_from <= last,
            )
        )
        .scalars()
        .all()
    )
    holidays = {
        h.day: h.name
        for h in db.execute(select(Holiday).where(Holiday.day >= first, Holiday.day <= last))
        .scalars()
        .all()
    }
    by_day: dict = {}
    for leave in leaves:
        day = max(leave.date_from, first)
        end = min(leave.date_to, last)
        while day <= end:
            by_day.setdefault(day, []).append(leave.employee.full_name)
            day += timedelta(days=1)

    cells = []
    day = first - timedelta(days=first.weekday())
    while day <= last:
        cells.append(
            {
                "day": day,
                "in_month": day.month == first.month,
                "names": by_day.get(day, []),
                "holiday": holidays.get(day),
            }
        )
        day += timedelta(days=1)
    while len(cells) % 7:
        cells.append({"day": day, "in_month": False, "names": [], "holiday": None})
        day += timedelta(days=1)

    return render(
        request,
        db,
        "calendar.html",
        cells=cells,
        month_label=first.strftime("%B %Y"),
        prev_month=(first - timedelta(days=1)).strftime("%Y-%m"),
        next_month=(last + timedelta(days=1)).strftime("%Y-%m"),
    )
