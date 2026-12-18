import calendar
import csv
import io
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session
from weasyprint import HTML

from database import get_db
from i18n import is_rtl, translator
from main import (
    BASE_DIR,
    department_scope as department_scope_of,
    expected_seconds,
    format_hours,
    format_signed,
    overtime_seconds,
    redirect_login,
    render,
    report_rows,
    require_postmaster,
    templates,
)
from models import Employee, LeaveRequest

from services.xlsx import build_xlsx

router = APIRouter()

# Admin: reports + PDF statement + CSV export
# --------------------------------------------------------------------------
@router.get("/admin/reports", response_class=HTMLResponse)
def reports_page(
    request: Request,
    employee_id: int | None = None,
    dfrom: str | None = None,
    dto: str | None = None,
    db: Session = Depends(get_db),
):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    scope = department_scope_of(admin)
    employees_query = select(Employee).order_by(Employee.last_name)
    if scope:
        employees_query = employees_query.where(Employee.department == scope)
    employees = db.execute(employees_query).scalars().all()
    rows = None
    total = None
    employee = None
    totals = None
    totals_fmt = None
    expected_fmt = None
    diff_fmt = None
    if employee_id and dfrom and dto:
        employee = db.get(Employee, employee_id)
        if scope and employee and employee.department != scope:
            return RedirectResponse("/admin/reports", status_code=303)
        start_d, end_d = date.fromisoformat(dfrom), date.fromisoformat(dto)
        rows, totals = report_rows(db, employee_id, start_d, end_d)
        total = format_hours(totals["worked"])
        totals_fmt = {
            "late": format_hours(totals["late"]),
            "overtime": format_hours(totals["overtime"]),
        }
        expected = expected_seconds(db, employee, start_d, end_d)
        expected_fmt = format_hours(expected)
        diff_fmt = format_signed(totals["worked"] - expected)
    return render(
        request,
        db,
        "reports.html",
        employees=employees,
        rows=rows,
        total=total,
        totals=totals,
        totals_fmt=totals_fmt,
        expected=expected_fmt,
        diff=diff_fmt,
        employee=employee,
        employee_id=employee_id,
        dfrom=dfrom,
        dto=dto,
    )


@router.get("/admin/reports/pdf")
def reports_pdf(
    request: Request,
    employee_id: int,
    dfrom: str,
    dto: str,
    db: Session = Depends(get_db),
):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    employee = db.get(Employee, employee_id)
    if not employee:
        return RedirectResponse("/admin/reports", status_code=303)
    scope = department_scope_of(admin)
    if scope and employee.department != scope:
        return RedirectResponse("/admin/reports", status_code=303)

    start, end = date.fromisoformat(dfrom), date.fromisoformat(dto)
    rows, totals = report_rows(db, employee_id, start, end)
    expected = expected_seconds(db, employee, start, end)
    lang = request.session.get("lang") or admin.locale
    html = templates.env.get_template("statement_pdf.html").render(
        employee=employee,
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
    filename = f"statement_{employee.code}_{start.isoformat()}_{end.isoformat()}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/admin/reports/csv")
def reports_csv(
    request: Request,
    employee_id: int,
    dfrom: str,
    dto: str,
    db: Session = Depends(get_db),
):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    employee = db.get(Employee, employee_id)
    if not employee:
        return RedirectResponse("/admin/reports", status_code=303)
    scope = department_scope_of(admin)
    if scope and employee.department != scope:
        return RedirectResponse("/admin/reports", status_code=303)
    start, end = date.fromisoformat(dfrom), date.fromisoformat(dto)
    rows, totals = report_rows(db, employee_id, start, end)

    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(["date", "check_in", "check_out", "worked", "late", "overtime", "source", "note"])
    for r in rows:
        writer.writerow(
            [
                r.work_date.isoformat(),
                r.check_in.strftime("%H:%M") if r.check_in else "",
                r.check_out.strftime("%H:%M") if r.check_out else "",
                format_hours(row_seconds(r)),
                format_hours(late_seconds(r)),
                format_hours(overtime_seconds(r)),
                r.source,
                (r.note or "").replace("\n", " "),
            ]
        )
    writer.writerow([])
    writer.writerow(["TOTAL", "", "", format_hours(totals["worked"]), format_hours(totals["late"]), format_hours(totals["overtime"]), "", ""])
    filename = f"statement_{employee.code}_{start.isoformat()}_{end.isoformat()}.csv"
    return Response(
        content="\ufeff" + buf.getvalue(),  # BOM so Excel opens UTF-8 correctly
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


XLSX_HEADERS = {
    "ar": ["التاريخ", "الدخول", "الخروج", "الساعات", "التأخير", "الإضافي", "المصدر"],
    "fr": ["Date", "Entrée", "Sortie", "Heures", "Retard", "Heures sup.", "Source"],
    "en": ["Date", "Check-in", "Check-out", "Hours", "Late", "Overtime", "Source"],
}


@router.get("/admin/reports/xlsx")
def reports_xlsx(
    request: Request,
    employee_id: int,
    dfrom: str,
    dto: str,
    db: Session = Depends(get_db),
):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    employee = db.get(Employee, employee_id)
    if not employee:
        return RedirectResponse("/admin/reports", status_code=303)
    scope = department_scope_of(admin)
    if scope and employee.department != scope:
        return RedirectResponse("/admin/reports", status_code=303)

    start, end = date.fromisoformat(dfrom), date.fromisoformat(dto)
    rows, totals = report_rows(db, employee_id, start, end)
    lang = request.session.get("lang") or admin.locale
    lang = lang if lang in XLSX_HEADERS else "en"

    data = [list(XLSX_HEADERS[lang])]
    for row in rows:
        data.append(
            [
                row.work_date.isoformat(),
                row.check_in.strftime("%H:%M") if row.check_in else "",
                row.check_out.strftime("%H:%M") if row.check_out else "",
                format_hours(row_seconds(row)),
                format_hours(late_seconds(row)),
                format_hours(overtime_seconds(row)),
                row.source,
            ]
        )
    data.append(
        [
            "TOTAL",
            "",
            "",
            format_hours(totals["worked"]),
            format_hours(totals["late"]),
            format_hours(totals["overtime"]),
            "",
        ]
    )
    content = build_xlsx(data, rtl=(lang == "ar"))
    filename = f"statement_{employee.code}_{start.isoformat()}_{end.isoformat()}.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _statement_data(db, admin, employee_id, dfrom, dto, request):
    """Shared scoped statement data; returns None when not permitted."""
    employee = db.get(Employee, employee_id)
    if not employee:
        return None
    scope = department_scope_of(admin)
    if scope and employee.department != scope:
        return None
    start, end = date.fromisoformat(dfrom), date.fromisoformat(dto)
    rows, totals = report_rows(db, employee_id, start, end)
    expected = expected_seconds(db, employee, start, end)
    lang = request.session.get("lang") or admin.locale
    lang = lang if lang in ("ar", "fr", "en") else "en"
    return {
        "employee": employee,
        "rows": rows,
        "totals": totals,
        "dfrom": start,
        "dto": end,
        "total": format_hours(totals["worked"]),
        "total_late": format_hours(totals["late"]),
        "total_overtime": format_hours(totals["overtime"]),
        "expected": format_hours(expected),
        "difference": format_signed(totals["worked"] - expected),
        "lang": lang,
        "rtl": lang == "ar",
        "generated": datetime.now(),
    }


@router.get("/admin/reports/print", response_class=HTMLResponse)
def reports_print(
    request: Request,
    employee_id: int,
    dfrom: str,
    dto: str,
    db: Session = Depends(get_db),
):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    data = _statement_data(db, admin, employee_id, dfrom, dto, request)
    if data is None:
        return RedirectResponse("/admin/reports", status_code=303)
    return templates.TemplateResponse(request, "print_statement.html", data)


@router.get("/admin/reports/statement.pdf")
def reports_statement_pdf(
    request: Request,
    employee_id: int,
    dfrom: str,
    dto: str,
    db: Session = Depends(get_db),
):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    data = _statement_data(db, admin, employee_id, dfrom, dto, request)
    if data is None:
        return RedirectResponse("/admin/reports", status_code=303)
    html = templates.env.get_template("print_statement.html").render(data)
    pdf = HTML(string=html, base_url=str(BASE_DIR)).write_pdf()
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="statement.pdf"'},
    )


@router.get("/admin/analytics", response_class=HTMLResponse)
def analytics_page(request: Request, db: Session = Depends(get_db)):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    scope = department_scope_of(admin)
    today = date.today()

    employees_query = select(Employee).where(Employee.is_active)
    if scope:
        employees_query = employees_query.where(Employee.department == scope)
    employees = db.execute(employees_query).scalars().all()

    today_rows = (
        db.execute(select(Attendance).where(Attendance.work_date == today)).scalars().all()
    )
    if scope:
        today_rows = [r for r in today_rows if r.employee and r.employee.department == scope]
    punched = {r.employee_id for r in today_rows if r.check_in}
    on_leave = {
        leave.employee_id
        for leave in db.execute(
            select(LeaveRequest).where(
                LeaveRequest.status == "approved",
                LeaveRequest.date_from <= today,
                LeaveRequest.date_to >= today,
            )
        )
        .scalars()
        .all()
    }
    unexcused = [e for e in employees if e.id not in punched and e.id not in on_leave]

    week_ago = today - timedelta(days=7)
    recent = (
        db.execute(
            select(Attendance).where(
                Attendance.work_date >= week_ago, Attendance.work_date < today
            )
        )
        .scalars()
        .all()
    )
    if scope:
        recent = [r for r in recent if r.employee and r.employee.department == scope]
    missed = [r for r in recent if r.check_in and not r.check_out]
    late_counts: dict[int, int] = {}
    for row in recent:
        if late_seconds(row) > 0:
            late_counts[row.employee_id] = late_counts.get(row.employee_id, 0) + 1
    tardiness = sorted(
        ((e, late_counts[e.id]) for e in employees if late_counts.get(e.id, 0) >= 3),
        key=lambda item: -item[1],
    )

    departments: dict[str, dict[str, int]] = {}
    for employee in employees:
        stats = departments.setdefault(
            employee.department or "-", {"employees": 0, "punches": 0, "late": 0}
        )
        stats["employees"] += 1
    for row in today_rows:
        name = (row.employee.department if row.employee else None) or "-"
        stats = departments.setdefault(name, {"employees": 0, "punches": 0, "late": 0})
        if row.check_in:
            stats["punches"] += 1
        if late_seconds(row) > 0:
            stats["late"] += 1
    scorecards = [
        {
            "department": name,
            **stats,
            "score": 100
            if stats["punches"] == 0
            else max(0, 100 - stats["late"] * 100 // max(stats["punches"], 1)),
        }
        for name, stats in sorted(departments.items())
    ]

    return render(
        request,
        db,
        "analytics.html",
        unexcused=unexcused,
        missed=missed[:20],
        tardiness=tardiness,
        scorecards=scorecards,
    )


@router.get("/admin/payroll")
def payroll_csv(request: Request, month: str | None = None, db: Session = Depends(get_db)):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    month = month or date.today().strftime("%Y-%m")
    year, mon = (int(part) for part in month.split("-"))
    first = date(year, mon, 1)
    last = date(year, mon, calendar.monthrange(year, mon)[1])

    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(
        ["code", "name", "department", "days_worked", "hours", "late", "overtime", "overtime_approved", "overtime_pending", "leave_days_approved"]
    )
    employees = db.execute(select(Employee).order_by(Employee.last_name)).scalars().all()
    scope = department_scope_of(admin)
    if scope:
        employees = [e for e in employees if e.department == scope]
    for emp in employees:
        rows, totals = report_rows(db, emp.id, first, last)
        approved_ot = sum(overtime_seconds(r) for r in rows if r.overtime_status == "approved")
        leave_days = sum(
            l.days
            for l in db.execute(
                select(LeaveRequest).where(
                    LeaveRequest.employee_id == emp.id,
                    LeaveRequest.status == "approved",
                    LeaveRequest.date_to >= first,
                    LeaveRequest.date_from <= last,
                )
            )
            .scalars()
            .all()
        )
        writer.writerow(
            [
                emp.code,
                emp.full_name,
                emp.department or "",
                sum(1 for r in rows if r.check_in),
                format_hours(totals["worked"]),
                format_hours(totals["late"]),
                format_hours(totals["overtime"]),
                format_hours(approved_ot),
                format_hours(totals["overtime"] - approved_ot),
                leave_days,
            ]
        )
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="payroll_{month}.csv"'},
    )


@router.get("/admin/payroll/pdf")
def payroll_pdf(request: Request, employee_id: int, dfrom: str, dto: str, db: Session = Depends(get_db)):
    admin = require_postmaster(request, db)
    if not admin:
        return redirect_login()
    employee = db.get(Employee, employee_id)
    if not employee:
        return RedirectResponse("/admin/reports", status_code=303)
    start, end = date.fromisoformat(dfrom), date.fromisoformat(dto)
    rows, totals = report_rows(db, employee_id, start, end)
    approved_ot = sum(overtime_seconds(r) for r in rows if r.overtime_status == "approved")
    leave_days = sum(
        l.days
        for l in db.execute(
            select(LeaveRequest).where(
                LeaveRequest.employee_id == employee_id,
                LeaveRequest.status == "approved",
                LeaveRequest.date_to >= start,
                LeaveRequest.date_from <= end,
            )
        )
        .scalars()
        .all()
    )
    expected = expected_seconds(db, employee, start, end)
    lang = request.session.get("lang") or admin.locale
    html = templates.env.get_template("payslip_pdf.html").render(
        employee=employee,
        dfrom=start,
        dto=end,
        rows=rows,
        days=sum(1 for r in rows if r.check_in),
        worked=format_hours(totals["worked"]),
        late=format_hours(totals["late"]),
        overtime=format_hours(totals["overtime"]),
        overtime_approved=format_hours(approved_ot),
        leave_days=leave_days,
        expected=format_hours(expected),
        difference=format_signed(totals["worked"] - expected),
        t=translator(lang),
        lang=lang,
        rtl=is_rtl(lang),
        generated=datetime.now(),
    )
    pdf = HTML(string=html, base_url=str(BASE_DIR)).write_pdf()
    filename = f"payslip_{employee.code}_{start.isoformat()}_{end.isoformat()}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --------------------------------------------------------------------------
