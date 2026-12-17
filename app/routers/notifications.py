from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import get_db
from main import current_user, redirect_login, render
from models import Notification

router = APIRouter()


@router.get("/notifications", response_class=HTMLResponse)
def notifications_page(request: Request, db: Session = Depends(get_db)):
    user = current_user(request, db)
    if not user:
        return redirect_login()
    rows = (
        db.execute(
            select(Notification)
            .where(Notification.user_id == user.id)
            .order_by(Notification.at.desc())
            .limit(200)
        )
        .scalars()
        .all()
    )
    for row in rows:
        if row.read_at is None:
            row.read_at = datetime.now()
    db.commit()
    return render(request, db, "notifications.html", rows=rows)
