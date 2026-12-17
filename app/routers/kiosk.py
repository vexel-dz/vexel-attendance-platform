import json
from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from auth import verify_password
from database import get_db
from face import best_match, face_histogram, threshold as face_threshold
from main import redirect_login, render, require_postmaster
from models import Attendance, Employee, FaceSample
from services.punch import apply_punch

router = APIRouter()

# Admin: kiosk terminal (badge / PIN / camera)
# --------------------------------------------------------------------------
@router.get("/kiosk", response_class=HTMLResponse)
def kiosk_page(request: Request, ok: str | None = None, err: str | None = None, db: Session = Depends(get_db)):
    if not require_postmaster(request, db):
        return redirect_login()
    if request.session.get("kiosk_locked"):
        return render(request, db, "kiosk_lock.html")
    last = (
        db.execute(select(Attendance).order_by(Attendance.work_date.desc()).limit(8))
        .scalars()
        .all()
    )
    return render(request, db, "kiosk.html", ok=ok, err=err, last=last)


@router.post("/kiosk/punch")
def kiosk_punch(
    request: Request,
    employee_code: str = Form(...),
    direction: str = Form(""),
    db: Session = Depends(get_db),
):
    if not require_postmaster(request, db):
        return redirect_login()
    scanned = employee_code.strip().upper()
    employee = db.scalar(
        select(Employee).where((Employee.code == scanned) | (Employee.device_pin == scanned))
    )
    if not employee:
        return RedirectResponse("/kiosk?err=unknown_code", status_code=303)

    now = datetime.now()
    stamp = now.time().replace(second=0, microsecond=0)
    open_session = db.scalar(
        select(Attendance).where(
            Attendance.employee_id == employee.id,
            Attendance.work_date == now.date(),
            Attendance.check_in.is_not(None),
            Attendance.check_out.is_(None),
        )
    )
    if direction == "in":
        if open_session is None:
            db.add(Attendance(employee_id=employee.id, work_date=now.date(), check_in=stamp, source="kiosk"))
        result = "in"
    elif direction == "out":
        if open_session:
            open_session.check_out = stamp
        result = "out"
    elif open_session:
        open_session.check_out = stamp
        result = "out"
    else:
        db.add(Attendance(employee_id=employee.id, work_date=now.date(), check_in=stamp, source="kiosk"))
        result = "in"
    db.commit()
    return RedirectResponse(f"/kiosk?ok={employee.code}&dir={result}", status_code=303)


@router.post("/kiosk/lock")
def kiosk_lock(request: Request):
    request.session["kiosk_locked"] = True
    return RedirectResponse("/kiosk", status_code=303)


@router.post("/kiosk/unlock")
def kiosk_unlock(request: Request, password: str = Form(...), db: Session = Depends(get_db)):
    user = require_postmaster(request, db)
    if not user:
        return redirect_login()
    if verify_password(password, user.password_hash):
        request.session.pop("kiosk_locked", None)
    return RedirectResponse("/kiosk", status_code=303)


@router.post("/kiosk/face")
def kiosk_face(
    request: Request,
    image: str = Form(...),
    direction: str = Form(""),
    db: Session = Depends(get_db),
):
    """Identify an employee from a camera frame and punch in/out (postmaster terminal)."""
    if not require_postmaster(request, db):
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    histogram, err = face_histogram(image)
    if err:
        return JSONResponse({"error": err}, status_code=422)
    samples = [
        (s.employee_id, json.loads(s.vector))
        for s in db.execute(select(FaceSample)).scalars().all()
    ]
    if not samples:
        return JSONResponse({"error": "no_samples"}, status_code=404)
    employee_id, distance = best_match(histogram, samples, face_threshold())
    if not employee_id:
        return JSONResponse({"error": "no_match", "distance": round(distance, 1)}, status_code=404)

    employee = db.get(Employee, employee_id)
    now = datetime.now()
    stamp = now.time().replace(second=0, microsecond=0)
    open_session = db.scalar(
        select(Attendance).where(
            Attendance.employee_id == employee_id,
            Attendance.work_date == now.date(),
            Attendance.check_in.is_not(None),
            Attendance.check_out.is_(None),
        )
    )
    if direction == "in":
        if open_session is None:
            db.add(Attendance(employee_id=employee_id, work_date=now.date(), check_in=stamp, source="kiosk"))
        result = "in"
    elif direction == "out":
        if open_session:
            open_session.check_out = stamp
        result = "out"
    elif open_session:
        open_session.check_out = stamp
        result = "out"
    else:
        db.add(Attendance(employee_id=employee_id, work_date=now.date(), check_in=stamp, source="kiosk"))
        result = "in"
    db.commit()
    return {
        "ok": True,
        "employee": employee.code,
        "direction": result,
        "time": stamp.isoformat(),
        "distance": round(distance, 1),
    }


# --------------------------------------------------------------------------
