# router_invitations.py — priglasheniya v organizaciyu po odnorazovomu tokenu
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException

from . import db, mailer, security
from .config import FRONTEND_URL, INVITATION_TTL_DAYS
from .deps import check_perm, current_user
from .schemas import InvitationAccept, InvitationCreated, InvitationIn, InvitationOut
from .security import ROLES

router = APIRouter(prefix="/api", tags=["invitations"])


@router.post("/orgs/{org_id}/invitations", response_model=InvitationCreated, status_code=201)
def sozdat_priglashenie(org_id: str, body: InvitationIn, user: dict = Depends(current_user)):
    m = check_perm(user, org_id, "invitation.manage")
    org = db.get_org(org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organizaciya ne najdena")
    if body.role not in ROLES:
        raise HTTPException(
            status_code=422, detail=f"Neizvestnaya rol: {body.role}. Dostupno: {', '.join(ROLES)}"
        )
    if m["role"] != "OWNER" and body.role in ("OWNER", "ORG_ADMIN"):
        raise HTTPException(
            status_code=403, detail="Priglashat OWNER ili ORG_ADMIN mozhet tolko vladelec"
        )
    pochta = (body.email or "").strip().lower()
    if not security.email_pohozh_na_pravdu(pochta):
        raise HTTPException(status_code=422, detail="Nekorrektnyj email")

    existing = db.get_user_by_email(pochta)
    if existing and db.get_membership(existing["id"], org_id):
        raise HTTPException(status_code=409, detail="Polzovatel uzhe uchastnik organizacii")

    token = security.novyj_token()
    inv = {
        "id": security.novyj_id(),
        "org_id": org_id,
        "email": pochta,
        "role": body.role,
        "token_hash": security.hesh_token(token),
        "invited_by": user["id"],
        "status": "pending",
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=INVITATION_TTL_DAYS)).isoformat(),
        "created_at": db.sejchas_utc(),
    }
    db.create_invitation(inv)
    db.add_audit(
        org_id,
        user["id"],
        "invitation.create",
        "invitation",
        inv["id"],
        {"email": pochta, "role": body.role},
    )
    mailer.otpravit_pismo(
        pochta,
        "RegRadar — приглашение в организацию",
        f"Вас пригласили в организацию «{org['name']}» с ролью {body.role}.\n"
        f"Принять приглашение: {FRONTEND_URL}/invite?token={token}",
    )
    return InvitationCreated(**inv, token=token)


@router.get("/orgs/{org_id}/invitations", response_model=list[InvitationOut])
def spisok_priglashenij(org_id: str, user: dict = Depends(current_user)):
    check_perm(user, org_id, "invitation.manage")
    return [InvitationOut(**i) for i in db.list_invitations(org_id)]


@router.delete("/orgs/{org_id}/invitations/{invitation_id}")
def otmenit_priglashenie(org_id: str, invitation_id: str, user: dict = Depends(current_user)):
    check_perm(user, org_id, "invitation.manage")
    inv = db.get_invitation(invitation_id)
    if not inv or inv["org_id"] != org_id:
        raise HTTPException(status_code=404, detail="Priglashenie ne najdeno")
    db.delete_invitation(invitation_id)
    db.add_audit(
        org_id,
        user["id"],
        "invitation.cancel",
        "invitation",
        invitation_id,
        {"email": inv["email"]},
    )
    return {"ok": True, "deleted": invitation_id}


@router.get("/invitations/my", response_model=list[InvitationOut])
def moi_priglasheniya(user: dict = Depends(current_user)):
    return [InvitationOut(**i) for i in db.list_invitations_by_email(user["email"])]


@router.post("/invitations/accept")
def prinyat_priglashenie(body: InvitationAccept, user: dict = Depends(current_user)):
    inv = db.get_invitation_by_token_hash(security.hesh_token(body.token))
    if not inv:
        raise HTTPException(status_code=404, detail="Priglashenie ne najdeno")
    if inv["status"] != "pending":
        raise HTTPException(status_code=409, detail="Priglashenie uzhe ne aktivno")
    if inv["expires_at"] < db.sejchas_utc():
        db.update_invitation_status(inv["id"], "expired")
        raise HTTPException(status_code=410, detail="Srok priglasheniya istek")
    if inv["email"].lower() != user["email"].lower():
        raise HTTPException(status_code=403, detail="Priglashenie vystavleno na drugoj email")

    if db.get_membership(user["id"], inv["org_id"]):
        db.update_invitation_status(inv["id"], "accepted", db.sejchas_utc())
        return {"ok": True, "org_id": inv["org_id"], "role": inv["role"], "already_member": True}

    db.add_membership(user["id"], inv["org_id"], inv["role"])
    db.update_invitation_status(inv["id"], "accepted", db.sejchas_utc())

    org = db.get_org(inv["org_id"])
    db.add_notification(
        user["id"],
        inv["org_id"],
        "Приглашение принято",
        f"Вы вступили в организацию «{org['name'] if org else inv['org_id']}» с ролью {inv['role']}",
        "invitation_accepted",
    )
    if inv["invited_by"]:
        db.add_notification(
            inv["invited_by"],
            inv["org_id"],
            "Приглашение принято",
            f"{user['email']} принял(а) приглашение ({inv['role']})",
            "invitation_accepted",
        )
    db.add_audit(
        inv["org_id"],
        user["id"],
        "invitation.accept",
        "invitation",
        inv["id"],
        {"email": inv["email"], "role": inv["role"]},
    )
    return {"ok": True, "org_id": inv["org_id"], "role": inv["role"]}
