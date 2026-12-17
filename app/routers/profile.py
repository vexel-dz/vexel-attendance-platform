import pyotp
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from auth import hash_password, verify_password
from database import get_db
from main import audit_log, current_user, qr_svg, redirect_login, render, sync_mailbox_password

router = APIRouter()


@router.get("/profile", response_class=HTMLResponse)
def profile_page(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect_login()
    return render(request, db, "profile.html", error=None, changed=False, totp_enabled=bool(user.totp_secret))


@router.post("/profile/password")
def profile_password(
    request: Request,
    current: str = Form(...),
    new: str = Form(...),
    db: Session = Depends(get_db),
):
    user = current_user(request, db)
    if not user:
        return redirect_login()
    if not verify_password(current, user.password_hash):
        return render(request, db, "profile.html", error="wrong_password", changed=False)
    if len(new) < 8:
        return render(request, db, "profile.html", error="password_short", changed=False)
    user.password_hash = hash_password(new)
    db.commit()
    if user.employee and user.employee.email:
        sync_mailbox_password(user.employee.email, new)
    audit_log(db, user, "password_change")
    return render(request, db, "profile.html", error=None, changed=True)


@router.post("/profile/pin")
def profile_pin(
    request: Request,
    current: str = Form(...),
    pin: str = Form(...),
    db: Session = Depends(get_db),
):
    user = current_user(request, db)
    if not user:
        return redirect_login()
    if not user.employee:
        return RedirectResponse("/", status_code=303)
    if not verify_password(current, user.password_hash):
        return render(request, db, "profile.html", error="wrong_password", changed=False)
    pin = pin.strip()
    if not (pin.isdigit() and 4 <= len(pin) <= 6):
        return render(request, db, "profile.html", error="pin_invalid", changed=False)
    user.employee.pin_hash = hash_password(pin)
    db.commit()
    audit_log(db, user, "pin_change")
    return render(request, db, "profile.html", error=None, changed=False, pin_changed=True)


@router.post("/profile/2fa/setup")
def setup_2fa(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect_login()
    request.session["totp_pending"] = pyotp.random_base32()
    return RedirectResponse("/profile/2fa", status_code=303)


@router.get("/profile/2fa", response_class=HTMLResponse)
def setup_2fa_page(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect_login()
    secret = request.session.get("totp_pending")
    if not secret:
        return RedirectResponse("/profile", status_code=303)
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="Vexel Soft")
    return render(request, db, "profile_2fa.html", qr=qr_svg(uri), secret=secret, error=None)


@router.post("/profile/2fa/enable")
def enable_2fa(request: Request, code: str = Form(...), db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect_login()
    secret = request.session.get("totp_pending")
    if not secret:
        return RedirectResponse("/profile", status_code=303)
    if not pyotp.TOTP(secret).verify(code.strip(), valid_window=1):
        uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="Vexel Soft")
        return render(request, db, "profile_2fa.html", qr=qr_svg(uri), secret=secret, error="invalid_code")
    user.totp_secret = secret
    db.commit()
    request.session.pop("totp_pending", None)
    audit_log(db, user, "2fa_enabled")
    return RedirectResponse("/profile", status_code=303)


@router.post("/profile/2fa/disable")
def disable_2fa(request: Request, password: str = Form(...), db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect_login()
    if not verify_password(password, user.password_hash):
        return render(request, db, "profile.html", error="wrong_password", changed=False, totp_enabled=bool(user.totp_secret))
    user.totp_secret = None
    db.commit()
    audit_log(db, user, "2fa_disabled")
    return render(request, db, "profile.html", error=None, changed=False, totp_enabled=False)
