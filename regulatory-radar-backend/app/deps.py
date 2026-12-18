# deps.py — zavisimosti FastAPI: kto ty i chto tebe mozhno
from datetime import datetime

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import db, security
from .security import ROLE_PERMS

bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="BearerAuth",
    description="Вставьте token из ответа POST /api/auth/login или POST /api/auth/register.",
)


def vzyat_token(request: Request) -> str | None:
    """Token berem iz Authorization: Bearer ... ili iz cookie access_token."""
    zagolovok = request.headers.get("Authorization", "")
    if zagolovok.lower().startswith("bearer "):
        return zagolovok[7:].strip()
    return request.cookies.get("access_token")


def current_user(
    request: Request,
    bearer: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict:
    token = bearer.credentials.strip() if bearer else vzyat_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Ne avtorizovan")

    sessiya = db.get_session(security.hesh_token(token))
    if not sessiya:
        raise HTTPException(status_code=401, detail="Sessiya ne najdena")

    try:
        istek = datetime.fromisoformat(sessiya["expires_at"])
        srok_ok = istek >= datetime.now(istek.tzinfo)
    except Exception:
        srok_ok = False
    if not srok_ok:
        raise HTTPException(status_code=401, detail="Sessiya istekla")

    user = db.get_user(sessiya["user_id"])
    if not user:
        raise HTTPException(status_code=401, detail="Polzovatel ne najden")
    return user


def membership_or_403(org_id: str, user: dict) -> dict:
    m = db.get_membership(user["id"], org_id)
    if not m:
        raise HTTPException(status_code=403, detail="Net dostupa k organizacii")
    return m


def check_perm(user: dict, org_id: str, perm: str) -> dict:
    """Proveryaet chlenstvo v org i konkretnoe pravo roli."""
    m = membership_or_403(org_id, user)
    if perm not in ROLE_PERMS.get(m["role"], set()):
        raise HTTPException(status_code=403, detail=f"Nedostatochno prav: {perm}")
    return m


def require_perm(perm: str):
    """Gotovaya zavisimost dlya buduschih endpointov: org_id bere tsya iz zaprosa."""

    def dep(org_id: str, user: dict = Depends(current_user)):
        check_perm(user, org_id, perm)
        return user

    return dep


def mozhet_chitat_dokument(user: dict, doc: dict, membership: dict | None = None) -> bool:
    """Dostup k dokumentu po roli i ACL (matrica — v README)."""
    m = membership or db.get_membership(user["id"], doc["org_id"])
    perms = ROLE_PERMS.get((m or {}).get("role"), set())
    if doc.get("uploaded_by") == user["id"]:
        return True  # avtor vidit svoj dokument
    if db.has_document_access(doc["id"], user["id"]):
        return True  # yavno vydannyj dostup
    if doc.get("access_level") == "restricted":
        return "document.acl" in perms  # OWNER / ORG_ADMIN upravlyayut dostupom
    return "document.read.all" in perms  # korporativnye dokumenty


def check_doc_perm(user: dict, doc: dict, perm: str) -> dict:
    """Kak check_perm, no uchityvaet document.update_own dlya avtora dokumenta."""
    m = membership_or_403(doc["org_id"], user)
    perms = ROLE_PERMS.get(m["role"], set())
    if perm in perms:
        return m
    if (
        perm == "document.update"
        and "document.update_own" in perms
        and doc.get("uploaded_by") == user["id"]
    ):
        return m
    raise HTTPException(status_code=403, detail=f"Nedostatochno prav: {perm}")


def user_has_perm_anywhere(user: dict, perm: str) -> bool:
    """Est li pravo hotya by v odnoj organizacii polzovatelya (dlya globalnyh sushnostej)."""
    for org in db.list_user_orgs(user["id"]):
        if perm in ROLE_PERMS.get(org.get("role") or "", set()):
            return True
    return False


def require_perm_anywhere(perm: str):
    def dep(user: dict = Depends(current_user)):
        if not user_has_perm_anywhere(user, perm):
            raise HTTPException(status_code=403, detail=f"Nedostatochno prav: {perm}")
        return user

    return dep
