"""Vexel Employee App - light browser app for employees (phone or PC).

Talks to the main portal through its JSON API (/api/v1); holds no database
and syncs every punch with the API. If the API is unreachable, punches are
queued in the browser and flushed automatically when it comes back.
"""

import json
import os
from pathlib import Path

import httpx
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

API_URL = os.environ.get("API_URL", "http://app:8000")
BASE_DIR = Path(__file__).resolve().parent
LANGS = ["fr", "en", "ar"]
RTL = {"ar"}

app = FastAPI(title="Vexel Employee App")
app.add_middleware(
    SessionMiddleware,
    secret_key=os.environ.get("SECRET_KEY", "change-me"),
    same_site="lax",
    max_age=60 * 60 * 24 * 30,
)
app.mount("/static", StaticFiles(directory="/static"), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

_translations: dict[str, dict] = {}


def translator(lang: str):
    lang = lang if lang in LANGS else "fr"
    if lang not in _translations:
        path = Path(os.environ.get("TRANSLATIONS_DIR", "/translations")) / f"{lang}.json"
        _translations[lang] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    table = _translations[lang]
    fallback = _translations.get("en", {})
    return lambda key: table.get(key) or fallback.get(key) or key


def render(request: Request, name: str, **extra):
    lang = request.session.get("lang") or "fr"
    context = {
        "request": request,
        "t": translator(lang),
        "lang": lang,
        "rtl": lang in RTL,
        "langs": LANGS,
    }
    context.update(extra)
    return templates.TemplateResponse(request, name, context)


def api(method: str, path: str, token: str | None = None, body: dict | None = None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    with httpx.Client(timeout=10) as client:
        return client.request(method, API_URL + path, headers=headers, json=body)


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "employee-app"}


@app.get("/lang/{code}")
def set_lang(code: str, request: Request):
    if code in LANGS:
        request.session["lang"] = code
    return RedirectResponse(request.headers.get("referer", "/"), status_code=303)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    if request.session.get("token"):
        return RedirectResponse("/", status_code=303)
    return render(request, "login.html", error=None)


@app.post("/login")
def login_submit(request: Request, email: str = Form(...), password: str = Form(...)):
    try:
        r = api("POST", "/api/v1/login", body={"email": email, "password": password})
    except httpx.HTTPError:
        return render(request, "login.html", error="api_down")
    if r.status_code != 200:
        return render(request, "login.html", error="invalid_credentials")
    data = r.json()
    role = (data.get("user") or {}).get("role", "")
    if role not in ("postmaster", "manager"):
        return render(request, "login.html", error="access_denied")
    request.session["token"] = data["token"]
    request.session["email"] = email
    return RedirectResponse("/", status_code=303)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/", response_class=HTMLResponse)
def home(request: Request, dfrom: str | None = None, dto: str | None = None):
    token = request.session.get("token")
    if not token:
        return RedirectResponse("/login", status_code=303)
    try:
        me = api("GET", "/api/v1/me", token)
        if me.status_code == 401:
            request.session.clear()
            return RedirectResponse("/login", status_code=303)
        query = f"?dfrom={dfrom}&dto={dto}" if dfrom and dto else ""
        hist = api("GET", f"/api/v1/attendance/me{query}", token)
        return render(
            request,
            "home.html",
            offline=False,
            me=me.json(),
            hist=hist.json() if hist.status_code == 200 else None,
            dfrom=dfrom,
            dto=dto,
        )
    except httpx.HTTPError:
        return render(request, "home.html", offline=True, me=None, hist=None, dfrom=dfrom, dto=dto)


@app.post("/punch/{direction}")
def punch(direction: str, request: Request):
    token = request.session.get("token")
    if not token:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    if direction not in ("in", "out"):
        return JSONResponse({"error": "bad direction"}, status_code=422)
    endpoint = "checkin" if direction == "in" else "checkout"
    try:
        r = api("POST", f"/api/v1/attendance/{endpoint}", token)
    except httpx.HTTPError:
        return JSONResponse({"error": "api_down", "queued": True}, status_code=502)
    return JSONResponse(r.json(), status_code=r.status_code)


@app.get("/face", response_class=HTMLResponse)
def face_page(request: Request):
    if not request.session.get("token"):
        return RedirectResponse("/login", status_code=303)
    return render(request, "face.html")


@app.post("/face/punch")
async def face_punch(request: Request):
    token = request.session.get("token")
    if not token:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    payload = await request.json()
    try:
        r = api("POST", "/api/v1/attendance/face", token, body={"images": payload.get("images", [])})
    except httpx.HTTPError:
        return JSONResponse({"error": "api_down"}, status_code=502)
    return JSONResponse(r.json(), status_code=r.status_code)


@app.get("/scan", response_class=HTMLResponse)
def scan_page(request: Request):
    if not request.session.get("token"):
        return RedirectResponse("/login", status_code=303)
    return render(request, "scan.html")


@app.post("/scan/punch")
async def scan_punch(request: Request):
    token = request.session.get("token")
    if not token:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    payload = await request.json()
    try:
        r = api(
            "POST",
            "/api/v1/attendance/scan",
            token,
            body={
                "code": payload.get("code", ""),
                "pin": payload.get("pin", ""),
                "mode": payload.get("mode", "auto"),
            },
        )
    except httpx.HTTPError:
        return JSONResponse({"error": "api_down"}, status_code=502)
    return JSONResponse(r.json(), status_code=r.status_code)


@app.post("/pin/punch")
async def pin_punch(request: Request):
    token = request.session.get("token")
    if not token:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    payload = await request.json()
    try:
        r = api("POST", "/api/v1/attendance/pin", token, body=payload)
    except httpx.HTTPError:
        return JSONResponse({"error": "api_down"}, status_code=502)
    return JSONResponse(r.json(), status_code=r.status_code)


@app.get("/fingerprint", response_class=HTMLResponse)
def fingerprint_page(request: Request):
    if not request.session.get("token"):
        return RedirectResponse("/login", status_code=303)
    return render(request, "fingerprint.html")


@app.post("/webauthn/login/options")
def webauthn_login_options(request: Request):
    token = request.session.get("token")
    if not token:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    try:
        r = api("POST", "/api/v1/webauthn/login/options", token)
    except httpx.HTTPError:
        return JSONResponse({"error": "api_down"}, status_code=502)
    return JSONResponse(r.json(), status_code=r.status_code)


@app.post("/webauthn/login/verify")
async def webauthn_login_verify(request: Request):
    token = request.session.get("token")
    if not token:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    payload = await request.json()
    try:
        r = api("POST", "/api/v1/webauthn/login/verify", token, body=payload)
    except httpx.HTTPError:
        return JSONResponse({"error": "api_down"}, status_code=502)
    return JSONResponse(r.json(), status_code=r.status_code)
