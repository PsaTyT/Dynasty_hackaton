"""Explicitly selected legal requirements for the first source-backed review."""

import logging
import re
from dataclasses import dataclass
from datetime import date

from . import ai_client, db, official_rules
from .consistency_rules import inspect_consistency
from .schemas import DocumentCheck, DocumentFragment, DocumentReport, NormReview, NormSelection, OrganizationalImpact

logger = logging.getLogger(__name__)

_CIVIL_367 = "https://www.consultant.ru/document/cons_doc_LAW_5142/68333544ad06caea9c0aead116d729e8cfa3c8a8/"


@dataclass(frozen=True)
class Norm:
    reference: str
    url: str
    requirement: str
    candidate: re.Pattern
    local_rule: str | None = None
    edition_id: str | None = None
    effective_on: str | None = None
    official: bool = False
    audience: str = ""


NORMS = {
    "gk-367-2": Norm(
        "Пункт 2 статьи 367 ГК РФ", _CIVIL_367,
        "Если поручитель заранее согласился отвечать на изменённых условиях, договор определяет пределы "
        "этого согласия. Проверьте отдельно предел увеличения суммы и предел продления срока, если согласие "
        "охватывает оба изменения. Денежный предел сам по себе не определяет срок продления.",
        re.compile(r"неблагоприятн[а-я]* последств|пролонгац|предел[а-я]*.{0,40}согласия", re.I),
    ),
    "gk-367-3": Norm(
        "Пункт 3 статьи 367 ГК РФ", _CIVIL_367,
        "При переводе долга явно выраженное согласие поручителя должно позволять определить круг новых "
        "должников. Проверьте, названо ли лицо, заданы ли критерии или указана конкретная часть документа "
        "с перечнем. Если приложение упомянуто, но его текста нет, запросите сверку с приложением.",
        re.compile(r"нов[а-я]* должник|перевод[а-я]* долга|круг[а-я]* (?:таких )?лиц", re.I),
        "guarantee_new_debtor",
    ),
    "tk-57-pay": Norm(
        "Статья 57 ТК РФ, условия оплаты труда",
        "https://www.consultant.ru/document/cons_doc_LAW_34683/2debf15d9e8f632d1a9626d60877f94e84c1cb7c/",
        "В трудовом договоре указывают условия оплаты труда, включая размер тарифной ставки или оклада. "
        "Пустое поле суммы в пункте об окладе требует заполнения.",
        re.compile(r"тарифн[а-я]* ставк|оклад", re.I),
        "missing_wage_rate",
    ),
    "tk-136-dates": Norm(
        "Часть 6 статьи 136 ТК РФ",
        "https://www.consultant.ru/document/cons_doc_LAW_34683/a0a891ee650687026ef53d5d1194983419be6793/",
        "Конкретные даты выплаты устанавливаются трудовым договором, коллективным договором или ПВТР. "
        "Если договор приводит диапазоны, проверьте, закреплены ли точные даты в одном из этих документов. "
        "Отсутствие ПВТР в данных не доказывает нарушение.",
        re.compile(r"заработн[а-я]* плат[а-я]*.{0,240}(?:числ[а-я]*|полмесяца|пвтр)", re.I),
        "payroll_date_range",
    ),
    "tk-140-dismissal": Norm(
        "Статья 140 ТК РФ",
        "https://www.consultant.ru/document/cons_doc_LAW_34683/274f022222909efcef192f7615b143e34309164f/",
        "По общему правилу расчёт производится в день увольнения. Если работник в этот день не работал, "
        "платят не позднее дня, следующего за предъявлением требования о расчёте. Обычный зарплатный "
        "график не заменяет срок окончательного расчёта.",
        re.compile(r"увольнен[а-я]*.{0,120}(?:плат[а-я]*|расч[её]т)|(?:расч[её]т|выплат[а-я]*).{0,100}увольнен", re.I),
        "dismissal_pay",
    ),
}

_SEED_PROFILES = {
    "gk-367-2": "guarantee",
    "gk-367-3": "guarantee",
    "tk-57-pay": "employment",
    "tk-136-dates": "employment",
    "tk-140-dismissal": "employment",
}
_CONDITIONAL_NORMS = {"gk-367-2", "gk-367-3", "tk-140-dismissal"}


def register_norm_catalog() -> None:
    db.create_norm_catalog()
    for norm_id, norm in NORMS.items():
        db.register_review_norm({
            "id": norm_id, "profile": _SEED_PROFILES[norm_id], "reference": norm.reference,
            "source_url": norm.url, "requirement": norm.requirement,
            "candidate_pattern": norm.candidate.pattern, "local_rule": norm.local_rule,
            "requires_evidence": norm_id in _CONDITIONAL_NORMS,
        })


def _catalog_entry(row: dict) -> Norm:
    if row["edition_id"]:
        if row["profile"] == official_rules.PROFILE:
            return Norm(
                row["edition_reference"] or row["reference"], row["edition_url"], row["edition_text"],
                re.compile(""), edition_id=row["edition_id"], effective_on=row["effective_on"], official=True,
                audience=row["candidate_pattern"],
            )
        return Norm(
            f"{row['reference']} · редакция по акту «{row['edition_title']}»",
            row["edition_url"], row["edition_text"], re.compile(row["candidate_pattern"], re.I),
            row["local_rule"], row["edition_id"], row["effective_on"],
        )
    return Norm(row["reference"], row["source_url"], row["requirement"],
                re.compile(row["candidate_pattern"], re.I), row["local_rule"])


def review_catalog(as_of: date | None = None) -> dict[str, Norm]:
    return {row["id"]: _catalog_entry(row) for row in db.list_review_norms(as_of=as_of.isoformat() if as_of else None)
            if row["profile"] != official_rules.PROFILE or row["edition_id"]}


def auto_select_norms(fragments: list[DocumentFragment], *, as_of: date | None = None) -> tuple[NormSelection, dict[str, Norm]]:
    comparison_date = as_of or date.today()
    header = " ".join(fragment.text for fragment in fragments[:8]).casefold()
    text = " ".join(fragment.text for fragment in fragments).casefold()
    guarantee = bool(
        re.search(r"\bдоговор\s+поручительств[а-я]*\b", header)
        and all(role in text for role in ("поручител", "кредитор", "должник"))
    )
    employment = bool(
        re.search(r"\bтрудов[а-я]*\s+договор[а-я]*\b", header)
        and all(role in text for role in ("работник", "работодател", "трудов"))
    )
    if guarantee != employment:
        profile = "guarantee" if guarantee else "employment"
    else:
        profile = "bank_account" if official_rules.is_bank_account(fragments) else "unknown"
    rows = db.list_review_norms(as_of=comparison_date.isoformat())
    catalog = {}
    for row in (item for item in rows if item["profile"] == profile):
        norm = _catalog_entry(row)
        if not row["requires_evidence"] or select_evidence(norm, fragments):
            catalog[row["id"]] = norm
    active = sorted((row for row in rows if row["profile"] == official_rules.PROFILE and row["edition_id"]),
                    key=lambda row: row["effective_on"], reverse=True)
    for row in active:
        norm = _catalog_entry(row)
        if select_evidence(norm, fragments):
            catalog[row["id"]] = norm
    return NormSelection(profile=profile, norm_ids=list(catalog), as_of=comparison_date), catalog


def review_auto_selected_norms(
    fragments: list[DocumentFragment], *, use_model: bool,
    reuse: list[NormReview] | None = None, as_of: date | None = None,
) -> tuple[NormSelection, list[NormReview]]:
    selection, catalog = auto_select_norms(fragments, as_of=as_of)
    saved = {item.norm_id: item for item in reuse or []}
    reviews = []
    for norm_id, norm in catalog.items():
        previous = saved.get(norm_id)
        if previous and (previous.reference, previous.source_url, previous.requirement, previous.edition_id) == (
            norm.reference, norm.url, norm.requirement, norm.edition_id,
        ):
            reviews.append(previous)
            continue
        try:
            review, = review_norms(
                fragments, [norm_id], use_model=use_model and not norm.official and norm.url.startswith("https://"),
                catalog=catalog,
            )
        except ai_client.GigaChatError:
            logger.warning("GigaChat недоступен для нормы %s. Выполнена локальная сверка.", norm_id)
            use_model = False
            review, = review_norms(fragments, [norm_id], catalog=catalog)
        reviews.append(review)
    return selection, reviews


def select_evidence(norm: Norm, fragments: list[DocumentFragment]) -> list[DocumentFragment]:
    if norm.official:
        return official_rules.matching_fragments(norm.requirement, fragments, norm.audience)
    return [fragment for fragment in fragments if norm.candidate.search(fragment.text)][:8]


def official_explanation(requirement: str) -> str:
    topic = official_rules.topic_for(requirement)
    return topic.action if topic else (
        "Найден относящийся к норме фрагмент. Сверьте условия и исключения по официальному источнику. "
        "Текст нормы: " + requirement
    )


def review_norms(
    fragments: list[DocumentFragment], norm_ids: list[str], *,
    use_model: bool = False, full_model_context: bool = False, catalog: dict[str, Norm] | None = None,
) -> list[NormReview]:
    definitions = NORMS if catalog is None else catalog
    unknown = set(norm_ids) - definitions.keys()
    if unknown:
        raise ValueError("Неизвестные идентификаторы норм: " + ", ".join(sorted(unknown)))
    checks = inspect_consistency(fragments)
    results = []
    for norm_id in dict.fromkeys(norm_ids):
        norm = definitions[norm_id]
        detected = [
            check for check in checks if not norm.edition_id and norm.local_rule and check.rule_id == norm.local_rule
        ]
        evidence = list({(item.location_kind, item.page_or_para, item.text): item
                         for check in detected for item in check.evidence}.values())
        candidates = evidence or select_evidence(norm, fragments)
        status = "insufficient_data"
        explanation = "Для вывода по этой норме нужно сверить условие и относящиеся к нему приложения."
        method = "local"
        if norm.official and candidates:
            status = "needs_review"
            explanation = official_explanation(norm.requirement)
        elif detected:
            status = "must_change" if norm_id in {"tk-57-pay", "tk-140-dismissal"} else "needs_review"
            explanation = " ".join(dict.fromkeys(check.explanation for check in detected))
        elif not norm.edition_id and norm_id == "gk-367-2" and any("пролонгац" in fragment.text.casefold() for fragment in candidates):
            status = "needs_review"
            explanation = (
                "Согласие охватывает продление срока. Сверьте, задан ли предельный период продления "
                "в договоре или в приложении. Указанный предел суммы отвечает на отдельный вопрос."
            )
        elif not norm.edition_id and norm_id == "gk-367-3" and any(
            re.search(r"\b(?:приложени[а-я]*|перечн[а-я]*)\s*(?:№|N)\s*\d+", f.text, re.I) for f in candidates
        ):
            status = "needs_review"
            explanation = "Есть ссылка на перечень или приложение. Для вывода о круге лиц нужен его текст."
        model_fragments = fragments if full_model_context and not norm.official else candidates
        if norm.official:
            model_fragments = [fragment for fragment in model_fragments if fragment.location_kind == "paragraph"]
        if use_model and model_fragments:
            assessed = ai_client.analyze_requirement(
                f"{norm.reference}. {norm.requirement}",
                [fragment.model_dump() for fragment in model_fragments],
            )
            if assessed["matches"] and assessed["status"] != "insufficient_data":
                method = "gigachat"
                model_evidence = [DocumentFragment.model_validate(fragment) for fragment in assessed["matches"]]
                if status != "insufficient_data" and assessed["status"] != status:
                    status = "needs_review"
                    explanation += f" Вывод модели отличается: {assessed['explanation']}"
                else:
                    status = assessed["status"]
                    explanation = assessed["explanation"]
                    candidates = model_evidence
        results.append(NormReview(
            norm_id=norm_id, reference=norm.reference, source_url=norm.url, requirement=norm.requirement,
            status=status, explanation=explanation, evidence=candidates, method=method,
            edition_id=norm.edition_id, effective_on=norm.effective_on,
        ))
    return results


def visible_norm_checks(report: DocumentReport) -> DocumentReport:
    """Project the selected source checks into the current report format."""
    if not report.norm_reviews:
        return report
    statuses = {"compliant": "match", "must_change": "inconsistency",
                "needs_review": "needs_review", "insufficient_data": "needs_review"}
    covered_rules = {NORMS[result.norm_id].local_rule for result in report.norm_reviews
                     if result.norm_id in NORMS and result.status in statuses}
    checks = [item for item in report.document_checks if not item.rule_id or item.rule_id not in covered_rules]
    links = db.edition_source_links([item.edition_id for item in report.norm_reviews if item.edition_id])
    for result in report.norm_reviews:
        if result.status not in statuses:
            continue
        url = links.get((result.edition_id, result.norm_id), result.source_url)
        explanation = result.explanation
        if result.edition_id and result.requirement and result.requirement not in explanation:
            words = result.requirement.split()
            if len(words) > 22:
                words = words[:22] + ["…"]
            explanation += " Фрагмент нормы — «" + " ".join(words) + "»."
        checks.append(DocumentCheck(
            category="terms", status=statuses[result.status], title=result.reference,
            explanation=explanation, source_url=url, evidence=result.evidence,
            impact=_official_impact(result),
        ))
    totals = {status: sum(check.status == status for check in checks)
              for status in ("match", "needs_review", "inconsistency")}
    return report.model_copy(update={"document_checks": checks, "review_summary": totals})


def _official_impact(result: NormReview) -> OrganizationalImpact | None:
    if not result.norm_id.startswith("act-") or result.status == "compliant":
        return None
    topic = official_rules.topic_for(result.requirement)
    if topic:
        return OrganizationalImpact(
            areas=[topic.area],
            consequences="Если процесс не охватывает новое требование, сведения или результаты проверки могут оказаться неполными.",
        )
    return None
