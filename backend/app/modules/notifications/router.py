"""In-app notification and email-delivery-status endpoints for org users.

GET  /notifications                     — the caller's bell notifications
GET  /notifications/unread-count        — badge count (polled by the top bar)
POST /notifications/{id}/read           — mark one read
POST /notifications/read-all            — mark all read
GET  /notifications/email-delivery-status — SMTP configured? last send result
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database import get_db
from app.modules.notifications import in_app

router = APIRouter(prefix="/notifications", tags=["Notifications"])


def _org_user(current_user=Depends(get_current_user)):
    if not getattr(current_user, "organization_id", None):
        raise HTTPException(status_code=403, detail="Notifications are available to organization users only.")
    return current_user


@router.get("")
def list_notifications(
    unread_only: bool = Query(False),
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    user=Depends(_org_user),
):
    return in_app.list_for_user(db, user, unread_only=unread_only, limit=limit)


@router.get("/unread-count")
def get_unread_count(db: Session = Depends(get_db), user=Depends(_org_user)):
    return {"unread_count": in_app.unread_count(db, user)}


@router.post("/read-all")
def mark_all_read(db: Session = Depends(get_db), user=Depends(_org_user)):
    return {"updated": in_app.mark_read(db, user)}


@router.post("/{notification_id}/read")
def mark_one_read(notification_id: int, db: Session = Depends(get_db), user=Depends(_org_user)):
    return {"updated": in_app.mark_read(db, user, notification_id)}


@router.get("/email-delivery-status")
def get_email_delivery_status(db: Session = Depends(get_db), user=Depends(_org_user)):
    return in_app.email_delivery_status(db, user.organization_id)
