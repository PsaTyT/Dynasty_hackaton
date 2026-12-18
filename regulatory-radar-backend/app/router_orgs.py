# router_orgs.py — organizacii, uchastniki, roli i prava
from fastapi import APIRouter, Depends, HTTPException, Query

from . import db, security
from .deps import check_perm, current_user, membership_or_403
from .schemas import AuditOut, MemberIn, MemberOut, OrgIn, OrgOut, OrgUpdate, RoleIn
from .security import ROLES

router = APIRouter(prefix="/api/orgs", tags=["orgs"])


def _org_out(org: dict, role: str | None = None) -> OrgOut:
    return OrgOut(
        id=org["id"],
        name=org["name"],
        inn=org.get("inn"),
        country=org.get("country"),
        industry=org.get("industry"),
        site=org.get("site"),
        contact_email=org.get("contact_email"),
        created_at=org["created_at"],
        role=role,
    )


@router.post("", response_model=OrgOut, status_code=201)
def sozdat_organizaciyu(body: OrgIn, user: dict = Depends(current_user)):
    imya = (body.name or "").strip()
    if len(imya) < 2:
        raise HTTPException(status_code=422, detail="Nazvanie organizacii slishkom korotkoe")

    org = {
        "id": security.novyj_id(),
        "name": imya,
        "inn": (body.inn or "").strip() or None,
        "country": (body.country or "").strip() or None,
        "industry": (body.industry or "").strip() or None,
        "site": (body.site or "").strip() or None,
        "contact_email": (body.contact_email or "").strip() or None,
        "created_by": user["id"],
        "created_at": db.sejchas_utc(),
    }
    db.create_org(org)
    # sozdatel srazu stanovitsya OWNER organizacii
    db.add_membership(user["id"], org["id"], "OWNER")
    db.add_audit(org["id"], user["id"], "org.create", "organization", org["id"], {"name": org["name"]})
    return _org_out(org, role="OWNER")


@router.get("", response_model=list[OrgOut])
def moi_organizacii(user: dict = Depends(current_user)):
    return [OrgOut(**o) for o in db.list_user_orgs(user["id"])]


@router.get("/{org_id}", response_model=OrgOut)
def poluchit_organizaciyu(org_id: str, user: dict = Depends(current_user)):
    org = db.get_org(org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organizaciya ne najdena")
    m = membership_or_403(org_id, user)
    return _org_out(org, role=m["role"])


@router.patch("/{org_id}", response_model=OrgOut)
def obnovit_organizaciyu(org_id: str, body: OrgUpdate, user: dict = Depends(current_user)):
    check_perm(user, org_id, "org.manage")
    org = db.get_org(org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organizaciya ne najdena")

    fields = body.model_dump(exclude_unset=True)
    if "name" in fields:
        nm = (fields["name"] or "").strip()
        if len(nm) < 2:
            raise HTTPException(status_code=422, detail="Nazvanie organizacii slishkom korotkoe")
        fields["name"] = nm
    if fields:
        db.update_org(org_id, fields)
        db.add_audit(org_id, user["id"], "org.update", "organization", org_id, {"fields": sorted(fields)})

    m = membership_or_403(org_id, user)
    return _org_out(db.get_org(org_id), role=m["role"])


@router.get("/{org_id}/audit", response_model=list[AuditOut])
def zhurnal_dejstvij(
    org_id: str,
    action: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: dict = Depends(current_user),
):
    check_perm(user, org_id, "audit.read")
    return [AuditOut(**a) for a in db.list_audit(org_id, action=action, limit=limit, offset=offset)]


@router.get("/{org_id}/members", response_model=list[MemberOut])
def uchastniki(org_id: str, user: dict = Depends(current_user)):
    if not db.get_org(org_id):
        raise HTTPException(status_code=404, detail="Organizaciya ne najdena")
    check_perm(user, org_id, "member.view")
    return [MemberOut(**r) for r in db.list_members(org_id)]


@router.post("/{org_id}/members", response_model=MemberOut, status_code=201)
def dobavit_uchastnika(org_id: str, body: MemberIn, user: dict = Depends(current_user)):
    m = check_perm(user, org_id, "member.manage")
    if body.role not in ROLES:
        raise HTTPException(
            status_code=422, detail=f"Neizvestnaya rol: {body.role}. Dostupno: {', '.join(ROLES)}"
        )
    if m["role"] != "OWNER" and body.role in ("OWNER", "ORG_ADMIN"):
        raise HTTPException(
            status_code=403, detail="Naznachat OWNER ili ORG_ADMIN mozhet tolko vladelec"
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
    org = db.get_org(org_id)
    db.add_notification(
        drug["id"],
        org_id,
        "Вы добавлены в организацию",
        f"{org['name'] if org else org_id}: роль {body.role}",
        "member_added",
    )
    db.add_audit(
        org_id,
        user["id"],
        "member.add",
        "user",
        drug["id"],
        {"email": drug["email"], "role": body.role},
    )
    return MemberOut(
        user_id=drug["id"],
        email=drug["email"],
        display_name=drug.get("display_name"),
        position=drug.get("position"),
        role=body.role,
    )


@router.patch("/{org_id}/members/{user_id}", response_model=MemberOut)
def smenit_rol(org_id: str, user_id: str, body: RoleIn, user: dict = Depends(current_user)):
    m = check_perm(user, org_id, "member.manage")
    if body.role not in ROLES:
        raise HTTPException(
            status_code=422, detail=f"Neizvestnaya rol: {body.role}. Dostupno: {', '.join(ROLES)}"
        )

    target = db.get_membership(user_id, org_id)
    if not target:
        raise HTTPException(status_code=404, detail="Uchastnik ne najden")

    # ORG_ADMIN upravlyaet tolko obychnymi sotrudnikami: ne trogaet OWNER/ORG_ADMIN
    if m["role"] != "OWNER" and (
        target["role"] in ("OWNER", "ORG_ADMIN") or body.role in ("OWNER", "ORG_ADMIN")
    ):
        raise HTTPException(
            status_code=403, detail="ORG_ADMIN ne mozhet menyat OWNER i ORG_ADMIN"
        )

    # ne ostavim organizaciyu bez edinstvennogo OWNER
    if target["role"] == "OWNER" and body.role != "OWNER" and db.count_owners(org_id) <= 1:
        raise HTTPException(status_code=409, detail="Nelzya ubrat poslednego OWNER")

    drug = db.get_user(user_id)
    db.update_member_role(user_id, org_id, body.role)
    db.add_notification(user_id, org_id, "Изменена роль", f"Новая роль: {body.role}", "member_role")
    db.add_audit(
        org_id,
        user["id"],
        "member.role",
        "user",
        user_id,
        {"email": drug.get("email") if drug else None, "old": target["role"], "new": body.role},
    )
    return MemberOut(
        user_id=user_id,
        email=drug["email"],
        display_name=drug.get("display_name"),
        position=drug.get("position"),
        role=body.role,
    )


@router.delete("/{org_id}/members/{user_id}")
def udalit_uchastnika(org_id: str, user_id: str, user: dict = Depends(current_user)):
    m = check_perm(user, org_id, "member.manage")
    target = db.get_membership(user_id, org_id)
    if not target:
        raise HTTPException(status_code=404, detail="Uchastnik ne najden")
    if m["role"] != "OWNER" and target["role"] in ("OWNER", "ORG_ADMIN"):
        raise HTTPException(status_code=403, detail="ORG_ADMIN ne mozhet udalyat OWNER i ORG_ADMIN")
    if target["role"] == "OWNER" and db.count_owners(org_id) <= 1:
        raise HTTPException(status_code=409, detail="Nelzya udalit poslednego OWNER")

    db.remove_member(user_id, org_id)
    db.add_notification(
        user_id,
        org_id,
        "Доступ к организации прекращён",
        "Вы удалены из организации",
        "member_removed",
    )
    db.add_audit(org_id, user["id"], "member.remove", "user", user_id, {"role": target["role"]})
    return {"ok": True, "removed": user_id}
