# router_requirements.py — normativnye trebovaniya (monitoring)
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query

from . import db, monitoring, security
from .deps import check_perm, current_user, user_has_perm_anywhere
from .publication_impact import publication_impact
from .schemas import PublicationImpact, RequirementIn, RequirementOut, RequirementUpdate

router = APIRouter(prefix="/api/requirements", tags=["requirements"])


def _nuzhno_pravo(user: dict):
    if not user_has_perm_anywhere(user, "requirement.manage"):
        raise HTTPException(status_code=403, detail="Nedostatochno prav: requirement.manage")


@router.post("", response_model=RequirementOut, status_code=201)
def sozdat_trebovanie(body: RequirementIn, user: dict = Depends(current_user)):
    _nuzhno_pravo(user)
    titul = (body.title or "").strip()
    if len(titul) < 2:
        raise HTTPException(status_code=422, detail="Nazvanie trebovaniya slishkom korotkoe")

    req = {
        "id": security.novyj_id(),
        "title": titul,
        "text": body.text,
        "source_name": body.source_name,
        "source_url": body.source_url,
        "category": body.category,
        "applicability": body.applicability,
        "published_at": body.published_at,
        "effective_at": body.effective_at,
        "status": body.status,
        "created_by": user["id"],
        "created_at": db.sejchas_utc(),
        "updated_at": None,
    }
    db.create_requirement(req)
    db.add_audit(None, user["id"], "requirement.create", "requirement", req["id"], {"title": req["title"]})
    return RequirementOut(**req)


@router.get("", response_model=list[RequirementOut])
def spisok_trebovanij(
    status: str | None = Query(None),
    category: str | None = Query(None),
    q: str | None = Query(None, description="Поиск по названию/тексту"),
    applicability: str | None = Query(None),
    published_from: str | None = Query(None),
    published_to: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: dict = Depends(current_user),
):
    return [
        RequirementOut(**r)
        for r in db.list_requirements(
            status=status,
            category=category,
            q=q,
            applicability=applicability,
            published_from=published_from,
            published_to=published_to,
            limit=limit,
            offset=offset,
        )
    ]


@router.get("/official")
def list_official_publications(
    status: str | None = Query(None),
    q: str | None = Query(None, max_length=200),
    source: str | None = Query(None),
    published_from: date | None = Query(None),
    published_to: date | None = Query(None),
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user: dict = Depends(current_user),
):
    sources = monitoring.OFFICIAL_SOURCES
    if source and source not in sources:
        raise HTTPException(status_code=422, detail="Неизвестный официальный источник.")
    if published_from and published_to and published_from > published_to:
        raise HTTPException(status_code=422, detail="Начальная дата позже конечной.")
    rows = db.list_requirements(
        source_ids=(source,) if source else tuple(sources),
        status=status, q=q,
        published_from=published_from.isoformat() if published_from else None,
        published_to=published_to.isoformat() if published_to else None,
        limit=limit + 1, offset=offset,
    )
    return {
        "items": [RequirementOut(**row) for row in rows[:limit]],
        "has_more": len(rows) > limit,
        "sources": [
            {
                "id": source_id,
                "name": name,
                "last_status": state.get("last_status"),
                "last_checked_at": state.get("last_checked_at"),
            }
            for source_id, (name, _) in sources.items()
            for state in [db.get_source(source_id) or {}]
        ],
    }


@router.get("/official/{req_id}/impact", response_model=PublicationImpact)
def get_publication_impact(
    req_id: str,
    org_id: str = Query(...),
    limit: int = Query(10, ge=1, le=25),
    offset: int = Query(0, ge=0),
    user: dict = Depends(current_user),
):
    check_perm(user, org_id, "document.read")
    publication = db.get_requirement(req_id)
    if not publication or publication["source_id"] not in monitoring.OFFICIAL_SOURCES:
        raise HTTPException(status_code=404, detail="Официальная публикация не найдена.")
    if not publication["published_at"]:
        return PublicationImpact(state="text_unavailable")
    return publication_impact(req_id, org_id, limit, offset)


@router.get("/{req_id}", response_model=RequirementOut)
def poluchit_trebovanie(req_id: str, user: dict = Depends(current_user)):
    req = db.get_requirement(req_id)
    if not req:
        raise HTTPException(status_code=404, detail="Trebovanie ne najdeno")
    return RequirementOut(**req)


@router.patch("/{req_id}", response_model=RequirementOut)
def obnovit_trebovanie(req_id: str, body: RequirementUpdate, user: dict = Depends(current_user)):
    _nuzhno_pravo(user)
    req = db.get_requirement(req_id)
    if not req:
        raise HTTPException(status_code=404, detail="Trebovanie ne najdeno")

    fields = body.model_dump(exclude_unset=True)
    if "title" in fields:
        titul = (fields["title"] or "").strip()
        if len(titul) < 2:
            raise HTTPException(status_code=422, detail="Nazvanie trebovaniya slishkom korotkoe")
        fields["title"] = titul
    if not fields:
        return RequirementOut(**req)

    fields["updated_at"] = db.sejchas_utc()
    db.update_requirement(req_id, fields)
    db.add_audit(None, user["id"], "requirement.update", "requirement", req_id, {"fields": sorted(fields)})
    return RequirementOut(**db.get_requirement(req_id))


@router.delete("/{req_id}")
def udalit_trebovanie(req_id: str, user: dict = Depends(current_user)):
    _nuzhno_pravo(user)
    req = db.get_requirement(req_id)
    if not req:
        raise HTTPException(status_code=404, detail="Trebovanie ne najdeno")
    db.delete_requirement(req_id)
    db.add_audit(None, user["id"], "requirement.delete", "requirement", req_id, {"title": req["title"]})
    return {"ok": True, "deleted": req_id}
