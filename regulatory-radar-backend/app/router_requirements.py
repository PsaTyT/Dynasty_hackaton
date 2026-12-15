# router_requirements.py — normativnye trebovaniya (monitoring)
from fastapi import APIRouter, Depends, HTTPException, Query

from . import db, security
from .deps import current_user, user_has_perm_anywhere
from .schemas import RequirementIn, RequirementOut, RequirementUpdate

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
