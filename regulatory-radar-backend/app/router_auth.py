# router_auth.py — registraciya, vhod, vyhod, "kto ya"
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from . import db, mailer, ratelimit, security
from .config import (
    AUTH_TOKEN_TTL_HOURS,
    FORGOT_LIMIT,
    FORGOT_WINDOW_SECONDS,
    FRONTEND_URL,
    LOGIN_IP_MAX_FAILS,
    LOGIN_MAX_FAILS,
    LOGIN_WINDOW_SECONDS,
    REGISTER_LIMIT,
    REGISTER_WINDOW_SECONDS,
    RESEND_LIMIT,
    RESEND_WINDOW_SECONDS,
    SESSION_TTL_HOURS,
)
from .deps import current_user, vzyat_token
from .schemas import (
    ActiveOrgIn,
    ChangeEmailIn,
    ForgotPasswordIn,
    LoginIn,
    MeOut,
    NotificationSettingsIn,
    NotificationSettingsOut,
    PasswordChangeIn,
    ProfileUpdate,
    RegisterIn,
    ResetPasswordIn,
    SessionOut,
    TokenIssuedOut,
    TokenOut,
    UserOut,
    VerifyEmailIn,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _novaya_sessiya(user_id: str) -> str:
    token = security.novyj_token()
    istek = (datetime.now(timezone.utc) + timedelta(hours=SESSION_TTL_HOURS)).isoformat()
    db.create_session(security.hesh_token(token), user_id, istek)
    return token


def _novyj_auth_token(user_id: str, purpose: str) -> str:
    token = security.novyj_token()
    db.delete_auth_tokens(user_id, purpose)
    db.create_auth_token(
        {
            "id": security.novyj_id(),
            "user_id": user_id,
            "token_hash": security.hesh_token(token),
            "purpose": purpose,
            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=AUTH_TOKEN_TTL_HOURS)).isoformat(),
            "created_at": db.sejchas_utc(),
        }
    )
    return token


def _token_dlya_otvetu(token: str) -> str | None:
    # v dev-rezhime (SMTP ne nastroyen) vozvraschaem token frontu, chtoby mozhno bylo proverit
    return None if mailer.mailer_nastroen() else token


def _user_out(user: dict) -> UserOut:
    return UserOut(
        id=user["id"],
        email=user["email"],
        display_name=user.get("display_name"),
        position=user.get("position"),
        email_verified=bool(user.get("email_verified")),
        created_at=user["created_at"],
    )


@router.post("/register", response_model=TokenOut, status_code=201)
def registraciya(body: RegisterIn, request: Request):
    klyuch_reg = f"register:{_ip(request)}"
    if ratelimit.blokirovan(klyuch_reg, REGISTER_LIMIT, REGISTER_WINDOW_SECONDS):
        raise HTTPException(status_code=429, detail="Slishkom mnogo popytok registracii. Poprobujte pozzhe.")
    ratelimit.zapisat(klyuch_reg, REGISTER_WINDOW_SECONDS)

    pochta = (body.email or "").strip().lower()
    if not security.email_pohozh_na_pravdu(pochta):
        raise HTTPException(status_code=422, detail="Nekorrektnyj email")
    if not security.parol_dostatochno_nadezhnyj(body.password):
        raise HTTPException(
            status_code=422,
            detail="Parol: ne menee 8 simvolov, dolzhny byt bukva i cifra",
        )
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

    verify_token = _novyj_auth_token(user["id"], "verify_email")
    mailer.otpravit_pismo(
        user["email"],
        "RegRadar — подтвердите электронную почту",
        f"Здравствуйте! Подтвердите email по ссылке: {FRONTEND_URL}/verify-email?token={verify_token}",
    )

    token = _novaya_sessiya(user["id"])
    return TokenOut(
        token=token,
        user=_user_out(user),
        email_verification_token=_token_dlya_otvetu(verify_token),
    )


@router.post("/login", response_model=TokenOut)
def vhod(body: LoginIn, request: Request):
    pochta = (body.email or "").strip().lower()
    k_email = f"login_fail:email:{pochta}"
    k_ip = f"login_fail:ip:{_ip(request)}"
    if ratelimit.blokirovan(
        k_email, LOGIN_MAX_FAILS, LOGIN_WINDOW_SECONDS
    ) or ratelimit.blokirovan(k_ip, LOGIN_IP_MAX_FAILS, LOGIN_WINDOW_SECONDS):
        raise HTTPException(
            status_code=429,
            detail="Slishkom mnogo neudachnyh popytok. Poprobujte pozzhe.",
        )

    user = db.get_user_by_email(pochta)
    if not user or not security.proverit_parol(body.password, user["password_hash"]):
        ratelimit.zapisat(k_email, LOGIN_WINDOW_SECONDS)
        ratelimit.zapisat(k_ip, LOGIN_WINDOW_SECONDS)
        raise HTTPException(status_code=401, detail="Nevernyj email ili parol")
    ratelimit.ochistit(k_email)
    return TokenOut(token=_novaya_sessiya(user["id"]), user=_user_out(user))


@router.post("/logout")
def vyhod(request: Request, user: dict = Depends(current_user)):
    token = vzyat_token(request)
    if token:
        db.delete_session(security.hesh_token(token))
    return {"ok": True}


@router.get("/sessions", response_model=list[SessionOut])
def moi_sessii(request: Request, user: dict = Depends(current_user)):
    token = vzyat_token(request)
    current_hash = security.hesh_token(token) if token else None
    return [
        SessionOut(
            created_at=s["created_at"],
            expires_at=s["expires_at"],
            is_current=(s["token_hash"] == current_hash),
        )
        for s in db.list_sessions(user["id"])
    ]


@router.post("/logout-all")
def vyhod_otovsudu(user: dict = Depends(current_user)):
    db.delete_user_sessions(user["id"])
    return {"ok": True}


@router.post("/sessions/revoke-others")
def otmenit_chuzhie_sessii(request: Request, user: dict = Depends(current_user)):
    token = vzyat_token(request)
    if token:
        db.delete_other_sessions(user["id"], security.hesh_token(token))
    return {"ok": True}


@router.get("/me", response_model=MeOut)
def ya(user: dict = Depends(current_user)):
    orgs = db.list_user_orgs(user["id"])
    return MeOut(user=_user_out(user), organizations=orgs, active_org_id=user.get("active_org_id"))


@router.patch("/me", response_model=UserOut)
def obnovit_profil(body: ProfileUpdate, user: dict = Depends(current_user)):
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        return _user_out(user)
    if "display_name" in fields:
        imya = (fields["display_name"] or "").strip()
        if not imya:
            raise HTTPException(status_code=422, detail="Imya ne mozhet byt pustym")
        fields["display_name"] = imya
    if "position" in fields:
        fields["position"] = (fields["position"] or "").strip() or None
    db.update_user_profile(user["id"], fields)
    return _user_out(db.get_user(user["id"]))


@router.post("/change-email", response_model=TokenIssuedOut)
def smenit_email(body: ChangeEmailIn, user: dict = Depends(current_user)):
    if not security.proverit_parol(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Nevernyj parol")
    novaya = (body.new_email or "").strip().lower()
    if not security.email_pohozh_na_pravdu(novaya):
        raise HTTPException(status_code=422, detail="Nekorrektnyj email")
    if novaya == user["email"]:
        raise HTTPException(status_code=422, detail="Eto uzhe vash email")
    if db.get_user_by_email(novaya):
        raise HTTPException(status_code=409, detail="Email uzhe zaregistrirovan")

    db.update_email(user["id"], novaya)
    verify_token = _novyj_auth_token(user["id"], "verify_email")
    mailer.otpravit_pismo(
        novaya,
        "RegRadar — подтвердите новую электронную почту",
        f"Подтвердите email: {FRONTEND_URL}/verify-email?token={verify_token}",
    )
    return TokenIssuedOut(
        message="Email izmenen, podtverdite novyj adres",
        dev_token=_token_dlya_otvetu(verify_token),
    )


@router.get("/notification-settings", response_model=NotificationSettingsOut)
def poluchit_nastrojki_uvedomlenij(user: dict = Depends(current_user)):
    return NotificationSettingsOut(**db.get_notification_settings(user["id"]))


@router.patch("/notification-settings", response_model=NotificationSettingsOut)
def izmenit_nastrojki_uvedomlenij(
    body: NotificationSettingsIn, user: dict = Depends(current_user)
):
    prefs = db.get_notification_settings(user["id"])
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            prefs[k] = bool(v)
    db.set_notification_settings(user["id"], prefs)
    return NotificationSettingsOut(**prefs)


@router.patch("/active-org")
def vybrat_aktivnuyu_organizaciyu(body: ActiveOrgIn, user: dict = Depends(current_user)):
    if not db.get_membership(user["id"], body.org_id):
        raise HTTPException(status_code=403, detail="Net dostupa k organizacii")
    db.set_active_org(user["id"], body.org_id)
    return {"ok": True, "active_org_id": body.org_id}


@router.post("/change-password")
def smenit_parol(body: PasswordChangeIn, request: Request, user: dict = Depends(current_user)):
    if not security.proverit_parol(body.old_password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Nevernyj tekuschij parol")
    if not security.parol_dostatochno_nadezhnyj(body.new_password):
        raise HTTPException(
            status_code=422, detail="Novyj parol: ne menee 8 simvolov, dolzhny byt bukva i cifra"
        )
    db.update_password(user["id"], security.hesh_parol(body.new_password))

    # posle smeny parolya ostavim tolko tekuschuyu sessiyu
    token = vzyat_token(request)
    if token:
        db.delete_other_sessions(user["id"], security.hesh_token(token))
    else:
        db.delete_user_sessions(user["id"])
    return {"ok": True}


@router.post("/verify-email")
def podtverdit_pochty(body: VerifyEmailIn):
    row = db.get_auth_token(security.hesh_token(body.token), "verify_email")
    if not row:
        raise HTTPException(status_code=404, detail="Token not found")
    if row.get("used_at"):
        raise HTTPException(status_code=409, detail="Token already used")
    if row["expires_at"] < db.sejchas_utc():
        raise HTTPException(status_code=410, detail="Token expired")
    db.mark_email_verified(row["user_id"])
    db.mark_auth_token_used(row["id"], db.sejchas_utc())
    return {"ok": True}


@router.post("/resend-verification", response_model=TokenIssuedOut)
def pereotpravit_pismo(user: dict = Depends(current_user)):
    if user.get("email_verified"):
        return TokenIssuedOut(message="Email uzhe podtverzhden")
    klyuch = f"resend:{user['id']}"
    if ratelimit.blokirovan(klyuch, RESEND_LIMIT, RESEND_WINDOW_SECONDS):
        raise HTTPException(status_code=429, detail="Slishkom chastye zaprosy. Poprobujte pozzhe.")
    ratelimit.zapisat(klyuch, RESEND_WINDOW_SECONDS)
    token = _novyj_auth_token(user["id"], "verify_email")
    mailer.otpravit_pismo(
        user["email"],
        "RegRadar — подтвердите электронную почту",
        f"Подтвердите email: {FRONTEND_URL}/verify-email?token={token}",
    )
    return TokenIssuedOut(message="Pismo otpravleno", dev_token=_token_dlya_otvetu(token))


@router.post("/forgot-password", response_model=TokenIssuedOut)
def zabyl_parol(body: ForgotPasswordIn):
    pochta = (body.email or "").strip().lower()
    klyuch = f"forgot:{pochta}"
    if ratelimit.blokirovan(klyuch, FORGOT_LIMIT, FORGOT_WINDOW_SECONDS):
        raise HTTPException(status_code=429, detail="Slishkom chastye zaprosy. Poprobujte pozzhe.")
    ratelimit.zapisat(klyuch, FORGOT_WINDOW_SECONDS)
    user = db.get_user_by_email(pochta)
    if not user:
        return TokenIssuedOut(message="Esli email zaregistrirovan, pismo otpravleno")
    token = _novyj_auth_token(user["id"], "reset_password")
    mailer.otpravit_pismo(
        pochta,
        "RegRadar — сброс пароля",
        f"Сброс пароля: {FRONTEND_URL}/reset-password?token={token}",
    )
    return TokenIssuedOut(
        message="Esli email zaregistrirovan, pismo otpravleno",
        dev_token=_token_dlya_otvetu(token),
    )


@router.post("/reset-password")
def sbrosit_parol(body: ResetPasswordIn):
    row = db.get_auth_token(security.hesh_token(body.token), "reset_password")
    if not row:
        raise HTTPException(status_code=404, detail="Token not found")
    if row.get("used_at"):
        raise HTTPException(status_code=409, detail="Token already used")
    if row["expires_at"] < db.sejchas_utc():
        raise HTTPException(status_code=410, detail="Token expired")
    if not security.parol_dostatochno_nadezhnyj(body.new_password):
        raise HTTPException(
            status_code=422, detail="Novyj parol: ne menee 8 simvolov, dolzhny byt bukva i cifra"
        )
    db.update_password(row["user_id"], security.hesh_parol(body.new_password))
    db.mark_auth_token_used(row["id"], db.sejchas_utc())
    db.delete_user_sessions(row["user_id"])
    return {"ok": True}
