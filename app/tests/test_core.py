import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_ci.db")

from datetime import date, time  # noqa: E402

import main as app_main  # noqa: E402
from auth import hash_password, verify_password  # noqa: E402
from i18n import is_rtl, translator  # noqa: E402
from models import Attendance, User  # noqa: E402


def make_row(ci, co):
    return Attendance(employee_id=1, work_date=date(2026, 1, 5), check_in=ci, check_out=co)


def test_password_roundtrip():
    stored = hash_password("Secret123")
    assert verify_password("Secret123", stored)
    assert not verify_password("wrong", stored)


def test_format_hours():
    assert app_main.format_hours(0) == "0h 00m"
    assert app_main.format_hours(3600) == "1h 00m"
    assert app_main.format_hours(3660) == "1h 01m"


def test_late_and_overtime():
    row = make_row(time(8, 30), time(16, 15))
    assert app_main.late_seconds(row) == 1800
    assert app_main.overtime_seconds(row) == 900
    assert app_main.row_seconds(row) == 7 * 3600 + 45 * 60


def test_no_late_when_early():
    row = make_row(time(7, 45), time(16, 0))
    assert app_main.late_seconds(row) == 0
    assert app_main.overtime_seconds(row) == 0


def test_token_roundtrip():
    user = User(id=42, email="a@b.c", password_hash="x", role="employee")
    data = app_main.read_token(app_main.make_token(user))
    assert data and data["uid"] == 42


def test_translations():
    assert translator("fr")("late") == "Retard"
    assert translator("ar")("late") == "التأخير"
    assert is_rtl("ar") and not is_rtl("en")


def test_health_endpoint():
    from fastapi.testclient import TestClient

    client = TestClient(app_main.app)
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_shift_aware_overtime():
    from models import Employee, Shift

    shift = Shift(name="Morning", start_time=time(7, 0), end_time=time(15, 0))
    employee = Employee(code="EMP-9", first_name="A", last_name="B", shift=shift)
    row = Attendance(
        employee_id=1,
        work_date=date(2026, 1, 6),
        check_in=time(7, 30),
        check_out=time(15, 30),
        employee=employee,
    )
    assert app_main.late_seconds(row) == 30 * 60
    assert app_main.overtime_seconds(row) == 30 * 60
