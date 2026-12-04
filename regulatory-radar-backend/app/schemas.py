# schemas.py — modeli zaprosov/otvetov dlya fronta (OpenAPI)
from typing import Optional

from pydantic import BaseModel


# ---------- auth ----------
class UserOut(BaseModel):
    id: str
    email: str
    display_name: Optional[str] = None
    created_at: str


class RegisterIn(BaseModel):
    email: str
    password: str
    display_name: Optional[str] = None


class LoginIn(BaseModel):
    email: str
    password: str


class TokenOut(BaseModel):
    token: str
    user: UserOut


class MeOut(BaseModel):
    user: UserOut
    organizations: list[dict]


# ---------- organizacii ----------
class OrgIn(BaseModel):
    name: str
    inn: Optional[str] = None


class OrgOut(BaseModel):
    id: str
    name: str
    inn: Optional[str] = None
    created_at: str
    role: Optional[str] = None


class MemberIn(BaseModel):
    email: str
    role: str


class RoleIn(BaseModel):
    role: str


class MemberOut(BaseModel):
    user_id: str
    email: str
    display_name: Optional[str] = None
    role: str


# ---------- dokumenty ----------
class DocOut(BaseModel):
    id: str
    org_id: Optional[str] = None
    uploaded_by: Optional[str] = None
    original_name: str
    ext: str
    size_bytes: int
    mime: Optional[str] = None
    status: str
    pages_or_paras: Optional[int] = None
    error: Optional[str] = None
    created_at: str


class UploadOk(BaseModel):
    ok: bool = True
    document: DocOut
    message: str


class StatusIn(BaseModel):
    status: str
    error: Optional[str] = None
