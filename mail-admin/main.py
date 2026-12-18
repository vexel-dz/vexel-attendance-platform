"""Mail admin API - manages mailboxes on the local mail server.

The web app calls this service over HTTP with an API key; this service is the
only one with access to the Docker socket, and it only executes commands
inside the mail server container.
"""

import os
import subprocess

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

API_KEY = os.environ.get("MAIL_ADMIN_KEY", "")


def _require_configured_key() -> None:
    if not API_KEY or API_KEY.upper().startswith("CHANGE_ME") or API_KEY == "change-me-mail-admin":
        raise RuntimeError(
            "MAIL_ADMIN_KEY is missing or a placeholder - set a strong value in .env "
            "(run deploy/install.sh to generate one)."
        )


_require_configured_key()

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class MailboxRequest(BaseModel):
    email: str
    password: str
    quota: str = "1G"


class PasswordRequest(BaseModel):
    email: str
    password: str


def _run(args: list[str]) -> dict:
    result = subprocess.run(args, capture_output=True, text=True, timeout=120)
    return {
        "code": result.returncode,
        "out": (result.stdout or "").strip()[-400:],
        "err": (result.stderr or "").strip()[-400:],
    }


def _mail_container() -> str:
    result = subprocess.run(
        ["docker", "ps", "-q", "--filter", "name=mailserver"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    ids = result.stdout.strip().splitlines()
    if not ids:
        raise HTTPException(status_code=503, detail="mailserver container not found")
    return ids[0]


def _require_key(x_api_key: str) -> None:
    if not API_KEY or x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="unauthorized")


@app.get("/health")
def health():
    return {"status": "ok", "service": "mail-admin"}


@app.post("/mailbox")
def create_mailbox(req: MailboxRequest, x_api_key: str = Header("")):
    _require_key(x_api_key)
    container = _mail_container()
    add = _run(["docker", "exec", container, "setup", "email", "add", req.email, req.password])
    quota = _run(["docker", "exec", container, "setup", "quota", "set", req.email, req.quota])
    return {"mailbox": req.email, "add": add, "quota": quota}


@app.post("/mailbox/delete")
def delete_mailbox(req: MailboxRequest, x_api_key: str = Header("")):
    _require_key(x_api_key)
    container = _mail_container()
    removed = _run(["docker", "exec", container, "setup", "email", "del", "-y", req.email])
    return {"mailbox": req.email, "delete": removed}


@app.post("/mailbox/password")
def set_mailbox_password(req: PasswordRequest, x_api_key: str = Header("")):
    _require_key(x_api_key)
    container = _mail_container()
    updated = _run(["docker", "exec", container, "setup", "email", "update", req.email, req.password])
    return {"mailbox": req.email, "update": updated}
