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

from . import ai_client, db
from .config import AI_MODEL, UPLOAD_DIR
from .document_facts import inspect_facts
from .legacy_word import read_legacy_word
from .schemas import AnalysisStatus, DocumentCheck, DocumentFragment, DocumentReport, RequirementFinding, ReviewStatus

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

    @property
    def reference(self) -> str:
        return f"Часть {self.part} статьи 30.1 Федерального закона от 02.12.1990 № 395-1"


_RULES = (
    _Rule(
        title="Срок регистрации обращения",
        part=5,
        text=(
            "Кредитная организация регистрирует обращение не позднее рабочего дня после его поступления."
        ),
        search_terms=("регистрац", "регистр", "журнал", "поступ", "присваива", "ближайшего рабочего дня"),
    ),
    _Rule(
        title="Общий срок ответа на обращение",
        part=7,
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
        for number, page in enumerate(reader.pages, 1):
            yield page.extract_text() or "", "page", number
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
        raise DocumentAnalysisError("Текст не найден. Для сканированного PDF нужен файл с текстовым слоем.")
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
    return RequirementFinding(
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
    dates, references, checks = inspect_facts(fragments)
    reviews = [ai_client.inspect_document(window) for window in _review_windows(fragments)]
    overview = reviews[0]
    for review in reviews:
        for result in review["checks"]:
            check = DocumentCheck.model_validate(result)
            if check not in checks:
                checks.append(check)
    bank_appeals = overview["normative_profile"] == "bank_appeals" or any(
        _APPEALS_TITLE.match(fragment.text) for fragment in fragments[:3]
    )
    findings = [_check_rule(rule, fragments) for rule in _RULES] if bank_appeals else []
    totals = Counter(finding.status for finding in findings)
    review_totals = Counter(check.status for check in checks)
    return DocumentReport(
        document_id=doc["id"],
        document_name=doc["original_name"],
        checked_at=db.sejchas_utc(),
        normative_basis_verified_on="2026-12-04" if bank_appeals or any(r.source_url for r in references) else None,
        scope=_GENERAL_SCOPE + (_BANK_APPEALS_SCOPE if bank_appeals else ""),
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
    )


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
