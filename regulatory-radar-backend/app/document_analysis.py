import logging
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import get_args

from docx import Document
from pypdf import PdfReader

from . import ai_client, db, pdf_ocr
from .config import AI_MODEL, UPLOAD_DIR
from .consistency_rules import RULESET_VERSION, refresh_consistency_checks
from .document_facts import inspect_facts
from .legacy_word import read_legacy_word
from .norm_review import review_auto_selected_norms
from .regulatory_analysis import verified_review
from .schemas import AnalysisStatus, DocumentCheck, DocumentFragment, DocumentReport, OrganizationalImpact, RegulatoryChange, RegulatoryReview, RequirementFinding, ReviewStatus
from .source_comparison import compare_known_editions, compare_passages, matching_editions

logger = logging.getLogger(__name__)
_analysis_slot = Lock()
_CLAUSE = re.compile(r"^(\d+(?:\.\d+)+)\b")
_APPEALS_TITLE = re.compile(r"^регламент\s+(?:о\s+)?рассмотрени[яию]\s+обращени[йя]\b", re.IGNORECASE)
_MAX_DOCUMENT_CHARS = 250_000
_CHUNK_CHARS = 1_400
_REVIEW_INPUT_CHARS = 56_000
_CANDIDATES_PER_RULE = 6
_SOURCE_URL = "https://www.cbr.ru/Crosscut/LawActs/File/12182#page=2"
_GENERAL_SCOPE = "Сверка дат, реквизитов, условий и нормативных ссылок, найденных в самом документе."
_REGULATORY_SCOPE = "Изменения и их возможное влияние по тексту загруженной редакции нормативного акта."
_BANK_APPEALS_SCOPE = (
    " Также проверены три требования статьи 30.1 Закона № 395-1 "
    "к рассмотрению обращений кредитной организацией."
)


@dataclass(frozen=True)
class _Rule:
    title: str
    part: int
    text: str
    search_terms: tuple[str, ...]
    impact: OrganizationalImpact

    @property
    def reference(self) -> str:
        return f"Часть {self.part} статьи 30.1 Федерального закона от 02.12.1990 № 395-1"


_RULES = (
    _Rule(
        title="Срок регистрации обращения",
        part=5,
        impact=OrganizationalImpact(
            areas=["Входящие обращения", "Делопроизводство", "Контроль сроков"],
            consequences="Обращение может быть зарегистрировано с опозданием или потеряться при передаче между сотрудниками.",
        ),
        text=(
            "Кредитная организация регистрирует обращение не позднее рабочего дня после его поступления."
        ),
        search_terms=("регистрац", "регистр", "журнал", "поступ", "присваива", "ближайшего рабочего дня"),
    ),
    _Rule(
        title="Общий срок ответа на обращение",
        part=7,
        impact=OrganizationalImpact(
            areas=["Клиентская поддержка", "Комплаенс", "Контроль сроков"],
            consequences="Заявители могут получить ответы позже установленного срока, что повышает риск повторных обращений и жалоб.",
        ),
        text=(
            "В общем случае кредитная организация рассматривает обращение и направляет заявителю ответ "
            "в течение 15 рабочих дней со дня регистрации. Иной срок может быть установлен федеральным "
            "законом."
        ),
        search_terms=("рабочих дней", "срок", "ответ заявителю", "ответ направ", "направляют в течение"),
    ),
    _Rule(
        title="Выбор формы ответа заявителем",
        part=10,
        impact=OrganizationalImpact(
            areas=["Клиентские коммуникации", "Исходящая корреспонденция"],
            consequences="Ответ может уйти по неподходящему каналу, и заявитель может его не получить.",
        ),
        text=(
            "Если заявитель при подаче обращения выбрал электронную или бумажную форму ответа, "
            "кредитная организация направляет ответ в выбранной форме."
        ),
        search_terms=("способ отправки", "форму ответа", "форме ответа", "бумаж", "электрон", "корреспонденц"),
    ),
)


class DocumentAnalysisError(ValueError):
    """Сообщение о документе, которое можно вернуть загрузившему его пользователю."""


def _portions(text: str) -> Iterator[str]:
    while len(text) > _CHUNK_CHARS:
        cut = text.rfind(" ", _CHUNK_CHARS // 2, _CHUNK_CHARS)
        if cut < 0:
            cut = _CHUNK_CHARS
        yield text[:cut]
        text = text[cut:].lstrip()
    if text:
        yield text


def _text_blocks(path: Path, extension: str) -> Iterator[tuple[str, str, int]]:
    if extension == "pdf":
        reader = PdfReader(path)
        if reader.is_encrypted:
            reader.decrypt("")
        try:
            pages = pdf_ocr.page_texts(reader, pdf_ocr.usable_text)
            for number, text in enumerate(pages, 1):
                yield text, "page", number
        except pdf_ocr.PdfOcrError as error:
            raise DocumentAnalysisError(str(error)) from error
        return
    if extension == "doc":
        try:
            paragraphs = read_legacy_word(path)
        except ValueError as error:
            raise DocumentAnalysisError(str(error)) from error
        for number, paragraph in enumerate(paragraphs, 1):
            yield paragraph, "paragraph", number
        return

    document = Document(path)
    for number, paragraph in enumerate(document.paragraphs, 1):
        yield paragraph.text, "paragraph", number
    for number, table in enumerate(document.tables, 1):
        for row in table.rows:
            yield " | ".join(cell.text for cell in row.cells), "table", number


def _extract_fragments(doc: dict) -> list[DocumentFragment]:
    fragments = []
    char_count = 0
    path = UPLOAD_DIR / doc["stored_name"]
    for text, location_kind, number in _text_blocks(path, doc["ext"]):
        normalized = " ".join(text.split())
        char_count += len(normalized)
        if char_count > _MAX_DOCUMENT_CHARS:
            raise DocumentAnalysisError("В документе слишком много текста для одной проверки. Разделите файл.")
        number_match = _CLAUSE.match(normalized) if location_kind == "paragraph" else None
        for portion in _portions(normalized):
            fragments.append(
                DocumentFragment(
                    text=portion,
                    source=doc["original_name"],
                    location_kind=location_kind,
                    page_or_para=number,
                    clause=number_match[1] if number_match else None,
                )
            )
    if not fragments:
        raise DocumentAnalysisError("Текст не найден. Нужен PDF с текстовым слоем или скан, пригодный для OCR.")
    return fragments


def _check_rule(rule: _Rule, fragments: list[DocumentFragment]) -> RequirementFinding:
    ranked = []
    for fragment in fragments:
        text = fragment.text.casefold()
        score = sum(term in text for term in rule.search_terms)
        ranked.append((score, fragment))
    ranked.sort(key=lambda item: item[0], reverse=True)
    candidates = [fragment.model_dump() for _, fragment in ranked[:_CANDIDATES_PER_RULE]]
    result = ai_client.analyze_requirement(f"{rule.reference}. {rule.text}", candidates)
    related_fragments = []
    if not result["matches"] and result["status"] in {"needs_review", "insufficient_data"} and ranked[0][0] >= 2:
        related_fragments = [ranked[0][1]]
    impact = rule.impact if result["status"] in {"must_change", "needs_review"} else None
    return RequirementFinding(
        impact=impact,
        title=rule.title,
        reference=rule.reference,
        requirement_text=rule.text,
        source_url=_SOURCE_URL,
        related_fragments=related_fragments,
        **result,
    )


def _review_windows(fragments: list[DocumentFragment]) -> Iterator[list[dict]]:
    # Keep the opening context when a large document needs several requests.
    header = [fragment.model_dump() for fragment in fragments[:3]]
    window = header.copy()
    overhead = 36
    header_chars = sum(len(item["text"]) + overhead for item in header)
    size = header_chars
    for fragment in fragments[3:]:
        cost = len(fragment.text) + overhead
        if size + cost > _REVIEW_INPUT_CHARS:
            yield window
            window = header.copy()
            size = header_chars
        window.append(fragment.model_dump())
        size += cost
    yield window


def _build_report(doc: dict) -> DocumentReport:
    fragments = _extract_fragments(doc)
    regulatory = verified_review(fragments)
    dates, references, checks = inspect_facts(fragments)
    checks.extend(compare_known_editions(fragments, references))
    reviews = [ai_client.inspect_document(window) for window in _review_windows(fragments)]
    overview = reviews[0]
    if regulatory is None:
        changes = []
        for review in reviews:
            for result in review["checks"]:
                check = DocumentCheck.model_validate(result)
                if check not in checks:
                    checks.append(check)
            for result in review.get("regulatory_changes", []):
                change = RegulatoryChange.model_validate(result)
                if change not in changes:
                    changes.append(change)
        if changes:
            regulatory = RegulatoryReview(changes=changes)
    checks = refresh_consistency_checks(checks, fragments)
    bank_appeals = regulatory is None and (overview["normative_profile"] == "bank_appeals" or any(
        _APPEALS_TITLE.match(fragment.text) for fragment in fragments[:3]
    ))
    findings = [_check_rule(rule, fragments) for rule in _RULES] if bank_appeals else []
    totals = Counter(finding.status for finding in findings)
    review_totals = Counter(check.status for check in checks)
    selection, norm_reviews = review_auto_selected_norms(fragments, use_model=ai_client.ai_gotov())
    return DocumentReport(
        document_id=doc["id"],
        document_name=doc["original_name"],
        checked_at=db.sejchas_utc(),
        normative_basis_verified_on="2026-12-04" if bank_appeals or any(r.source_url for r in references) else None,
        scope=_REGULATORY_SCOPE if regulatory else _GENERAL_SCOPE + (_BANK_APPEALS_SCOPE if bank_appeals else ""),
        model=AI_MODEL,
        extracted_fragments=len(fragments),
        summary={status: totals[status] for status in get_args(AnalysisStatus)},
        findings=findings,
        document_type=overview["document_type"],
        topic=overview["topic"],
        document_summary=overview["summary"],
        review_summary={status: review_totals[status] for status in get_args(ReviewStatus)},
        document_checks=checks,
        dates=dates,
        legal_references=references,
        regulatory_review=regulatory,
        local_checks_version=RULESET_VERSION,
        auto_norm_selection=selection,
        norm_reviews=norm_reviews,
    )


def enrich_saved_report(doc: dict, report: DocumentReport) -> DocumentReport:
    candidate = any(ref.number == "191-ФЗ" for ref in report.legal_references)
    historical_candidate = not report.findings and (
        candidate or "федеральный закон" in (report.document_type or "").casefold()
    )
    refresh_consistency = report.local_checks_version < RULESET_VERSION
    if not (refresh_consistency or historical_candidate or matching_editions(report.legal_references)):
        return report
    try:
        fragments = _extract_fragments(doc)
        regulatory = verified_review(fragments)
    except (OSError, ValueError):
        return report
    if regulatory:
        report.regulatory_review = regulatory
        _, _, checks = inspect_facts(fragments)
        report.document_checks = checks + [
            check for check in report.document_checks if check.reference_document_id or check.rule_id
        ]
        report.scope = _REGULATORY_SCOPE
    for check in compare_known_editions(fragments, report.legal_references):
        if check not in report.document_checks:
            report.document_checks.append(check)
    if refresh_consistency:
        report.document_checks = refresh_consistency_checks(report.document_checks, fragments)
        report.local_checks_version = RULESET_VERSION
    update_review_summary(report)
    return report


def update_review_summary(report: DocumentReport) -> None:
    totals = Counter(check.status for check in report.document_checks)
    report.review_summary = {status: totals[status] for status in get_args(ReviewStatus)}


def compare_documents(doc: dict, source: dict) -> list[DocumentCheck]:
    fragments = _extract_fragments(doc)
    passages = [fragment.text for fragment in _extract_fragments(source)]
    return [
        check.model_copy(update={
            "reference_document_id": source["id"],
            "explanation": f"Эталонный файл «{source['original_name']}». {check.explanation}",
        })
        for check in compare_passages(fragments, passages, whole_passages=True)
    ]


def analyze_document(doc_id: str) -> None:
    with _analysis_slot:
        doc = db.claim_analysis(doc_id)
        if doc is None:
            return
        try:
            report = _build_report(doc).model_dump_json()
        except (DocumentAnalysisError, ai_client.GigaChatError) as error:
            db.finish_analysis(doc_id, error=str(error))
            return
        except Exception as error:
            logger.warning("Не удалось обработать документ %s (%s)", doc_id, type(error).__name__)
            db.finish_analysis(doc_id, error="Не удалось прочитать документ или сформировать отчёт.")
            return
        db.finish_analysis(doc_id, report=report)
