# router_reports.py — svodnye otchety po organizacii i PDF-eksport
import json
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from . import db, pdf_report
from .deps import check_perm, current_user
from .schemas import ReportSummary

router = APIRouter(prefix="/api/reports", tags=["reports"])


def _blok(by_status: dict) -> dict:
    return {"total": sum(by_status.values()), "by_status": by_status}


def _sobrat_svodku(org_id: str) -> ReportSummary:
    docs_by = db.count_by_status("documents", org_id)
    tasks_by = db.count_by_status("tasks", org_id)
    reqs_by = db.count_by_status("requirements")

    findings_by = defaultdict(int)
    reports = db.list_docs_with_reports(org_id)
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
        documents=_blok(docs_by),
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
    return _sobrat_svodku(org_id)


@router.get("/summary.pdf")
def svodka_pdf(org_id: str = Query(...), user: dict = Depends(current_user)):
    check_perm(user, org_id, "report.read")
    summary = _sobrat_svodku(org_id)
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
