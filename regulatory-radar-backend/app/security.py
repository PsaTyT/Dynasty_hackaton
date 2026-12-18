# security.py — paroli, tokeny, prava rolej
import hashlib
import hmac
import secrets

# chislo iteracij pbkdf2 (chem bolshe — tem medlennee, no nadezhnee)
ITERACII = 200_000

# matrica prav: 5 rolej iz TZ
# OWNER — vladelec organizacii, polnyj dostup
# ORG_ADMIN — upravlyaet sotrudnikami, rolyami i korporativnymi dokumentami
# COMPLIANCE_MANAGER — analiziruet normativnye izmeneniya i dokumenty
# EMPLOYEE — zagruzhaet dokumenty i vypolnyaet naznachennye zadachi
# VIEWER — prosmotr razreshennyh dokumentov i otchetov
ROLE_PERMS = {
    "OWNER": {
        "org.manage",
        "member.manage",
        "member.view",
        "invitation.manage",
        "audit.read",
        "source.read",
        "source.manage",
        "document.upload",
        "document.read",
        "document.read.all",
        "document.update",
        "document.delete",
        "document.acl",
        "requirement.read",
        "requirement.manage",
        "task.read",
        "task.manage",
        "report.read",
    },
    "ORG_ADMIN": {
        "org.manage",
        "member.manage",
        "member.view",
        "invitation.manage",
        "audit.read",
        "source.read",
        "source.manage",
        "document.upload",
        "document.read",
        "document.read.all",
        "document.update",
        "document.delete",
        "document.acl",
        "requirement.read",
        "requirement.manage",
        "task.read",
        "task.manage",
        "report.read",
    },
    "COMPLIANCE_MANAGER": {
        "member.view",
        "source.read",
        "source.manage",
        "document.upload",
        "document.read",
        "document.read.all",
        "document.update",
        "document.delete",
        "requirement.read",
        "requirement.manage",
        "task.read",
        "task.manage",
        "report.read",
    },
    "EMPLOYEE": {
        "source.read",
        "document.upload",
        "document.read",
        "document.update_own",
        "requirement.read",
        "task.read",
        "task.update_own",
        "report.read",
    },
    "VIEWER": {
        "source.read",
        "document.read",
        "requirement.read",
        "task.read",
        "report.read",
    },
}

ROLES = tuple(ROLE_PERMS.keys())


def hesh_parol(parol: str) -> str:
    """pbkdf2_sha256$iteracii$sol_hex$hesh_hex"""
    sol = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", parol.encode("utf-8"), sol, ITERACII)
    return f"pbkdf2_sha256${ITERACII}${sol.hex()}${dk.hex()}"


def proverit_parol(parol: str, hesh: str) -> bool:
    try:
        algo, iters, sol_hex, dk_hex = hesh.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", parol.encode("utf-8"), bytes.fromhex(sol_hex), int(iters))
        return hmac.compare_digest(dk.hex(), dk_hex)
    except Exception:
        return False


def novyj_token() -> str:
    return secrets.token_urlsafe(32)


def hesh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def novyj_id() -> str:
    # 32 hex simvola — korotko i unikalno
    return secrets.token_hex(16)


def email_pohozh_na_pravdu(pochta: str) -> bool:
    # prostaya proverka, bez vneshnih bibliotek
    pochta = (pochta or "").strip()
    if "@" not in pochta or " " in pochta:
        return False
    local, _, domain = pochta.partition("@")
    return bool(local) and "." in domain and not domain.startswith(".") and not domain.endswith(".")


def parol_dostatochno_nadezhnyj(parol: str) -> bool:
    """Minimum: 8 simvolov, est bukva i cifra."""
    if not parol or len(parol) < 8:
        return False
    return any(ch.isalpha() for ch in parol) and any(ch.isdigit() for ch in parol)
