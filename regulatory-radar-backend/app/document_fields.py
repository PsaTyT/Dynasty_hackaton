"""Find unfilled financial terms and unresolved guarantee alternatives."""

import re

from .schemas import DocumentCheck, DocumentFragment

_PLACEHOLDER = (
    r"(?:_(?:\s*_)+|\.{3,}|…|[—–-]{2,}|«\s*»|"
    r"\[\s*(?:указать|ввести|сумм|цен|ставк|оклад|размер|значен)[^\];]{0,45}\])"
)
_VALUE_PREFIX = (
    r"(?:\s*\([а-я\s-]{1,27}\))?"
    r"(?:[^\d_:;.!?\[«]{0,55}?\b(?:составля[а-я]+|в размере|устанавлива[а-я]+|равн[а-я]+))?"
    r"\s*[:=]?\s*(?:[₽$€]\s*)?"
)
_PRICE_LABEL = (
    r"цен[ауы]\s+(?:(?:настоящего|государственного)\s+){0,2}(?:контракта|договора|соглашения)"
    r"|цена(?=\s*[:=|])"
    r"|(?:общая|договорная|итоговая)\s+(?:цен[ауы]|стоимость)"
    r"|(?:общая\s+)?стоимость\s+(?:(?:всех|выполняемых|оказываемых|поставляемых)\s+)?"
    r"(?:работ|услуг|товаров|поставки)"
)
_INTEREST_LABEL = (
    r"процентн[а-я]*\s+ставк[а-я]*|ставк[а-я]*\s+(?:за\s+пользование|по)\s+"
    r"(?:кредит[а-я]*|займ[а-я]*|овердрафт[а-я]*)"
)
_WAGE_LABEL = r"тарифн[а-я]*\s+ставк[а-я]*|(?:должностн[а-я]*\s+)?оклад[а-я]*"
_INTEREST_PAYMENT = re.compile(
    rf"\bпроцент[а-я]*\s+за пользование\s+[^\d_;.!?]{{1,70}}?\bв размере\s*"
    rf"{_PLACEHOLDER}\s*(?:%|процент[а-я]*)"
)
_FIELD_RULES = (
    ("missing_contract_price", _PRICE_LABEL, "Не заполнена цена договора",
     "В условии о цене оставлено пустое поле суммы. Сверьте итоговую цену с согласованными условиями."),
    ("missing_interest_rate", _INTEREST_LABEL, "Не заполнена процентная ставка",
     "В условии о процентах оставлено пустое поле ставки. Укажите согласованную ставку или порядок её определения."),
    ("missing_wage_rate", _WAGE_LABEL, "Не заполнен оклад или тарифная ставка",
     "В условии об оплате труда оставлено пустое поле размера оклада или тарифной ставки."),
)
_FIELD_PATTERNS = {
    rule_id: re.compile(rf"\b(?:{label})\b{_VALUE_PREFIX}{_PLACEHOLDER}")
    for rule_id, label, _, _ in _FIELD_RULES
}
_TABLE_FIELDS = {
    rule_id: re.compile(rf"\b(?:{label})\b\s*\|\s*(?=\||$)")
    for rule_id, label, _, _ in _FIELD_RULES
}
_DEDUP_LABELS = {
    "missing_contract_price": re.compile(r"\b(?:" + _PRICE_LABEL + r")\b"),
    "missing_interest_rate": re.compile(r"\bпроцентн[а-я]*\s+ставк[а-я]*\b"),
    "missing_wage_rate": re.compile(r"\b(?:" + _WAGE_LABEL + r")\b"),
}
_FULL_HEADING = re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+)?полн[а-я]*\s+поручительств[а-я]*\s*[:.]?$")
_PARTIAL_HEADING = re.compile(r"^(?:\d+(?:\.\d+)*\.?\s+)?частичн[а-я]*\s+поручительств[а-я]*\s*[:.]?$")
_GUARANTEE_SELECTION = re.compile(
    r"\b(?:стороны\s+выбрали|выбран[оа]?|применяется\s+только|договором\s+установлено)\s+"
    r"(?:вариант\s+)?(?:полн[а-я]*|частичн[а-я]*)\s+поручительств[а-я]*\b|"
    r"(?:\bвид поручительства\s*:\s*|[☑✓]\s*)(?:полное|частичное)(?:\s+поручительство)?\b"
)
_FULL_SCOPE = re.compile(
    r"\bпоручител[а-я]*\s+(?:[^.;]{0,65}?\s+)?(?:полностью\s+отвеча[а-я]*|"
    r"несет\s+полн[а-я]*\s+ответственност[а-я]*|"
    r"(?:отвеча|несет\s+ответственност)[а-я]*\s+[^.;]{0,30}?"
    r"(?:в полном объеме|без ограничени[йя]|в том же объеме))\b"
)
_PARTIAL_SCOPE = re.compile(
    r"\b(?:поручител[а-я]*\s+[^.;]{0,125}?(?:в размере,?\s+не превышающ[а-я]*|"
    rf"в пределах\s+(?:сумм[а-я]*|\d+|{_PLACEHOLDER})|не более\s+(?:\d+|{_PLACEHOLDER})|"
    r"лишь\s+в части|только\s+в части)|"
    r"ответственност[а-я]*\s+поручител[а-я]*\s+ограничен[а-я]*)\b"
)
_PARTY_TAG = re.compile(r"\bпоручител[а-я]*\s+(?:№\s*)?(\d+)\b")
_CONDITIONAL = re.compile(r"\b(?:если\s+выбран[а-я]*|в случае\s+выбора|для\s+варианта)\b")
_DEBT_TRANSFER_SOURCE = "https://www.consultant.ru/document/cons_doc_LAW_5142/68333544ad06caea9c0aead116d729e8cfa3c8a8/"
_BROAD_NEW_DEBTOR = re.compile(
    r"\b(?:люб[а-я]*|всяк[а-я]*|кажд[а-я]*)\s+(?:нов[а-я]*\s+)?должник[а-я]*\b|"
    r"\b(?:люб[а-я]*|всяк[а-я]*)\s+(?:(?:друг[а-я]*|треть[а-я]*)\s+)?лиц[а-я]*\b|"
    r"\bнезависимо\s+от\s+личности\s+нового\s+должника\b"
)
_DEBT_TRANSFER = re.compile(r"\b(?:нов[а-я]*\s+должник[а-я]*|перевод[а-я]*\s+долг[а-я]*|замен[а-я]*\s+должник[а-я]*|замен[а-я]*\s+первоначальн[а-я]*\s+должник[а-я]*)\b")
_CONSENT = re.compile(r"\b(?:соглас(?:ие|ен|на|ны)|обязу[а-я]*|продолжа[а-я]*\s+отвечать|сохраня[а-я]*\s+силу)\b")
_DENIAL = re.compile(r"\b(?:не\s+соглас[а-я]*|не\s+дает\s+согласия|согласие\s+не\s+дано|не\s+обязу[а-я]*)\b")
_IDENTIFIED_GROUP = re.compile(
    r"\b(?:из числа|входящ[а-я]*\s+в\s+(?:группу|перечень|состав)|"
    r"соответствующ[а-я]*\s+(?:критериям|условиям|требованиям)|"
    r"указанн[а-я]*\s+в\s+(?:приложении|перечне|пункте|п\.))\s+\S"
)
_GROUP_DEFINITION = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+)?(?:круг\s+(?:таких\s+)?лиц|"
    r"новыми\s+должниками|критерии\s+(?:выбора\s+)?новых\s+должников)"
    r"\s+(?:определя[а-я]*|явля[а-я]*|указан[а-я]*|призна[а-я]*)\b"
)


def _normalize(text: str) -> str:
    return text.casefold().replace("ё", "е")


def _financial_fields(fragments: list[DocumentFragment]) -> list[DocumentCheck]:
    checks = []
    for fragment in fragments:
        normalized = _normalize(fragment.text)
        for rule_id, _, title, explanation in _FIELD_RULES:
            matched = _FIELD_PATTERNS[rule_id].search(normalized)
            if rule_id == "missing_interest_rate" and not matched:
                matched = _INTEREST_PAYMENT.search(normalized)
            if not matched and fragment.location_kind == "table":
                matched = _TABLE_FIELDS[rule_id].search(normalized)
            if matched:
                checks.append(DocumentCheck(
                    category="missing_field", status="needs_review", title=title,
                    explanation=explanation, evidence=[fragment], rule_id=rule_id,
                ))
    return checks


def _guarantee_scope(fragments: list[DocumentFragment]) -> list[DocumentCheck]:
    texts = [_normalize(fragment.text) for fragment in fragments]
    if any(_GUARANTEE_SELECTION.search(text) for text in texts):
        return []

    full_clauses = []
    limited_clauses = []
    full_heading = None
    partial_heading = None
    for index, text in enumerate(texts):
        if _FULL_HEADING.fullmatch(text):
            full_heading = index
        if _PARTIAL_HEADING.fullmatch(text):
            partial_heading = index
        for clause in re.split(r"(?<=[.!?;])\s+(?=[а-я]|\d+\.)", text):
            full, limited = _FULL_SCOPE.search(clause), _PARTIAL_SCOPE.search(clause)
            if (full and limited) or _CONDITIONAL.search(clause):
                continue
            party = _PARTY_TAG.search(clause)
            tag = party[1] if party else None
            if full:
                full_clauses.append((index, tag))
            if limited:
                limited_clauses.append((index, tag))

    for limited, tag in limited_clauses:
        for full, candidate_tag in full_clauses:
            if tag != candidate_tag or abs(limited - full) > 30:
                continue
            locations = {full, limited}
            if full_heading is not None and partial_heading is not None:
                locations.update({full_heading, partial_heading})
            evidence = [fragments[index] for index in sorted(locations)]
            return [DocumentCheck(
                category="terms", status="needs_review", title="Неясен объём поручительства",
                explanation=(
                    "В документе есть условие о полной ответственности и условие об ограниченной. "
                    "Уточните, какой вариант применяется и какой лимит действует."
                ),
                evidence=evidence, rule_id="guarantee_scope",
            )]
    return []


def inspect_document_fields(fragments: list[DocumentFragment]) -> list[DocumentCheck]:
    return _financial_fields(fragments) + _guarantee_scope(fragments) + _debtor_transfer(fragments)


def _debtor_transfer(fragments: list[DocumentFragment]) -> list[DocumentCheck]:
    texts = [_normalize(fragment.text) for fragment in fragments]
    if not any(re.search(r"\bпоручител[а-я]*\b", text) for text in texts):
        return []
    checks = []
    for index, (fragment, text) in enumerate(zip(fragments, texts, strict=True)):
        for clause in re.split(r"(?<=[;.!?])\s+(?=[а-я])", text):
            broad = _BROAD_NEW_DEBTOR.search(clause)
            if not (broad and _DEBT_TRANSFER.search(clause) and _CONSENT.search(clause)) or _DENIAL.search(clause):
                continue
            if _IDENTIFIED_GROUP.search(clause[broad.end():]) or any(
                _GROUP_DEFINITION.search(neighbor) for neighbor in texts[max(0, index - 1):index + 2]
            ):
                continue
            checks.append(DocumentCheck(
                category="terms", status="needs_review", title="Уточнить круг новых должников",
                explanation=(
                    "Согласие поручителя сформулировано для любого нового должника. "
                    "Проверьте, определён ли в договоре или приложении круг лиц, на которых "
                    "распространяется согласие при переводе долга (п. 3 ст. 367 ГК РФ)."
                ),
                evidence=[fragment], source_url=_DEBT_TRANSFER_SOURCE, rule_id="guarantee_new_debtor",
            ))
            break
    return checks


def duplicates_financial_field(previous: DocumentCheck, local: DocumentCheck) -> bool:
    label = _DEDUP_LABELS.get(local.rule_id or "")
    if not label or previous.category != "missing_field" or previous.status != "needs_review":
        return False
    if previous.source_url or previous.reference_document_id or not previous.evidence:
        return False
    def location(item: DocumentFragment):
        return item.source, item.location_kind, item.page_or_para, item.clause

    local_locations = {location(item) for item in local.evidence}
    return bool(label.search(_normalize(previous.title))) and all(
        location(item) in local_locations for item in previous.evidence
    )
