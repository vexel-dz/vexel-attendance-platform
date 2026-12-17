import os

os.environ.setdefault("DATABASE_URL", "sqlite:///./test_api.db")
os.environ.setdefault("DEVICE_API_KEY", "test-device-key")
os.environ.setdefault("SECRET_KEY", "test-secret")

from fastapi.testclient import TestClient  # noqa: E402

import main as app_main  # noqa: E402
from auth import hash_password  # noqa: E402
from database import SessionLocal  # noqa: E402
from models import Employee, User  # noqa: E402

client = TestClient(app_main.app)

DEVICE_HEADERS = {"X-Device-Key": os.environ.get("DEVICE_API_KEY") or "test-device-key"}


def _ensure_employee(code="EMP-TEST"):
    with SessionLocal() as db:
        employee = db.query(Employee).filter_by(code=code).first()
        if employee is None:
            employee = Employee(code=code, first_name="Test", last_name="User")
            db.add(employee)
            db.commit()
        return employee.id


def _ensure_user(email="qa@vexel-soft.dz", password="qa123456"):
    with SessionLocal() as db:
        user = db.query(User).filter_by(email=email).first()
        if user is None:
            db.add(User(email=email, password_hash=hash_password(password), role="employee", locale="fr", is_active=True))
            db.commit()


def test_health():
    assert client.get("/api/health").status_code == 200


def test_device_punch_requires_key():
    r = client.post("/api/device/punch", json={"employee_code": "EMP-TEST", "direction": "in"})
    assert r.status_code == 401


def test_device_punch_with_key():
    _ensure_employee()
    r = client.post(
        "/api/device/punch",
        json={"employee_code": "EMP-TEST", "direction": "in"},
        headers=DEVICE_HEADERS,
    )
    assert r.status_code == 200
    assert r.json()["ok"] is True
    r2 = client.post(
        "/api/device/punch",
        json={"employee_code": "EMP-TEST", "direction": "out"},
        headers=DEVICE_HEADERS,
    )
    assert r2.status_code == 200


def test_iclock_handshake():
    r = client.get("/iclock/cdata", params={"SN": "TEST", "options": "all"})
    assert r.status_code == 200
    assert "GET OPTION FROM" in r.text


def test_login_page():
    assert client.get("/login").status_code == 200


def test_api_login_bad_credentials():
    r = client.post("/api/v1/login", json={"email": "nobody", "password": "x"})
    assert r.status_code == 401


def test_api_login_and_me():
    _ensure_user()
    r = client.post("/api/v1/login", json={"email": "qa", "password": "qa123456"})
    assert r.status_code == 200
    token = r.json()["token"]
    me = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "qa@vexel-soft.dz"
