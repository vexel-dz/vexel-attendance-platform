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


def test_audit_chain_and_tamper_detection():
    from sqlalchemy import select

    from database import SessionLocal
    from models import AuditLog

    with SessionLocal() as db:
        app_main.audit_log(db, None, "chain_test_a", "one")
        app_main.audit_log(db, None, "chain_test_b", "two")
        ok, checked, bad = app_main.verify_audit_chain(db)
        assert ok and bad is None and checked >= 2

        row = db.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(1)).scalar_one()
        row.detail = "tampered"
        db.commit()
        ok2, _checked2, bad2 = app_main.verify_audit_chain(db)
        assert not ok2 and bad2 == row.id


def test_merkle_root_and_proof():
    import hashlib

    from services.merkle import merkle_proof, merkle_root, verify_proof

    leaves = [hashlib.sha256(f"leaf-{i}".encode()).hexdigest() for i in range(7)]
    root = merkle_root(leaves)
    for i, leaf in enumerate(leaves):
        assert verify_proof(leaf, merkle_proof(leaves, i), root)
    assert not verify_proof(leaves[0], merkle_proof(leaves, 1), root)
    assert merkle_root([]) == "0" * 64


def test_rbac_role_groups_and_department_scope():
    from models import User

    def make(role, scope=None):
        return User(id=1, email="x@y", password_hash="x", role=role, department_scope=scope)

    # legacy postmaster still maps to the top tier
    assert app_main.is_superadmin(make("postmaster"))
    assert app_main.is_superadmin(make("SuperAdmin"))
    assert app_main.is_staff(make("HRAdmin"))
    assert app_main.is_staff(make("DeptSupervisor"))
    assert app_main.is_staff(make("PayrollOfficer"))
    assert app_main.is_approver(make("DeptSupervisor"))
    assert app_main.is_payroll(make("PayrollOfficer"))
    assert app_main.is_member(make("Member"))
    assert app_main.is_member(make("employee"))
    assert not app_main.is_staff(make("Member"))

    # department scoping only applies to DeptSupervisor
    assert app_main.department_scope(make("DeptSupervisor", "Sales")) == "Sales"
    assert app_main.department_scope(make("HRAdmin", "Sales")) is None
    assert app_main.department_scope(make("Member")) is None


def test_sso_secret_encryption_pkce_and_role_mapping():
    import base64
    import hashlib

    import sso

    stored = sso.encrypt_secret("client-secret-123")
    assert stored.startswith("enc1:")
    assert "client-secret-123" not in stored
    assert sso.decrypt_secret(stored) == "client-secret-123"
    # corrupted or truncated ciphertext fails closed
    assert sso.decrypt_secret("enc1:AAAA") == ""
    assert sso.decrypt_secret(stored[:-4] + "AAAA") == ""

    verifier, challenge = sso.pkce_pair()
    expected = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    assert challenge == expected
    assert 43 <= len(verifier) <= 128

    cfg = {"role_claim": "tag", "role_map": sso.DEFAULT_ROLE_MAP, "default_role": "Member"}
    assert sso.role_from_claims(cfg, {"tag": "att_hr"}) == "HRAdmin"
    assert sso.role_from_claims(cfg, {"tag": ["x", "att_supervisor"]}) == "DeptSupervisor"
    assert sso.role_from_claims(cfg, {}) == "Member"
    assert sso.department_from_claims({"department": "Sales"}) == "Sales"
    assert sso.department_from_claims({"groups": ["G1", "G2"]}) == "G1"
    assert sso.department_from_claims({}) is None


def test_erp_backoff_and_lan_policy():
    import erp

    assert erp.backoff_seconds(1) == 30
    assert erp.backoff_seconds(2) == 60
    assert erp.backoff_seconds(3) == 120
    assert erp.backoff_seconds(20) == 3600  # capped

    assert erp.is_lan_url("http://10.10.10.50:8000")
    assert erp.is_lan_url("http://erp.vexel-soft.dz")
    assert erp.is_lan_url("http://localhost:8069")
    assert not erp.is_lan_url("https://demo.dolibarr.org")
    assert not erp.is_lan_url("ftp://10.0.0.1")
    assert not erp.is_lan_url("")


def test_xlsx_writer_valid_zip_rtl_and_escaping():
    import zipfile
    from io import BytesIO

    from services.xlsx import build_xlsx

    content = build_xlsx(
        [["Name", "Hours"], ["A <B> & C", 12], ["صالح", 3.5]], rtl=True
    )
    with zipfile.ZipFile(BytesIO(content)) as archive:
        names = archive.namelist()
        assert "xl/worksheets/sheet1.xml" in names
        assert "[Content_Types].xml" in names
        sheet = archive.read("xl/worksheets/sheet1.xml").decode()
        assert 'rightToLeft="1"' in sheet
        assert "A &lt;B&gt; &amp; C" in sheet
        assert "<v>12</v>" in sheet
        assert "صالح" in sheet


def test_totp_kiosk_roundtrip_and_window():
    from services.totp import STEP_SECONDS, code_at, seconds_left, verify

    secret = b"kiosk-shared-secret"
    now = 1_700_000_000
    code = code_at(secret, now)
    assert len(code) == 6
    assert verify(secret, now, code)
    assert verify(secret, now + STEP_SECONDS, code)  # one step of skew
    assert not verify(secret, now + 3 * STEP_SECONDS, code)
    assert not verify(secret, now, "000000") or code == "000000"
    assert seconds_left(now) == STEP_SECONDS - now % STEP_SECONDS


def test_print_statement_renders_pdf_offline():
    from datetime import datetime

    from weasyprint import HTML

    import main as app_main

    html = app_main.templates.env.get_template("print_statement.html").render(
        employee=None,
        rows=[],
        totals={"worked": 0, "late": 0, "overtime": 0},
        dfrom=date(2026, 1, 1),
        dto=date(2026, 1, 31),
        total="0h 00m",
        total_late="0h 00m",
        total_overtime="0h 00m",
        expected="0h 00m",
        difference="0h 00m",
        lang="ar",
        rtl=True,
        generated=datetime.now(),
    )
    assert 'dir="rtl"' in html
    pdf = HTML(string=html).write_pdf()
    assert pdf[:5] == b"%PDF-"


def test_anchor_validates_root():
    from services.anchor import anchor_root

    for bad in ("", "zz", "ab" * 31, "0x" + "zz" * 32):
        try:
            anchor_root(bad, rpc_url="http://127.0.0.1:1")
            raise AssertionError(f"accepted invalid root: {bad!r}")
        except ValueError:
            pass
