# router_reports.py — svodnye otchety po organizacii
import json
from collections import defaultdict

from fastapi import APIRouter, Depends, Query

from . import db
from .deps import check_perm, current_user
from .schemas import ReportSummary

router = APIRouter(prefix="/api/reports", tags=["reports"])


def _blok(by_status: dict) -> dict:
    return {"total": sum(by_status.values()), "by_status": by_status}


@router.get("/summary", response_model=ReportSummary)
def svodka(org_id: str = Query(...), user: dict = Depends(current_user)):
    check_perm(user, org_id, "report.read")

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
