"""Punch engine: session math, late/overtime, expected hours and the shared punch logic."""

from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from config import WORK_END, WORK_START
from models import Attendance, Employee, Holiday


def _seconds_between(t_from: time, t_to: time) -> int:
    start = datetime.combine(date.today(), t_from)
    end = datetime.combine(date.today(), t_to)
    return max(0, int((end - start).total_seconds()))


def row_seconds(row: Attendance) -> int:
    if row.check_in and row.check_out:
        return _seconds_between(row.check_in, row.check_out)
    return 0


def _row_shift(row: Attendance):
    """Effective shift for the attendance date: rotation assignment, else default shift."""
    employee = row.employee
    if not employee:
        return None
    for assignment in sorted(
        employee.shift_assignments or [], key=lambda a: a.date_from, reverse=True
    ):
        if assignment.date_from <= row.work_date and (
            assignment.date_to is None or row.work_date <= assignment.date_to
        ):
            return assignment.shift
    return employee.shift


def row_shift_start(row: Attendance) -> time:
    shift = _row_shift(row)
    return shift.start_time if shift else WORK_START


def row_shift_end(row: Attendance) -> time:
    shift = _row_shift(row)
    return shift.end_time if shift else WORK_END


def late_seconds(row: Attendance) -> int:
    start = row_shift_start(row)
    if row.check_in and row.check_in > start:
        return _seconds_between(start, row.check_in)
    return 0


def overtime_seconds(row: Attendance) -> int:
    end = row_shift_end(row)
    if row.check_out and row.check_out > end:
        return _seconds_between(end, row.check_out)
    return 0


def format_hours(seconds: int) -> str:
    hours, minutes = divmod(seconds // 60, 60)
    return f"{hours}h {minutes:02d}m"


def format_signed(seconds: int) -> str:
    sign = "-" if seconds < 0 else ""
    return sign + format_hours(abs(seconds))


def expected_seconds(db: Session, employee: Employee, dfrom: date, dto: date) -> int:
    """Expected working time: weekdays (Mon-Fri) minus holidays, x daily shift hours."""
    shift = employee.shift
    if shift:
        daily = _seconds_between(shift.start_time, shift.end_time)
    else:
        daily = _seconds_between(WORK_START, WORK_END)
    holidays = set(
        db.execute(select(Holiday.day).where(Holiday.day >= dfrom, Holiday.day <= dto))
        .scalars()
        .all()
    )
    days = 0
    current = dfrom
    while current <= dto:
        if current.weekday() < 5 and current not in holidays:
            days += 1
        current += timedelta(days=1)
    return days * daily


def apply_punch(
    db: Session,
    employee_id: int,
    day: date,
    stamp: time,
    mode: str = "auto",
    source: str = "kiosk",
    created_by: int | None = None,
) -> str:
    """Punch one session with the requested mode (auto / in / out). Returns the direction."""
    mode = mode if mode in ("in", "out") else "auto"
    open_session = db.scalar(
        select(Attendance).where(
            Attendance.employee_id == employee_id,
            Attendance.work_date == day,
            Attendance.check_in.is_not(None),
            Attendance.check_out.is_(None),
        )
    )
    if mode == "in":
        if open_session is None:
            db.add(
                Attendance(
                    employee_id=employee_id,
                    work_date=day,
                    check_in=stamp,
                    source=source,
                    created_by=created_by,
                )
            )
        return "in"
    if mode == "out":
        if open_session:
            open_session.check_out = stamp
        return "out"
    if open_session:
        open_session.check_out = stamp
        return "out"
    db.add(
        Attendance(
            employee_id=employee_id,
            work_date=day,
            check_in=stamp,
            source=source,
            created_by=created_by,
        )
    )
    return "in"
