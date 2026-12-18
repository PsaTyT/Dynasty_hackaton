# router_sources.py — istochniki monitoringa (RSS/Atom/JSON)
from fastapi import APIRouter, Depends, HTTPException, Query

from . import db, monitoring, security
from .deps import check_perm, current_user
from .schemas import SourceCheckResult, SourceIn, SourceOut, SourceUpdate

router = APIRouter(prefix="/api/sources", tags=["sources"])


def _source_out(s: dict) -> SourceOut:
    return SourceOut(
        id=s["id"],
        org_id=s["org_id"],
        name=s["name"],
        url=s["url"],
        category=s.get("category"),
        applicability=s.get("applicability"),
        interval_hours=s.get("interval_hours") or 24,
        is_active=bool(s.get("is_active")),
        last_checked_at=s.get("last_checked_at"),
        last_status=s.get("last_status"),
        last_error=s.get("last_error"),
        fail_count=int(s.get("fail_count") or 0),
        created_by=s.get("created_by"),
        created_at=s["created_at"],
    )


@router.post("", response_model=SourceOut, status_code=201)
def sozdat_istochnik(body: SourceIn, org_id: str = Query(...), user: dict = Depends(current_user)):
    check_perm(user, org_id, "source.manage")
    name = (body.name or "").strip()
    url = (body.url or "").strip()
    if len(name) < 2:
        raise HTTPException(status_code=422, detail="Nazvanie istochnika slishkom korotkoe")
    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=422, detail="URL dolzhen nachinatsya s http:// ili https://")
    if (body.interval_hours or 0) < 1:
        raise HTTPException(status_code=422, detail="interval_hours dolzhen byt >= 1")

    src = {
        "id": security.novyj_id(),
        "org_id": org_id,
        "name": name,
        "url": url,
        "category": body.category,
        "applicability": body.applicability,
        "interval_hours": body.interval_hours,
        "is_active": 1 if body.is_active else 0,
        "created_by": user["id"],
        "created_at": db.sejchas_utc(),
    }
    db.create_source(src)
    db.add_audit(org_id, user["id"], "source.create", "source", src["id"], {"name": name, "url": url})
    return _source_out(db.get_source(src["id"]))


@router.get("", response_model=list[SourceOut])
def spisok_istochnikov(org_id: str = Query(...), user: dict = Depends(current_user)):
    check_perm(user, org_id, "source.read")
    return [_source_out(s) for s in db.list_sources(org_id)]


@router.get("/{source_id}", response_model=SourceOut)
def poluchit_istochnik(source_id: str, user: dict = Depends(current_user)):
    src = db.get_source(source_id)
    if not src:
        raise HTTPException(status_code=404, detail="Istochnik ne najden")
    check_perm(user, src["org_id"], "source.read")
    return _source_out(src)


@router.patch("/{source_id}", response_model=SourceOut)
def obnovit_istochnik(source_id: str, body: SourceUpdate, user: dict = Depends(current_user)):
    src = db.get_source(source_id)
    if not src:
        raise HTTPException(status_code=404, detail="Istochnik ne najden")
    check_perm(user, src["org_id"], "source.manage")
    fields = body.model_dump(exclude_unset=True)

    if "name" in fields:
        nm = (fields["name"] or "").strip()
        if len(nm) < 2:
            raise HTTPException(status_code=422, detail="Nazvanie istochnika slishkom korotkoe")
        fields["name"] = nm
    if "url" in fields:
        u = (fields["url"] or "").strip()
        if not (u.startswith("http://") or u.startswith("https://")):
            raise HTTPException(status_code=422, detail="URL dolzhen nachinatsya s http:// ili https://")
        fields["url"] = u
    if "interval_hours" in fields and (fields["interval_hours"] or 0) < 1:
        raise HTTPException(status_code=422, detail="interval_hours dolzhen byt >= 1")
    if "is_active" in fields:
        fields["is_active"] = 1 if fields["is_active"] else 0

    if fields:
        db.update_source(source_id, fields)
        db.add_audit(
            src["org_id"], user["id"], "source.update", "source", source_id, {"fields": sorted(fields)}
        )
    return _source_out(db.get_source(source_id))


@router.delete("/{source_id}")
def udalit_istochnik(source_id: str, user: dict = Depends(current_user)):
    src = db.get_source(source_id)
    if not src:
        raise HTTPException(status_code=404, detail="Istochnik ne najden")
    check_perm(user, src["org_id"], "source.manage")
    db.delete_source(source_id)
    db.add_audit(src["org_id"], user["id"], "source.delete", "source", source_id, {"name": src["name"]})
    return {"ok": True, "deleted": source_id}


@router.post("/{source_id}/check", response_model=SourceCheckResult)
def proverit_istochnik(source_id: str, user: dict = Depends(current_user)):
    src = db.get_source(source_id)
    if not src:
        raise HTTPException(status_code=404, detail="Istochnik ne najden")
    check_perm(user, src["org_id"], "source.manage")
    result = monitoring.check_source(source_id)
    db.add_audit(
        src["org_id"],
        user["id"],
        "source.check",
        "source",
        source_id,
        {"ok": result.get("ok"), "created": result.get("created", 0)},
    )
    return SourceCheckResult(**result)
