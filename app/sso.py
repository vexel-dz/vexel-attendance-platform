"""Local-LAN Casdoor OIDC SSO (Authorization Code + PKCE).

Secrets are stored in SQLite encrypted with an HMAC-SHA256 counter-mode
stream cipher authenticated by an HMAC tag, keyed from SECRET_KEY - no
external crypto dependency, so the stack stays fully offline-installable.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import urllib.parse
import urllib.request

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from auth import hash_password
from config import SECRET_KEY
from models import AppSetting, Employee, User

DEFAULT_ROLE_MAP = {
    "att_superadmin": "SuperAdmin",
    "att_hr": "HRAdmin",
    "att_supervisor": "DeptSupervisor",
    "att_payroll": "PayrollOfficer",
    "att_member": "Member",
}


# ---------------------------------------------------------------------------
# Secret storage: HMAC-SHA256 stream cipher + authentication tag
# ---------------------------------------------------------------------------
def _cipher_key() -> bytes:
    return hashlib.sha256(("sso-secret:" + (SECRET_KEY or "")).encode()).digest()


def _keystream(nonce: bytes, length: int) -> bytes:
    key = _cipher_key()
    blocks = []
    counter = 0
    while sum(len(block) for block in blocks) < length:
        blocks.append(
            hmac.new(key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        )
        counter += 1
    return b"".join(blocks)[:length]


def encrypt_secret(plain: str) -> str:
    if not plain:
        return ""
    nonce = secrets.token_bytes(16)
    stream = _keystream(nonce, len(plain.encode()))
    cipher = bytes(a ^ b for a, b in zip(plain.encode(), stream))
    tag = hmac.new(_cipher_key(), nonce + cipher, hashlib.sha256).digest()[:16]
    return "enc1:" + base64.urlsafe_b64encode(nonce + tag + cipher).decode()


def decrypt_secret(stored: str) -> str:
    if not stored:
        return ""
    if not stored.startswith("enc1:"):
        return stored
    try:
        raw = base64.urlsafe_b64decode(stored[5:])
    except ValueError:
        return ""
    if len(raw) < 33:
        return ""
    nonce, tag, cipher = raw[:16], raw[16:32], raw[32:]
    expected = hmac.new(_cipher_key(), nonce + cipher, hashlib.sha256).digest()[:16]
    if not hmac.compare_digest(tag, expected):
        return ""  # fail closed: wrong key or tampered ciphertext
    stream = _keystream(nonce, len(cipher))
    return bytes(a ^ b for a, b in zip(cipher, stream)).decode(errors="replace")


def mask(value: str) -> str:
    if not value:
        return ""
    return "••••••" + value[-4:]


# ---------------------------------------------------------------------------
# Settings (DB overrides .env defaults)
# ---------------------------------------------------------------------------
def get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.get(AppSetting, key)
    return row.value if row and row.value is not None else default


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(AppSetting, key)
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))
    db.commit()


def _env(key: str, default: str) -> str:
    return os.environ.get(key) or default


def load_config(db: Session) -> dict:
    role_map_raw = get_setting(db, "sso_role_map", _env("SSO_ROLE_MAP", ""))
    try:
        role_map = json.loads(role_map_raw) if role_map_raw else dict(DEFAULT_ROLE_MAP)
        if not isinstance(role_map, dict):
            role_map = dict(DEFAULT_ROLE_MAP)
    except ValueError:
        role_map = dict(DEFAULT_ROLE_MAP)
    enabled_raw = get_setting(db, "sso_enabled", _env("SSO_ENABLED", "0"))
    return {
        "enabled": enabled_raw.lower() in ("1", "true", "on", "yes"),
        "provider_name": get_setting(db, "sso_provider_name", _env("SSO_PROVIDER_NAME", "Casdoor")),
        "issuer_url": get_setting(db, "sso_issuer_url", _env("SSO_ISSUER_URL", "")).rstrip("/"),
        "client_id": get_setting(db, "sso_client_id", _env("SSO_CLIENT_ID", "")),
        "client_secret": decrypt_secret(
            get_setting(db, "sso_client_secret", _env("SSO_CLIENT_SECRET", ""))
        ),
        "redirect_uri": get_setting(db, "sso_redirect_uri", _env("SSO_REDIRECT_URI", "")),
        "role_claim": get_setting(db, "sso_role_claim", _env("SSO_ROLE_CLAIM", "tag")),
        "role_map": role_map,
        "default_role": get_setting(db, "sso_default_role", _env("SSO_DEFAULT_ROLE", "Member")),
    }


# ---------------------------------------------------------------------------
# OIDC flow
# ---------------------------------------------------------------------------
def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    return verifier, challenge


def random_token() -> str:
    return secrets.token_hex(32)


def authorization_url(cfg: dict, state: str, nonce: str, challenge: str) -> str:
    params = {
        "response_type": "code",
        "client_id": cfg["client_id"],
        "redirect_uri": cfg["redirect_uri"],
        "scope": "openid profile email",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{cfg['issuer_url']}/login/oauth/authorize?" + urllib.parse.urlencode(params)


def _post_form(url: str, fields: dict) -> dict:
    data = urllib.parse.urlencode(fields).encode()
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/x-www-form-urlencoded"}
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode())


def _get_json(url: str, bearer: str) -> dict:
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {bearer}"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode())


def exchange_code(cfg: dict, code: str, verifier: str) -> dict:
    """Exchange the code and return the userinfo claims. LAN endpoints only."""
    token = _post_form(
        f"{cfg['issuer_url']}/api/login/oauth/access_token",
        {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "redirect_uri": cfg["redirect_uri"],
            "code_verifier": verifier,
        },
    )
    access_token = token.get("access_token")
    if not access_token:
        raise ValueError("token endpoint returned no access_token")
    return _get_json(f"{cfg['issuer_url']}/api/userinfo", access_token)


# ---------------------------------------------------------------------------
# Claims -> local identity
# ---------------------------------------------------------------------------
def role_from_claims(cfg: dict, claims: dict) -> str:
    claim = claims.get(cfg.get("role_claim") or "tag")
    tags: list[str] = []
    if isinstance(claim, str):
        tags = [tag.strip() for tag in claim.split(",") if tag.strip()]
    elif isinstance(claim, list):
        tags = [str(tag) for tag in claim]
    for tag in tags:
        mapped = cfg.get("role_map", {}).get(tag)
        if mapped:
            return mapped
    return cfg.get("default_role") or "Member"


def department_from_claims(claims: dict) -> str | None:
    department = claims.get("department")
    if isinstance(department, str) and department.strip():
        return department.strip()[:100]
    groups = claims.get("groups")
    if isinstance(groups, list):
        for group in groups:
            if isinstance(group, str) and group.strip():
                return group.strip()[:100]
    return None


def link_or_provision(db: Session, claims: dict) -> User:
    """JIT linking: email -> existing user, else ERP employee, else provision."""
    email = str(claims.get("email") or claims.get("preferred_username") or "").strip().lower()
    if "@" not in email:
        raise ValueError("SSO userinfo has no email")
    login = str(claims.get("preferred_username") or claims.get("login") or email.split("@")[0])
    display_name = str(claims.get("name") or claims.get("displayName") or login)

    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        employee = db.scalar(
            select(Employee).where(
                or_(Employee.email == email, Employee.code == login.upper())
            )
        )
        if employee is None:
            employee = Employee(
                code=login.upper()[:32],
                first_name=display_name[:100],
                last_name="",
                email=email,
            )
            db.add(employee)
            db.flush()
        user = User(
            email=email,
            password_hash=hash_password(secrets.token_hex(24)),
            role="Member",
            employee=employee,
        )
        db.add(user)
        db.flush()
    return user
