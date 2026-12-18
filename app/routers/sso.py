import json

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from database import get_db
from main import audit_log, redirect_login, render, require_superadmin

import sso

router = APIRouter()


@router.get("/sso/login")
def sso_login(request: Request, db: Session = Depends(get_db)):
    cfg = sso.load_config(db)
    if not cfg["enabled"] or not cfg["issuer_url"] or not cfg["client_id"]:
        return RedirectResponse("/login", status_code=303)
    verifier, challenge = sso.pkce_pair()
    state, nonce = sso.random_token(), sso.random_token()
    request.session["sso_state"] = state
    request.session["sso_verifier"] = verifier
    request.session["sso_nonce"] = nonce
    return RedirectResponse(sso.authorization_url(cfg, state, nonce, challenge), status_code=303)


@router.get("/sso/callback")
def sso_callback(
    request: Request,
    code: str = "",
    state: str = "",
    db: Session = Depends(get_db),
):
    expected_state = request.session.pop("sso_state", None)
    verifier = request.session.pop("sso_verifier", "")
    if not code or not state or state != expected_state:
        return RedirectResponse("/login?error=sso_state", status_code=303)

    cfg = sso.load_config(db)
    try:
        claims = sso.exchange_code(cfg, code, verifier)
        user = sso.link_or_provision(db, claims)
    except Exception as exc:  # noqa: BLE001 - report a stable error to the user
        audit_log(db, None, "sso_login_failed", str(exc)[:200])
        return RedirectResponse("/login?error=sso_failed", status_code=303)

    role = sso.role_from_claims(cfg, claims)
    user.role = role
    department = sso.department_from_claims(claims)
    if department and role == "DeptSupervisor":
        user.department_scope = department
    db.commit()

    request.session["uid"] = user.id
    audit_log(db, user, "sso_login", role)
    return RedirectResponse("/", status_code=303)


@router.get("/admin/sso", response_class=HTMLResponse)
def sso_settings(request: Request, saved: str = "", db: Session = Depends(get_db)):
    admin = require_superadmin(request, db)
    if not admin:
        return redirect_login()
    cfg = sso.load_config(db)
    masked = dict(cfg)
    masked["client_secret"] = sso.mask(cfg["client_secret"])
    return render(request, db, "sso.html", cfg=masked, saved=saved)


@router.post("/admin/sso/save")
def sso_save(
    request: Request,
    enabled: str = Form("0"),
    provider_name: str = Form("Casdoor"),
    issuer_url: str = Form(""),
    client_id: str = Form(""),
    client_secret: str = Form(""),
    redirect_uri: str = Form(""),
    role_claim: str = Form("tag"),
    role_map: str = Form("{}"),
    default_role: str = Form("Member"),
    db: Session = Depends(get_db),
):
    admin = require_superadmin(request, db)
    if not admin:
        return redirect_login()

    try:
        parsed_map = json.loads(role_map or "{}")
        if not isinstance(parsed_map, dict):
            raise ValueError
    except ValueError:
        return RedirectResponse("/admin/sso?saved=invalid_role_map", status_code=303)

    values = {
        "sso_enabled": "1" if enabled in ("1", "on", "true") else "0",
        "sso_provider_name": provider_name.strip(),
        "sso_issuer_url": issuer_url.strip().rstrip("/"),
        "sso_client_id": client_id.strip(),
        "sso_redirect_uri": redirect_uri.strip(),
        "sso_role_claim": role_claim.strip() or "tag",
        "sso_role_map": json.dumps(parsed_map),
        "sso_default_role": default_role.strip() or "Member",
    }
    for key, value in values.items():
        sso.set_setting(db, key, value)
    if client_secret.strip() and not client_secret.startswith("••"):
        sso.set_setting(db, "sso_client_secret", sso.encrypt_secret(client_secret.strip()))

    audit_log(db, admin, "sso_settings", provider_name.strip())
    return RedirectResponse("/admin/sso?saved=1", status_code=303)
