from datetime import date

import pyotp
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from auth import hash_password, verify_password
from database import get_db
from i18n import LANGS
from main import (ad_authenticate, audit_log, client_ip, current_user, login_blocked, login_failed, login_succeeded, next_employee_code, normalize_login, redirect_login, render)
from models import Employee, User

import sso

router = APIRouter()


def _login_render(request: Request, db: Session, error: str | None):
    return render(request, db, "login.html", error=error, sso_enabled=sso.load_config(db)["enabled"])


# Auth
# --------------------------------------------------------------------------
@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db)):
    if current_user(request, db):
        return RedirectResponse("/", status_code=303)
    return _login_render(request, db, None)


@router.post("/login")
def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    email = normalize_login(email)
    limit_key = f"{client_ip(request)}:{email}"
    if login_blocked(limit_key):
        return _login_render(request, db, "too_many_attempts")

    user = db.scalar(select(User).where(User.email == email))
    valid = bool(user and user.is_active and verify_password(password, user.password_hash))

    if not valid and ad_authenticate(email, password):
        if user is None:
            employee = Employee(
                code=next_employee_code(db),
                first_name=email.split("@")[0],
                last_name="",
                email=email,
                hire_date=date.today(),
            )
            user = User(
                email=email,
                password_hash=hash_password(os.urandom(24).hex()),
                role="employee",
                locale=request.session.get("lang", "fr"),
                employee=employee,
            )
            db.add_all([employee, user])
            db.commit()
        valid = user.is_active

    if not valid or user is None:
        login_failed(limit_key)
        return _login_render(request, db, "invalid_credentials")
    login_succeeded(limit_key)
    if user.totp_secret:
        request.session["pending_uid"] = user.id
        return RedirectResponse("/login/2fa", status_code=303)
    request.session["uid"] = user.id
    audit_log(db, user, "login")
    return RedirectResponse("/", status_code=303)


@router.get("/login/2fa", response_class=HTMLResponse)
def login_2fa_page(request: Request, db: Session = Depends(get_db)):
    if not request.session.get("pending_uid"):
        return RedirectResponse("/login", status_code=303)
    return render(request, db, "login_2fa.html", error=None)


@router.post("/login/2fa")
def login_2fa_submit(request: Request, code: str = Form(...), db: Session = Depends(get_db)):
    uid = request.session.get("pending_uid")
    user = db.get(User, uid) if uid else None
    if not user or not user.totp_secret:
        return RedirectResponse("/login", status_code=303)
    if not pyotp.TOTP(user.totp_secret).verify(code.strip(), valid_window=1):
        return render(request, db, "login_2fa.html", error="invalid_code")
    request.session.pop("pending_uid", None)
    request.session["uid"] = user.id
    audit_log(db, user, "login_2fa")
    return RedirectResponse("/", status_code=303)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@router.get("/lang/{code}")
def set_lang(code: str, request: Request, db: Session = Depends(get_db)):
    if code in LANGS:
        request.session["lang"] = code
        user = current_user(request, db)
        if user:
            user.locale = code
            db.commit()
    return RedirectResponse(request.headers.get("referer", "/"), status_code=303)


# --------------------------------------------------------------------------
