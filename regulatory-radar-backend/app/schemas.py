# schemas.py — modeli zaprosov/otvetov dlya fronta (OpenAPI)
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field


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
    analysis_requested: bool = False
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


AnalysisStatus = Literal["compliant", "must_change", "needs_review", "not_applicable", "insufficient_data"]


class DocumentFragment(BaseModel):
    text: str
    source: str
    location_kind: Literal["page", "paragraph", "table"]
    page_or_para: int
    clause: str | None = None


class RequirementFinding(BaseModel):
    title: str
    reference: str
    requirement_text: str
    source_url: str
    status: AnalysisStatus
    explanation: str
    matches: list[DocumentFragment]
    related_fragments: list[DocumentFragment]
    problems: list[str]
    recommendations: list[str]


ReviewStatus = Literal["match", "inconsistency", "needs_review"]


class DocumentCheck(BaseModel):
    category: Literal["date", "amount", "terms", "reference", "missing_field"]
    status: ReviewStatus
    title: str
    explanation: str
    evidence: list[DocumentFragment]
    source_url: str | None = None


class DateMention(BaseModel):
    raw: str
    normalized: date | None
    location_kind: Literal["page", "paragraph", "table"]
    page_or_para: int
    clause: str | None = None
    context: str | None = None


class LegalReference(BaseModel):
    number: str
    stated_date: date | None
    evidence: DocumentFragment
    official_date: date | None = None
    source_url: str | None = None


class DocumentReport(BaseModel):
    document_id: str
    document_name: str
    checked_at: str
    normative_basis_verified_on: str | None
    scope: str
    model: str
    extracted_fragments: int
    summary: dict[AnalysisStatus, int]
    findings: list[RequirementFinding]
    document_type: str | None = None
    topic: str | None = None
    document_summary: str | None = None
    review_summary: dict[ReviewStatus, int] = Field(default_factory=dict)
    document_checks: list[DocumentCheck] = Field(default_factory=list)
    dates: list[DateMention] = Field(default_factory=list)
    legal_references: list[LegalReference] = Field(default_factory=list)
