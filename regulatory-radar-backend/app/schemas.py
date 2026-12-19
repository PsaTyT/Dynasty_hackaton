# schemas.py — modeli zaprosov/otvetov dlya fronta (OpenAPI)
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator


# ---------- auth ----------
class UserOut(BaseModel):
    id: str
    email: str
    display_name: Optional[str] = None
    position: Optional[str] = None
    email_verified: bool = False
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
    email_verification_token: Optional[str] = None


class MeOut(BaseModel):
    user: UserOut
    organizations: list[dict]
    active_org_id: Optional[str] = None


# ---------- organizacii ----------
class OrgIn(BaseModel):
    name: str
    inn: Optional[str] = None
    country: Optional[str] = None
    industry: Optional[str] = None
    site: Optional[str] = None
    contact_email: Optional[str] = None


class OrgUpdate(BaseModel):
    name: Optional[str] = None
    inn: Optional[str] = None
    country: Optional[str] = None
    industry: Optional[str] = None
    site: Optional[str] = None
    contact_email: Optional[str] = None


class OrgOut(BaseModel):
    id: str
    name: str
    inn: Optional[str] = None
    country: Optional[str] = None
    industry: Optional[str] = None
    site: Optional[str] = None
    contact_email: Optional[str] = None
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
    position: Optional[str] = None
    role: str
    documents_count: int = 0
    tasks_count: int = 0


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
    access_level: str = "org"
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


class OrganizationalImpact(BaseModel):
    areas: list[str]
    consequences: str


class PublicationImpactMatch(BaseModel):
    reference: str
    source_url: str
    explanation: str
    evidence: list[DocumentFragment]


class PublicationImpactDocument(BaseModel):
    id: str
    original_name: str
    findings: list[PublicationImpactMatch]


class PublicationImpact(BaseModel):
    state: Literal["waiting_for_text", "text_unavailable", "no_provisions", "checking", "complete", "archived"]
    total_documents: int = 0
    checked_documents: int = 0
    unreadable_documents: int = 0
    affected_documents: int = 0
    items: list[PublicationImpactDocument] = Field(default_factory=list)
    has_more: bool = False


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
    impact: OrganizationalImpact | None = None


ReviewStatus = Literal["match", "inconsistency", "needs_review"]


class DocumentCheck(BaseModel):
    category: Literal["date", "amount", "terms", "reference", "missing_field"]
    status: ReviewStatus
    title: str
    explanation: str
    evidence: list[DocumentFragment]
    source_url: str | None = None
    requirement_text: str | None = None
    impact: OrganizationalImpact | None = None
    reference_document_id: str | None = None
    rule_id: str | None = None

    @model_validator(mode="after")
    def separate_saved_source_quote(self) -> "DocumentCheck":
        if self.category == "reference" and self.source_url and not self.requirement_text:
            explanation, marker, quote = self.explanation.partition(" В источнике: «")
            if marker and quote.endswith("»."):
                self.explanation = explanation
                self.requirement_text = quote.removesuffix("».")
        return self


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


class RegulatoryChange(BaseModel):
    title: str
    provision: str
    action: str
    impact: OrganizationalImpact | None = None
    evidence: list[DocumentFragment]


class RegulatoryReview(BaseModel):
    changes: list[RegulatoryChange] = Field(default_factory=list)
    effective_from: date | None = None
    effective_evidence: list[DocumentFragment] = Field(default_factory=list)
    source_url: str | None = None
    historical: bool = False


class NormReview(BaseModel):
    norm_id: str
    reference: str
    source_url: str
    requirement: str
    status: AnalysisStatus
    explanation: str
    evidence: list[DocumentFragment] = Field(default_factory=list)
    method: Literal["local", "gigachat"]
    edition_id: str | None = None
    effective_on: date | None = None
    rechecked_at: str | None = None


class NormReviewRequest(BaseModel):
    norm_ids: list[str] = Field(min_length=1, max_length=5)
    use_model: bool = False


class NormSelection(BaseModel):
    profile: Literal["guarantee", "employment", "bank_account", "unknown"]
    norm_ids: list[str] = Field(default_factory=list)
    as_of: date | None = None
    pinned_date: bool = False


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
    regulatory_review: RegulatoryReview | None = None
    local_checks_version: int = 0
    norm_reviews: list[NormReview] = Field(default_factory=list)
    auto_norm_selection: NormSelection | None = None


# ---------- normativnye trebovaniya (monitoring) ----------
RequirementStatus = Literal["new", "reviewing", "processed"]


class RequirementIn(BaseModel):
    title: str
    text: Optional[str] = None
    source_name: Optional[str] = None
    source_url: Optional[str] = None
    category: Optional[str] = None
    applicability: Optional[str] = None
    published_at: Optional[str] = None
    effective_at: Optional[str] = None
    status: RequirementStatus = "new"


class RequirementUpdate(BaseModel):
    title: Optional[str] = None
    text: Optional[str] = None
    source_name: Optional[str] = None
    source_url: Optional[str] = None
    category: Optional[str] = None
    applicability: Optional[str] = None
    published_at: Optional[str] = None
    effective_at: Optional[str] = None
    status: Optional[RequirementStatus] = None


class RequirementOut(BaseModel):
    id: str
    title: str
    text: Optional[str] = None
    source_name: Optional[str] = None
    source_url: Optional[str] = None
    category: Optional[str] = None
    applicability: Optional[str] = None
    published_at: Optional[str] = None
    effective_at: Optional[str] = None
    status: str
    source_id: Optional[str] = None
    external_id: Optional[str] = None
    created_by: Optional[str] = None
    created_at: str
    updated_at: Optional[str] = None


# ---------- zadachi (plan dejstvij) ----------
TaskStatus = Literal["new", "in_progress", "review", "done"]
TaskPriority = Literal["low", "medium", "high"]


class TaskIn(BaseModel):
    title: str
    description: Optional[str] = None
    requirement_id: Optional[str] = None
    analysis_id: Optional[str] = None
    assignee_id: Optional[str] = None
    due_date: Optional[str] = None
    priority: TaskPriority = "medium"
    status: TaskStatus = "new"


class TaskUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    requirement_id: Optional[str] = None
    analysis_id: Optional[str] = None
    assignee_id: Optional[str] = None
    due_date: Optional[str] = None
    priority: Optional[TaskPriority] = None
    status: Optional[TaskStatus] = None


class TaskOut(BaseModel):
    id: str
    org_id: str
    title: str
    description: Optional[str] = None
    requirement_id: Optional[str] = None
    analysis_id: Optional[str] = None
    assignee_id: Optional[str] = None
    assignee_email: Optional[str] = None
    assignee_name: Optional[str] = None
    created_by: Optional[str] = None
    due_date: Optional[str] = None
    priority: str
    status: str
    created_at: str
    updated_at: Optional[str] = None


# ---------- audit ----------
class AuditOut(BaseModel):
    id: str
    org_id: Optional[str] = None
    user_id: Optional[str] = None
    action: str
    entity_type: Optional[str] = None
    entity_id: Optional[str] = None
    meta: Optional[dict] = None
    created_at: str


# ---------- priglasheniya ----------
class InvitationIn(BaseModel):
    email: str
    role: str = "VIEWER"


class InvitationOut(BaseModel):
    id: str
    org_id: str
    email: str
    role: str
    status: str
    invited_by: Optional[str] = None
    expires_at: str
    created_at: str
    accepted_at: Optional[str] = None


class InvitationCreated(InvitationOut):
    token: str


class InvitationAccept(BaseModel):
    token: str


# ---------- uvedomleniya ----------
class NotificationOut(BaseModel):
    id: str
    user_id: str
    org_id: Optional[str] = None
    title: str
    message: Optional[str] = None
    kind: Optional[str] = None
    is_read: bool = False
    created_at: str


# ---------- otchety ----------
class ReportSummary(BaseModel):
    org_id: str
    generated_at: str
    members: int
    documents: dict
    analyses: dict
    requirements: dict
    tasks: dict


# ---------- profil ----------
class ProfileUpdate(BaseModel):
    display_name: Optional[str] = None
    position: Optional[str] = None


class PasswordChangeIn(BaseModel):
    old_password: str
    new_password: str


# ---------- istochniki monitoringa ----------
class SourceIn(BaseModel):
    name: str
    url: str
    category: Optional[str] = None
    applicability: Optional[str] = None
    interval_hours: int = 24
    is_active: bool = True


class SourceUpdate(BaseModel):
    name: Optional[str] = None
    url: Optional[str] = None
    category: Optional[str] = None
    applicability: Optional[str] = None
    interval_hours: Optional[int] = None
    is_active: Optional[bool] = None


class SourceOut(BaseModel):
    id: str
    org_id: str
    name: str
    url: str
    category: Optional[str] = None
    applicability: Optional[str] = None
    interval_hours: int
    is_active: bool
    last_checked_at: Optional[str] = None
    last_status: Optional[str] = None
    last_error: Optional[str] = None
    fail_count: int = 0
    created_by: Optional[str] = None
    created_at: str


class SourceCheckResult(BaseModel):
    ok: bool
    fetched: int = 0
    created: int = 0
    requirement_ids: list[str] = Field(default_factory=list)
    error: Optional[str] = None


# ---------- podtverzhdenie pochty / sbros parolya ----------
class VerifyEmailIn(BaseModel):
    token: str


class ForgotPasswordIn(BaseModel):
    email: str


class ResetPasswordIn(BaseModel):
    token: str
    new_password: str


class TokenIssuedOut(BaseModel):
    ok: bool = True
    message: str
    dev_token: Optional[str] = None


class SessionOut(BaseModel):
    created_at: str
    expires_at: str
    is_current: bool = False


# ---------- dostup k dokumentam (ACL) ----------
class AccessLevelIn(BaseModel):
    access_level: Literal["org", "restricted"]


class DocumentAccessIn(BaseModel):
    user_id: str


class DocumentAccessOut(BaseModel):
    user_id: str
    email: str
    display_name: Optional[str] = None
    created_at: str


# ---------- rasshirennye otchety ----------
class ReportDocumentOut(BaseModel):
    id: str
    original_name: str
    status: str
    created_at: str
    uploaded_by: Optional[str] = None
    analysis_requested: bool = False
    findings_total: int = 0
    by_status: dict = Field(default_factory=dict)


class RiskFindingOut(BaseModel):
    title: str
    reference: Optional[str] = None
    status: str
    explanation: Optional[str] = None
    recommendations: list[str] = Field(default_factory=list)


class ReportRiskOut(BaseModel):
    document_id: str
    original_name: str
    by_status: dict = Field(default_factory=dict)
    findings: list[RiskFindingOut] = Field(default_factory=list)


class AssigneeTasksOut(BaseModel):
    assignee_id: Optional[str] = None
    assignee_email: Optional[str] = None
    assignee_name: Optional[str] = None
    total: int = 0
    by_status: dict = Field(default_factory=dict)


class TaskDistributionOut(BaseModel):
    total: int = 0
    by_assignee: list[AssigneeTasksOut] = Field(default_factory=list)
    unassigned: int = 0


# ---------- profil: ustroystvo, email, uvedomleniya ----------
class ChangeEmailIn(BaseModel):
    new_email: str
    password: str


class NotificationSettingsIn(BaseModel):
    tasks: Optional[bool] = None
    analysis: Optional[bool] = None
    monitoring: Optional[bool] = None
    membership: Optional[bool] = None


class NotificationSettingsOut(BaseModel):
    tasks: bool = True
    analysis: bool = True
    monitoring: bool = True
    membership: bool = True


class ActiveOrgIn(BaseModel):
    org_id: str


# ---------- dashboard (glavnaya stranica) ----------
class DashboardRecentDocument(BaseModel):
    id: str
    original_name: str
    status: str
    created_at: str


class DashboardRecentRequirement(BaseModel):
    id: str
    title: str
    status: str
    published_at: Optional[str] = None


class DashboardOut(BaseModel):
    org_id: str
    generated_at: str
    documents_total: int
    documents_by_status: dict[str, int]
    documents_need_analysis: int
    risks_total: int
    risks_by_status: dict[str, int]
    tasks_total: int
    tasks_by_status: dict[str, int]
    tasks_overdue: int
    requirements_total: int
    requirements_by_status: dict[str, int]
    recent_documents: list[DashboardRecentDocument]
    recent_requirements: list[DashboardRecentRequirement]
