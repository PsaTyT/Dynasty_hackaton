# router_auth.py — registraciya, vhod, vyhod, "kto ya"
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from . import db, security
from .config import SESSION_TTL_HOURS
from .deps import current_user, vzyat_token
from .schemas import LoginIn, MeOut, PasswordChangeIn, ProfileUpdate, RegisterIn, TokenOut, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _novaya_sessiya(user_id: str) -> str:
    token = security.novyj_token()
    istek = (datetime.now(timezone.utc) + timedelta(hours=SESSION_TTL_HOURS)).isoformat()
    db.create_session(security.hesh_token(token), user_id, istek)
    return token


def _user_out(user: dict) -> UserOut:
    return UserOut(
        id=user["id"],
        email=user["email"],
        display_name=user.get("display_name"),
        created_at=user["created_at"],
    )


@router.post("/register", response_model=TokenOut, status_code=201)
def registraciya(body: RegisterIn):
    pochta = (body.email or "").strip().lower()
    if not security.email_pohozh_na_pravdu(pochta):
        raise HTTPException(status_code=422, detail="Nekorrektnyj email")
    if len(body.password or "") < 6:
        raise HTTPException(status_code=422, detail="Parol dolzhen byt ne koroche 6 simvolov")
    if db.get_user_by_email(pochta):
        raise HTTPException(status_code=409, detail="Email uzhe zaregistrirovan")

    user = {
        "id": security.novyj_id(),
        "email": pochta,
        "password_hash": security.hesh_parol(body.password),
        "display_name": (body.display_name or pochta.split("@")[0]).strip(),
        "created_at": db.sejchas_utc(),
    }
    db.create_user(user)
    token = _novaya_sessiya(user["id"])
    return TokenOut(token=token, user=_user_out(user))


@router.post("/login", response_model=TokenOut)
def vhod(body: LoginIn):
    pochta = (body.email or "").strip().lower()
    user = db.get_user_by_email(pochta)
    if not user or not security.proverit_parol(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Nevernyj email ili parol")
    return TokenOut(token=_novaya_sessiya(user["id"]), user=_user_out(user))


@router.post("/logout")
def vyhod(request: Request, user: dict = Depends(current_user)):
    token = vzyat_token(request)
    if token:
        db.delete_session(security.hesh_token(token))
    return {"ok": True}


@router.get("/me", response_model=MeOut)
def ya(user: dict = Depends(current_user)):
    orgs = db.list_user_orgs(user["id"])
    return MeOut(user=_user_out(user), organizations=orgs)


@router.patch("/me", response_model=UserOut)
def obnovit_profil(body: ProfileUpdate, user: dict = Depends(current_user)):
    imya = (body.display_name or "").strip()
    if not imya:
        raise HTTPException(status_code=422, detail="Imya ne mozhet byt pustym")
    db.update_display_name(user["id"], imya)
    return _user_out(db.get_user(user["id"]))


@router.post("/change-password")
def smenit_parol(body: PasswordChangeIn, user: dict = Depends(current_user)):
    if not security.proverit_parol(body.old_password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Nevernyj tekuschij parol")
    if len(body.new_password or "") < 6:
        raise HTTPException(status_code=422, detail="Novyj parol dolzhen byt ne koroche 6 simvolov")
    db.update_password(user["id"], security.hesh_parol(body.new_password))
    return {"ok": True}
