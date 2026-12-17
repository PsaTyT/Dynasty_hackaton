# router_notifications.py — uvedomleniya polzovatelya
from fastapi import APIRouter, Depends, HTTPException, Query

from . import db
from .deps import current_user
from .schemas import NotificationOut

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("", response_model=list[NotificationOut])
def moi_uvedomleniya(
    unread_only: bool = Query(False),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: dict = Depends(current_user),
):
    return [
        NotificationOut(**n)
        for n in db.list_notifications(user["id"], unread_only=unread_only, limit=limit, offset=offset)
    ]


@router.post("/read-all")
def prochitat_vse(user: dict = Depends(current_user)):
    db.mark_all_notifications_read(user["id"])
    return {"ok": True}


@router.patch("/{notif_id}/read")
def prochitano(notif_id: str, user: dict = Depends(current_user)):
    notif = db.get_notification(notif_id)
    if not notif:
        raise HTTPException(status_code=404, detail="Uvedomlenie ne najdeno")
    if notif["user_id"] != user["id"]:
        raise HTTPException(status_code=403, detail="Chuzhoe uvedomlenie")
    db.mark_notification_read(notif_id)
    return {"ok": True}
