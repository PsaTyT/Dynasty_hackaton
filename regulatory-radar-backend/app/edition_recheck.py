"""Review ready documents against newly applicable editions in the catalog."""

import logging
from collections import Counter
from datetime import datetime, timedelta, timezone

from . import ai_client, config, db, official_rules
from .document_analysis import _extract_fragments
from .norm_review import auto_select_norms, official_explanation, select_evidence
from .schemas import DocumentFragment, DocumentReport, NormReview
from .source_comparison import compare_passages, tokens

logger = logging.getLogger(__name__)


def _quoted_passage(fragments: list[DocumentFragment], wording: str) -> list[DocumentFragment]:
    needle = tokens(wording)
    if len(needle) < 6:
        return []
    phrase = " " + " ".join(needle) + " "
    return [
        fragment for fragment in fragments
        if phrase in (" " + " ".join(tokens(fragment.text)) + " ")
    ]


def _review_meaning(
    review: NormReview, paragraphs: list[DocumentFragment], *, text_differs: bool, official: bool = False,
) -> NormReview:
    assessed = ai_client.analyze_requirement(
        f"{review.reference}. {review.requirement}",
        [{"text": paragraph.text, "candidate_index": index} for index, paragraph in enumerate(paragraphs)],
    )
    status = assessed["status"]
    matches = [paragraphs[item["candidate_index"]] for item in assessed["matches"]]
    if not matches or status in {"insufficient_data", "not_applicable"}:
        return review.model_copy(update={
            "method": "gigachat",
            "explanation": review.explanation + " GigaChat не подтвердил смысловой вывод по этим абзацам.",
        })
    if official and status in {"must_change", "compliant"} and review.status != "compliant":
        return review.model_copy(update={
            "method": "gigachat", "status": "needs_review", "evidence": matches,
            "explanation": review.explanation + " Полное соблюдение или нарушение нормы требует подтверждения.",
        })
    if (text_differs and status == "compliant") or (review.status == "compliant" and status != "compliant"):
        return review.model_copy(update={
            "method": "gigachat", "status": "needs_review",
            "explanation": review.explanation + " Смысловая оценка GigaChat отличается: " + assessed["explanation"],
        })
    return review.model_copy(update={
        "method": "gigachat", "status": status, "explanation": assessed["explanation"], "evidence": matches,
    })


def _recheck(
    doc: dict, norm_id: str, edition_id: str, now: datetime, *, use_model: bool,
) -> tuple[str, str | None]:
    report = DocumentReport.model_validate_json(doc["analysis_report"])
    if report.auto_norm_selection and report.auto_norm_selection.pinned_date:
        return "historical", None
    if any(
        item.norm_id == norm_id and item.edition_id == edition_id
        and item.method == "gigachat"
        for item in report.norm_reviews
    ):
        return "reviewed_model", None
    if not use_model and any(
        item.norm_id == norm_id and item.edition_id == edition_id and item.rechecked_at
        for item in report.norm_reviews
    ):
        return "current", None

    fragments = _extract_fragments(doc)
    selection, catalog = auto_select_norms(fragments, as_of=now.date())
    norm = catalog.get(norm_id)
    if not norm or norm.edition_id != edition_id:
        kept = [item for item in report.norm_reviews if item.norm_id != norm_id]
        if len(kept) != len(report.norm_reviews) and norm_id.startswith("act-"):
            report.norm_reviews = kept
            report.auto_norm_selection = selection
            report.checked_at = now.isoformat()
            return "unrelated", report.model_dump_json()
        return "unrelated", None
    exact = _quoted_passage(fragments, norm.requirement)
    candidates = select_evidence(norm, fragments) or exact
    if not candidates:
        return "unrelated", None

    previous = next((item for item in report.norm_reviews if item.norm_id == norm_id), None)
    outdated = _quoted_passage(candidates, previous.requirement) if previous and previous.edition_id else []
    changed = compare_passages(candidates, [norm.requirement], norm.url, whole_passages=True)
    status = "needs_review"
    if outdated and previous.requirement != norm.requirement:
        evidence = outdated
        explanation = "Найдена формулировка прежней редакции. Сверьте этот абзац с новым текстом нормы."
    elif changed:
        evidence = changed[0].evidence
        explanation = "Найден близкий фрагмент с отличающейся формулировкой. Сверьте его с новой редакцией нормы."
    elif exact:
        evidence = exact
        status = "compliant"
        explanation = "Формулировка совпадает с текстом новой редакции. Совпадение относится к этому фрагменту."
    elif norm.official:
        evidence = candidates
        explanation = official_explanation(norm.requirement)
    else:
        evidence = candidates
        explanation = "Редакция нормы изменилась. Подходящие абзацы найдены, требуется смысловая сверка с новым текстом."

    review = NormReview(
        norm_id=norm_id, reference=norm.reference, source_url=norm.url, requirement=norm.requirement,
        status=status, explanation=explanation, evidence=evidence, method="local",
        edition_id=edition_id, effective_on=norm.effective_on, rechecked_at=now.isoformat(),
    )
    state = "reviewed"
    if use_model:
        # Normalized PDF pages and table rows cannot identify a single affected paragraph.
        paragraphs = [item for item in evidence if item.location_kind == "paragraph"][:8]
        if (paragraphs and doc["analysis_requested"] and norm.url.startswith("https://")
                and (not norm.official or official_rules.topic_for(norm.requirement))):
            try:
                review = _review_meaning(review, paragraphs, text_differs=bool(outdated or changed), official=norm.official)
                state = "reviewed_model"
            except ai_client.GigaChatError:
                if not norm.official:
                    raise
                state = "retry"
        else:
            state = "local_only"
    report.norm_reviews = [
        item for item in report.norm_reviews if item.norm_id != norm_id
    ] + [review]
    report.auto_norm_selection = selection
    report.checked_at = now.isoformat()
    return state, report.model_dump_json()


def recheck_effective_editions(*, now: datetime | None = None, limit: int = 4) -> dict[str, int]:
    now = now or datetime.now().astimezone()
    utc = now.astimezone(timezone.utc)
    timestamp = utc.isoformat()
    retry_at = (utc + timedelta(minutes=15)).isoformat()
    use_model = config.NORM_RECHECK_GIGACHAT and ai_client.ai_gotov()
    results: Counter[str] = Counter()
    remaining = limit
    scan_remaining = limit * 8
    for edition in db.list_review_norms(as_of=now.date().isoformat()):
        norm_id, edition_id = edition["id"], edition["edition_id"]
        if not edition_id:
            continue
        for doc in db.pending_edition_documents(norm_id, edition_id, timestamp, scan_remaining, use_model=use_model):
            scan_remaining -= 1
            key = (doc["id"], norm_id, edition_id)
            lease = db.claim_edition_recheck(key, timestamp, retry_at, use_model=use_model)
            if not lease:
                continue
            doc = db.get_doc(key[0])
            if (not doc or not doc["org_id"] or doc["status"] != "ready"
                    or not doc["analysis_requested"] or not doc["analysis_report"]):
                db.finish_edition_recheck(key, lease, "retry")
                continue
            try:
                state, replacement = _recheck(doc, norm_id, edition_id, now, use_model=use_model)
            except Exception as error:
                logger.warning("Повторная сверка документа %s отложена (%s).", doc["id"], type(error).__name__)
                state, replacement = "retry", None
            saved = db.finish_edition_recheck(
                key, lease, state, previous=doc["analysis_report"], report=replacement,
            )
            results[state if saved else "retry"] += 1
            if not saved or state != "unrelated":
                remaining -= 1
            if not remaining or not scan_remaining:
                return dict(results)
    return dict(results)
