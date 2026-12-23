from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database.connection import get_db
from app.models.user import User
from app.services import notification_service as svc

router = APIRouter(prefix="/notifications", tags=["Notifications"])


class PreferenceRequest(BaseModel):
    event_type: str
    in_app: bool
    email: bool


@router.get("")
def list_notifications(
    unread_only: bool = False,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    return svc.list_notifications(db, user, unread_only, limit, offset)


@router.get("/unread-count")
def unread_count(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"unread": svc.unread_count(db, user)}


@router.post("/mark-all-read")
def mark_all_read(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"updated": svc.mark_all_read(db, user)}


@router.get("/preferences")
def get_preferences(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return svc.get_preferences(db, user)


@router.put("/preferences")
def set_preference(body: PreferenceRequest, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return svc.set_preference(db, user, body.event_type, body.in_app, body.email)


@router.post("/{notification_id}/read")
def mark_read(notification_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return svc.mark_read(db, user, notification_id)
