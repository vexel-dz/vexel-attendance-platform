from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import get_db
from main import format_hours, late_seconds, redirect_login, render, report_rows, require_postmaster
from models import Attendance, Employee, LeaveRequest

router = APIRouter()


# Assistant - natural-language questions (keyword based, fully offline)
# --------------------------------------------------------------------------
def build_answer(db: Session, q: str) -> dict:
    text = q.lower()
    today = date.today()
    month_start = today.replace(day=1)
    lines: list[str] = []
    title = q

    if any(w in text for w in ("late", "retard", "تأخير", "تاخير")):
        rows = (
            db.execute(select(Attendance).where(Attendance.work_date >= month_start))
            .scalars()
            .all()
        )
        counts: dict[int, int] = defaultdict(int)
        for row in rows:
            if late_seconds(row) > 0:
                counts[row.employee_id] += 1
        for employee_id, n in sorted(counts.items(), key=lambda kv: -kv[1]):
            employee = db.get(Employee, employee_id)
            lines.append(f"{employee.full_name if employee else employee_id}: {n} late")
        title = "Late arrivals this month"
    elif any(w in text for w in ("absent", "missing", "manque", "غائب")):
        rows = (
            db.execute(
                select(Attendance).where(
                    Attendance.check_in.is_not(None),
                    Attendance.check_out.is_(None),
                    Attendance.work_date < today,
                )
            )
            .scalars()
            .all()
        )
        for row in rows[:20]:
            employee = db.get(Employee, row.employee_id)
            lines.append(f"{row.work_date} {employee.full_name if employee else row.employee_id} - no check-out")
        title = "Missing check-outs"
    elif any(w in text for w in ("leave", "congé", "conge", "عطلة", "عطل")):
        rows = (
            db.execute(select(LeaveRequest).where(LeaveRequest.status == "pending"))
            .scalars()
            .all()
        )
        for row in rows:
            lines.append(f"{row.employee.full_name}: {row.date_from} -> {row.date_to} ({row.leave_type})")
        title = "Pending leave requests"
    elif any(w.startswith("emp-") for w in text.split()):
        code = next(w for w in text.split() if w.startswith("emp-")).upper()
        employee = db.scalar(select(Employee).where(Employee.code == code))
        if employee:
            rows, totals = report_rows(db, employee.id, month_start, today)
            title = f"{employee.full_name} this month"
            lines.append(f"Hours: {format_hours(totals['worked'])}")
            lines.append(f"Late: {format_hours(totals['late'])}")
            lines.append(f"Overtime: {format_hours(totals['overtime'])}")
            lines.append(f"Days: {len(rows)}")
    elif any(w in text for w in ("today", "aujourd", "اليوم")):
        rows = (
            db.execute(select(Attendance).where(Attendance.work_date == today))
            .scalars()
            .all()
        )
        title = "Today"
        lines.append(f"Punches: {len(rows)}")
        lines.append(f"Open (no check-out): {sum(1 for r in rows if r.check_in and not r.check_out)}")
    else:
        title = "Help"
        lines = [
            "'late' - late arrivals this month",
            "'missing' - sessions without check-out",
            "'leave' - pending leave requests",
            "'EMP-0001' - month summary for that employee",
            "'today' - today's punches",
        ]

    if not lines:
        lines = ["No results."]
    return {"title": title, "lines": lines}


@router.get("/admin/assistant", response_class=HTMLResponse)
def assistant_page(request: Request, q: str | None = None, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    answer = build_answer(db, q) if q else None
    return render(request, db, "assistant.html", q=q, answer=answer)


# --------------------------------------------------------------------------
