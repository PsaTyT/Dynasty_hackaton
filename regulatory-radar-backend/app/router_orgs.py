# router_orgs.py — organizacii, uchastniki, roli i prava
from fastapi import APIRouter, Depends, HTTPException

from . import db, security
from .deps import check_perm, current_user, membership_or_403
from .schemas import MemberIn, MemberOut, OrgIn, OrgOut, RoleIn
from .security import ROLES

router = APIRouter(prefix="/api/orgs", tags=["orgs"])


@router.post("", response_model=OrgOut, status_code=201)
def sozdat_organizaciyu(body: OrgIn, user: dict = Depends(current_user)):
    imya = (body.name or "").strip()
    if len(imya) < 2:
        raise HTTPException(status_code=422, detail="Nazvanie organizacii slishkom korotkoe")

    org = {
        "id": security.novyj_id(),
        "name": imya,
        "inn": (body.inn or "").strip() or None,
        "created_by": user["id"],
        "created_at": db.sejchas_utc(),
    }
    db.create_org(org)
    # sozdatel srazu stanovitsya adminom organizacii
    db.add_membership(user["id"], org["id"], "admin")
    return OrgOut(**org, role="admin")


@router.get("", response_model=list[OrgOut])
def moi_organizacii(user: dict = Depends(current_user)):
    return [OrgOut(**o) for o in db.list_user_orgs(user["id"])]


@router.get("/{org_id}", response_model=OrgOut)
def poluchit_organizaciyu(org_id: str, user: dict = Depends(current_user)):
    org = db.get_org(org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organizaciya ne najdena")
    m = membership_or_403(org_id, user)
    return OrgOut(**org, role=m["role"])


@router.get("/{org_id}/members", response_model=list[MemberOut])
def uchastniki(org_id: str, user: dict = Depends(current_user)):
    if not db.get_org(org_id):
        raise HTTPException(status_code=404, detail="Organizaciya ne najdena")
    membership_or_403(org_id, user)
    return [MemberOut(**r) for r in db.list_members(org_id)]


@router.post("/{org_id}/members", response_model=MemberOut, status_code=201)
def dobavit_uchastnika(org_id: str, body: MemberIn, user: dict = Depends(current_user)):
    check_perm(user, org_id, "member.manage")
    if body.role not in ROLES:
        raise HTTPException(
            status_code=422, detail=f"Neizvestnaya rol: {body.role}. Dostupno: {', '.join(ROLES)}"
        )

    pochta = (body.email or "").strip().lower()
    drug = db.get_user_by_email(pochta)
    if not drug:
        raise HTTPException(
            status_code=404,
            detail="Polzovatel s takim email ne zaregistrirovan — snachala pust ego v sistemu",
        )
    if db.get_membership(drug["id"], org_id):
        raise HTTPException(status_code=409, detail="Polzovatel uzhe uchastnik organizacii")

    db.add_membership(drug["id"], org_id, body.role)
    return MemberOut(
        user_id=drug["id"],
        email=drug["email"],
        display_name=drug.get("display_name"),
        role=body.role,
    )


@router.patch("/{org_id}/members/{user_id}", response_model=MemberOut)
def smenit_rol(org_id: str, user_id: str, body: RoleIn, user: dict = Depends(current_user)):
    check_perm(user, org_id, "member.manage")
    if body.role not in ROLES:
        raise HTTPException(
            status_code=422, detail=f"Neizvestnaya rol: {body.role}. Dostupno: {', '.join(ROLES)}"
        )

    target = db.get_membership(user_id, org_id)
    if not target:
        raise HTTPException(status_code=404, detail="Uchastnik ne najden")

    # ne ostavim organizaciyu bez edinstvennogo admina
    if target["role"] == "admin" and body.role != "admin" and db.count_admins(org_id) <= 1:
        raise HTTPException(status_code=409, detail="Nelzya ubrat poslednego admina")

    db.update_member_role(user_id, org_id, body.role)
    drug = db.get_user(user_id)
    return MemberOut(
        user_id=user_id,
        email=drug["email"],
        display_name=drug.get("display_name"),
        role=body.role,
    )


@router.delete("/{org_id}/members/{user_id}")
def udalit_uchastnika(org_id: str, user_id: str, user: dict = Depends(current_user)):
    check_perm(user, org_id, "member.manage")
    target = db.get_membership(user_id, org_id)
    if not target:
        raise HTTPException(status_code=404, detail="Uchastnik ne najden")
    if target["role"] == "admin" and db.count_admins(org_id) <= 1:
        raise HTTPException(status_code=409, detail="Nelzya udalit poslednego admina")

    db.remove_member(user_id, org_id)
    return {"ok": True, "removed": user_id}
