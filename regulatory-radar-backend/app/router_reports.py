# router_reports.py — svodnye otchety po organizacii i PDF-eksport
import json
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from . import db, pdf_report
from .deps import check_perm, current_user, mozhet_chitat_dokument
from .schemas import (
    AssigneeTasksOut,
    DashboardOut,
    DashboardRecentDocument,
    DashboardRecentRequirement,
    ReportDocumentOut,
    ReportRiskOut,
    ReportSummary,
    RequirementOut,
    RiskFindingOut,
    TaskDistributionOut,
)
from .security import ROLE_PERMS

router = APIRouter(prefix="/api/reports", tags=["reports"])


def _blok(by_status: dict) -> dict:
    return {"total": sum(by_status.values()), "by_status": by_status}


def _dostupnye_dokumenty(org_id: str, user: dict) -> list[dict]:
    # otchety ne dolzhny raskryvat restricted-dokumenty tem, u kogo net dostupa
    membership = db.get_membership(user["id"], org_id)
    return [
        d
        for d in db.list_docs_for_report(org_id)
        if mozhet_chitat_dokument(user, d, membership)
    ]


def _sobrat_svodku(org_id: str, user: dict) -> ReportSummary:
    docs = _dostupnye_dokumenty(org_id, user)
    docs_by = defaultdict(int)
    for d in docs:
        docs_by[d.get("status") or "unknown"] += 1

    tasks_by = db.count_by_status("tasks", org_id)
    reqs_by = db.count_by_status("requirements")

    findings_by = defaultdict(int)
    reports = [d for d in docs if d.get("analysis_report")]
    for row in reports:
        try:
            report = json.loads(row.get("analysis_report") or "{}")
            summary = report.get("summary") or {}
            for k, v in summary.items():
                if isinstance(v, int):
                    findings_by[k] += v
        except Exception:
            continue

    return ReportSummary(
        org_id=org_id,
        generated_at=db.sejchas_utc(),
        members=len(db.list_members(org_id)),
        documents=_blok(dict(docs_by)),
        analyses={
            "documents_with_report": len(reports),
            "findings_total": sum(findings_by.values()),
            "by_status": dict(findings_by),
        },
        requirements=_blok(reqs_by),
        tasks=_blok(tasks_by),
    )


@router.get("/summary", response_model=ReportSummary)
def svodka(org_id: str = Query(...), user: dict = Depends(current_user)):
    check_perm(user, org_id, "report.read")
    return _sobrat_svodku(org_id, user)


@router.get("/summary.pdf")
def svodka_pdf(org_id: str = Query(...), user: dict = Depends(current_user)):
    check_perm(user, org_id, "report.read")
    summary = _sobrat_svodku(org_id, user)
    org = db.get_org(org_id) or {"id": org_id, "name": org_id}
    try:
        content = pdf_report.build_summary_pdf(org, summary.model_dump())
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"PDF export unavailable: {e}")
    filename = f"regradar_report_{org_id}.pdf"
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _analiz_iz_otcheta(row: dict) -> dict:
    try:
        report = json.loads(row.get("analysis_report") or "{}")
    except Exception:
        return {"findings_total": 0, "by_status": {}}
    summary = report.get("summary") or {}
    by_status = {k: v for k, v in summary.items() if isinstance(v, int)}
    return {"findings_total": sum(by_status.values()), "by_status": by_status}


@router.get("/documents", response_model=list[ReportDocumentOut])
def otchet_po_dokumentam(org_id: str = Query(...), user: dict = Depends(current_user)):
    check_perm(user, org_id, "report.read")
    out = []
    for d in _dostupnye_dokumenty(org_id, user):
        inf = _analiz_iz_otcheta(d)
        out.append(
            ReportDocumentOut(
                id=d["id"],
                original_name=d["original_name"],
                status=d["status"],
                created_at=d["created_at"],
                uploaded_by=d.get("uploaded_by"),
                analysis_requested=bool(d.get("analysis_requested")),
                findings_total=inf["findings_total"],
                by_status=inf["by_status"],
            )
        )
    return out


@router.get("/risks", response_model=list[ReportRiskOut])
def otchet_riski(org_id: str = Query(...), user: dict = Depends(current_user)):
    check_perm(user, org_id, "report.read")
    gap_statuses = {"must_change", "needs_review", "insufficient_data"}
    out = []
    for d in _dostupnye_dokumenty(org_id, user):
        if not d.get("analysis_report"):
            continue
        try:
            report = json.loads(d["analysis_report"])
        except Exception:
            continue

        findings = []
        by_status = {}
        for f in report.get("findings") or []:
            st = f.get("status") or "?"
            by_status[st] = by_status.get(st, 0) + 1
            if st in gap_statuses:
                findings.append(
                    RiskFindingOut(
                        title=f.get("title") or "",
                        reference=f.get("reference"),
                        status=st,
                        explanation=f.get("explanation"),
                        recommendations=list(f.get("recommendations") or []),
                    )
                )
        if findings:
            out.append(
                ReportRiskOut(
                    document_id=d["id"],
                    original_name=d["original_name"],
                    by_status=by_status,
                    findings=findings,
                )
            )
    return out


@router.get("/tasks", response_model=TaskDistributionOut)
def otchet_zadachi(org_id: str = Query(...), user: dict = Depends(current_user)):
    check_perm(user, org_id, "report.read")
    tasks = db.list_tasks(org_id)
    grouped = {}
    for t in tasks:
        key = t.get("assignee_id") or "__none__"
        g = grouped.setdefault(
            key,
            {
                "assignee_id": t.get("assignee_id"),
                "assignee_email": t.get("assignee_email"),
                "assignee_name": t.get("assignee_name"),
                "total": 0,
                "by_status": defaultdict(int),
            },
        )
        g["total"] += 1
        g["by_status"][t["status"]] += 1

    by_assignee = []
    unassigned = 0
    for key, g in grouped.items():
        if key == "__none__":
            unassigned = g["total"]
            continue
        by_assignee.append(
            AssigneeTasksOut(
                assignee_id=g["assignee_id"],
                assignee_email=g["assignee_email"],
                assignee_name=g["assignee_name"],
                total=g["total"],
                by_status=dict(g["by_status"]),
            )
        )
    return TaskDistributionOut(total=len(tasks), by_assignee=by_assignee, unassigned=unassigned)


RISK_GAP_STATUSES = {"must_change", "needs_review", "insufficient_data"}


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(org_id: str = Query(...), user: dict = Depends(current_user)):
    """Агрегаты для главной страницы: документы, риски, задачи, требования."""
    check_perm(user, org_id, "report.read")
    membership = db.get_membership(user["id"], org_id) or {}
    perms = ROLE_PERMS.get(membership.get("role"), set())

    docs = _dostupnye_dokumenty(org_id, user)
    docs_by = defaultdict(int)
    risks_by = defaultdict(int)
    for d in docs:
        docs_by[d.get("status") or "unknown"] += 1
        if not d.get("analysis_report"):
            continue
        try:
            report = json.loads(d["analysis_report"])
        except Exception:
            continue
        for f in report.get("findings") or []:
            st = f.get("status") or "unknown"
            if st in RISK_GAP_STATUSES:
                risks_by[st] += 1

    if "task.manage" in perms:
        tasks = db.list_tasks(org_id)
    else:
        tasks = [t for t in db.list_tasks(org_id) if t.get("assignee_id") == user["id"]]
    tasks_by = defaultdict(int)
    today = db.sejchas_utc()[:10]
    overdue = 0
    for t in tasks:
        tasks_by[t["status"]] += 1
        if t.get("due_date") and t["status"] != "done" and str(t["due_date"])[:10] < today:
            overdue += 1

    reqs_by = db.count_by_status("requirements")

    return DashboardOut(
        org_id=org_id,
        generated_at=db.sejchas_utc(),
        documents_total=len(docs),
        documents_by_status=dict(docs_by),
        documents_need_analysis=sum(
            1 for d in docs if not d.get("analysis_requested") or d.get("status") == "failed"
        ),
        risks_total=sum(risks_by.values()),
        risks_by_status=dict(risks_by),
        tasks_total=len(tasks),
        tasks_by_status=dict(tasks_by),
        tasks_overdue=overdue,
        requirements_total=sum(reqs_by.values()),
        requirements_by_status=reqs_by,
        recent_documents=[
            DashboardRecentDocument(
                id=d["id"],
                original_name=d["original_name"],
                status=d["status"],
                created_at=d["created_at"],
            )
            for d in docs[:5]
        ],
        recent_requirements=[
            DashboardRecentRequirement(
                id=r["id"],
                title=r["title"],
                status=r["status"],
                published_at=r.get("published_at"),
            )
            for r in db.list_requirements(limit=5)
        ],
    )


@router.get("/requirements", response_model=list[RequirementOut])
def otchet_trebovaniya(
    org_id: str = Query(...),
    published_from: str | None = Query(None),
    published_to: str | None = Query(None),
    user: dict = Depends(current_user),
):
    check_perm(user, org_id, "report.read")
    rows = db.list_requirements(
        published_from=published_from, published_to=published_to, limit=200
    )
    return [RequirementOut(**r) for r in rows]
