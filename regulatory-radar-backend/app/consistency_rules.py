"""Evidence-based checks shared by new analyses and saved reports."""

import re
from collections import defaultdict
from dataclasses import dataclass

from .document_fields import duplicates_financial_field, inspect_document_fields
from .payment_timing import inspect_payment_timing
from .schemas import DocumentCheck, DocumentFragment

RULESET_VERSION = 4
_DISMISSAL_SOURCE = "https://git22.rostrud.gov.ru/upload/iblock/4e3/prikaz-rostruda-ot-11.11.2022-_-253.pdf#page=376"
_RECIPIENTS = {
    "заказчику": "заказчик", "исполнителю": "исполнитель", "подрядчику": "подрядчик",
    "поставщику": "поставщик", "покупателю": "покупатель", "продавцу": "продавец",
    "работодателю": "работодатель", "работнику": "работник", "арендатору": "арендатор",
    "арендодателю": "арендодатель", "кредитору": "кредитор", "должнику": "должник",
    "поручителю": "поручитель", "агенту": "агент", "принципалу": "принципал",
    "заявителю": "заявитель", "получателю": "получатель",
}
_ACTORS = "|".join(_RECIPIENTS.values())
_CLAUSE_START = re.compile(r"^(\d+(?:\.\d+)*)(?:\.)?\s+")
_CLAUSE_BREAK = re.compile(r"(?<=\s)(?=\d+(?:\.\d+)+\.\s+[а-я])")
_ACTOR = re.compile(rf"^({_ACTORS})\b")
_DATIVE_ACTOR = re.compile(r"\b(" + "|".join(_RECIPIENTS) + r")\b")
_TRANSFER = re.compile(r"\b(?:предостав|представ|направ|переда|сда|отправ)[а-я]+\b")
_DELIVERABLE = re.compile(
    r"\b(отчет|уведомлени|заявк|акт|протокол|счет|накладн)[а-я]*"
    r"(?P<subject>\s+(?:о|об|по)\s+(?:(?:[а-я]+\s+){0,3}[а-я]+))?"
)
_APPENDIX = re.compile(r"\bприложени[а-я]*\s*(?:№|n|no\.?|номер)?\s*(\d+)")
_DELIVERY_VARIANT = re.compile(
    r"\b(?:если|в случае|при наличии|при наступлении|по запросу|по требованию|"
    r"копи[а-я]*|проект[а-я]*|подписанн[а-я]*|утвержденн[а-я]*)\b"
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z])|;\s*")
_VEHICLES = {
    "пассажирский автобус": r"(?:микро)?автобус[а-я]*",
    "самосвал": r"самосвал[а-я]*",
    "грузовой автомобиль": r"грузовик[а-я]*|грузов[а-я]+\s+автомобил[а-я]*",
    "легковой автомобиль": r"легков[а-я]+\s+автомобил[а-я]*",
    "троллейбус": r"троллейбус[а-я]*",
    "трамвай": r"трамва[йяюеи][а-я]*",
    "погрузчик": r"погрузчик[а-я]*",
    "экскаватор": r"экскаватор[а-я]*",
    "трактор": r"трактор[а-я]*",
}
_VEHICLE = re.compile(r"\b(?:" + "|".join(f"({pattern})" for pattern in _VEHICLES.values()) + r")\b")
_DRIVER_POSITION = re.compile(
    r"\b(?:в должности|на должность|по профессии|трудовая функция\s*[:—-]|"
    r"принят[а]?\s+на работу|принимается на работу)\s*(?:водител|машинист|оператор)[а-я]*"
)
_VEHICLE_DUTY = re.compile(
    r"\b(?:постановк[а-я]*|поставить|ставить|парков[а-я]*|вожд[а-я]*|управля[а-я]*|"
    r"управлени[а-я]*|эксплуатир[а-я]*)\s+(?:(?:[а-я]+)\s+){0,2}$"
)
_PROHIBITION = re.compile(r"\b(?:запрещ[а-я]*|нельзя|не (?:должен|вправе|разрешено))\b")
_EMPLOYMENT = re.compile(r"\bтрудов[а-я]*\s+договор[а-я]*\b")
_DISMISSAL = re.compile(r"\b(?:увольнен[а-я]*|(?:прекращени|расторжени)[а-я]*\s+трудов[а-я]*\s+договор[а-я]*)\b")
_PAYMENT = re.compile(r"\b(?:заработн[а-я]*\s+плат[а-я]*|зарплат[а-я]*|расчет[а-я]*|выплат[а-я]*|выплач[а-я]*|причитающ[а-я]*\s+сумм[а-я]*)\b")
_REGULAR_PAYROLL = re.compile(
    r"\b(?:по (?:общему|обычному|тому же|установленному) "
    r"графику|в (?:ближайш[а-я]*|очередн[а-я]*|установленн[а-я]*|обычн[а-я]*) "
    r"(?:день|дат[ау]|срок[аи]?) (?:выплаты|выдачи|перечисления) (?:заработной платы|зарплаты)|"
    r"в сроки выплаты (?:заработной платы|зарплаты))\b"
)
_SAME_PAY_RULES = re.compile(r"\bпо (?:таким же|тем же|общим|обычным) правилам\b")
_PAYROLL_CONTEXT = re.compile(
    r"\b(?:два раза в месяц|каждые полмесяца|(?:с\s+)?\d{1,2}\s+(?:по\s+\d{1,2}\s+)?числа|"
    r"зарплатн[а-я]*\s+график[а-я]*|срок[аи]?\s+выплаты\s+(?:заработной платы|зарплаты))\b"
)
_LATER_PAYMENT = re.compile(
    r"\b(?:(?:в течение|спустя)\s+(?:[1-9]\d*|одного|первых|двух|трех|четырех|пяти|семи|десяти|пятнадцати)"
    r"\s+(?:(?:рабочих|календарных)\s+)?(?:дня|дней|суток)|"
    r"(?:на\s+)?следующ[а-я]*\s+(?:(?:рабоч[а-я]*|календарн[а-я]*)\s+)?д(?:ень|ня)|"
    r"не позднее\s+\d+\s+(?:(?:рабочих|календарных)\s+)?(?:дня|дней))\s*"
    r"(?:с момента|со дня|с даты|после)\s+(?:увольнения|прекращения|расторжения)\b"
)
_SAME_DAY = re.compile(r"\bв (?:тот же )?день\s+(?:увольнения|прекращения|расторжения)\b")


def _normalize(text: str) -> str:
    return text.casefold().replace("ё", "е")


@dataclass(frozen=True)
class _Delivery:
    actor: str
    recipient: str
    kind: str
    subject: str
    appendix: str | None
    evidence: DocumentFragment
    conditional: bool


def _deliveries(fragments: list[DocumentFragment]) -> list[_Delivery]:
    deliveries = []
    section_actor = None
    section_prefix = None
    for fragment in fragments:
        for row in _CLAUSE_BREAK.split(_normalize(fragment.text)):
            numbered = _CLAUSE_START.match(row)
            number = numbered[1] if numbered else None
            body = row[numbered.end():] if numbered else row
            if section_prefix and number and not number.startswith(section_prefix + "."):
                section_actor, section_prefix = None, None
            explicit = _ACTOR.match(body)
            if explicit and re.fullmatch(rf"{explicit[1]}\s+(?:обязан[аы]?|обязуется|должен|должна)\s*:", body):
                section_actor, section_prefix = explicit[1], number
                continue
            actor = explicit[1] if explicit else section_actor
            verb = _TRANSFER.search(body, explicit.end() if explicit else 0)
            if not actor or not verb or (explicit and verb.start() - explicit.end() > 55):
                continue
            action = re.split(r"[.;]", body[verb.end():], maxsplit=1)[0]
            recipients = {_RECIPIENTS[match[1]] for match in _DATIVE_ACTOR.finditer(action)}
            deliverable = _DELIVERABLE.search(action)
            if len(recipients) != 1 or not deliverable:
                continue
            appendix = _APPENDIX.search(action)
            subject = re.split(
                r"\s+(?:согласно|в соответствии|по приложению|не позднее|в течение)\b",
                deliverable["subject"] or "",
            )[0]
            recipient_in_subject = _DATIVE_ACTOR.search(subject)
            if recipient_in_subject:
                subject = subject[:recipient_in_subject.start()]
            deliveries.append(_Delivery(
                actor, next(iter(recipients)), deliverable[1], subject.strip(),
                appendix[1] if appendix else None, fragment, bool(_DELIVERY_VARIANT.search(body)),
            ))
    return deliveries


def _check_recipients(fragments: list[DocumentFragment]) -> list[DocumentCheck]:
    groups = defaultdict(list)
    for delivery in _deliveries(fragments):
        if delivery.appendix is None and not delivery.subject:
            continue
        key = (delivery.actor, delivery.kind, delivery.appendix, delivery.subject)
        groups[key].append(delivery)

    checks = []
    for group in groups.values():
        self_deliveries = [delivery for delivery in group if delivery.actor == delivery.recipient]
        other_recipients = {delivery.recipient for delivery in group if delivery.actor != delivery.recipient}
        if len(other_recipients) > 1 and not self_deliveries:
            independent = {delivery.recipient: delivery for delivery in group if not delivery.conditional}
            if len(independent) == 2:
                first, second = independent.values()
                if first.evidence != second.evidence:
                    checks.append(DocumentCheck(
                        category="terms", status="needs_review", title="Разные получатели одного документа",
                        explanation=(
                            f"Для стороны «{first.actor}» указаны два получателя одного документа: "
                            f"«{first.recipient}» и «{second.recipient}». Проверьте, предусмотрена ли отправка обоим."
                        ),
                        evidence=[second.evidence, first.evidence], rule_id="delivery_recipient",
                    ))
        if len(other_recipients) != 1 or not self_deliveries:
            continue
        recipient = next(iter(other_recipients))
        correct = next(delivery for delivery in group if delivery.recipient == recipient)
        for delivery in self_deliveries:
            if delivery.evidence == correct.evidence:
                continue
            checks.append(DocumentCheck(
                category="terms", status="inconsistency", title="Разные получатели одного документа",
                explanation=(
                    f"Один фрагмент указывает получателя «{recipient}». В другом "
                    f"обязанная сторона «{delivery.actor}» указана получателем того же документа."
                ),
                evidence=[delivery.evidence, correct.evidence], rule_id="delivery_recipient",
            ))
    return checks


def _vehicle_kinds(text: str) -> set[str]:
    labels = tuple(_VEHICLES)
    return {labels[match.lastindex - 1] for match in _VEHICLE.finditer(text)}


def _check_vehicle_duties(fragments: list[DocumentFragment]) -> list[DocumentCheck]:
    declared = {}
    for fragment in fragments:
        text = _normalize(fragment.text)
        for position in _DRIVER_POSITION.finditer(text):
            context = re.split(r"[.;]", text[position.end():], maxsplit=1)[0]
            for vehicle in _vehicle_kinds(" ".join(context.split()[:5])):
                declared[vehicle] = fragment
    if len(declared) != 1:
        return []
    expected, evidence = next(iter(declared.items()))
    compatible = {expected}
    if expected in {"самосвал", "грузовой автомобиль"}:
        compatible.update({"самосвал", "грузовой автомобиль"})
    labels = tuple(_VEHICLES)
    checks = []
    for fragment in fragments:
        if fragment == evidence:
            continue
        text = _normalize(fragment.text)
        for match in _VEHICLE.finditer(text):
            actual = labels[match.lastindex - 1]
            context = re.split(r"[.;]", text[max(0, match.start() - 90):match.start()])[-1]
            if actual in compatible or not _VEHICLE_DUTY.search(context) or _PROHIBITION.search(context):
                continue
            checks.append(DocumentCheck(
                category="terms", status="inconsistency", title="В обязанностях указан другой вид транспорта",
                explanation=f"Должность относится к виду транспорта «{expected}», а в обязанностях указан «{actual}».",
                evidence=[fragment, evidence], rule_id="vehicle_duty",
            ))
            break
    return checks


def _check_final_pay(fragments: list[DocumentFragment]) -> list[DocumentCheck]:
    document = _normalize(" ".join(fragment.text for fragment in fragments))
    if not (_EMPLOYMENT.search(document) and "работник" in document and "работодател" in document):
        return []
    checks = []
    for index, fragment in enumerate(fragments):
        nearby = _normalize(" ".join(item.text for item in fragments[max(0, index - 1):index + 1]))
        for sentence in _SENTENCE.split(fragment.text):
            text = _normalize(sentence)
            if not (_DISMISSAL.search(text) and _PAYMENT.search(text)):
                continue
            if _SAME_DAY.search(text):
                continue
            same_schedule = _SAME_PAY_RULES.search(text) and _PAYROLL_CONTEXT.search(nearby)
            if not (_REGULAR_PAYROLL.search(text) or _LATER_PAYMENT.search(text) or same_schedule):
                continue
            checks.append(DocumentCheck(
                category="terms", status="inconsistency", title="Срок расчёта при увольнении",
                explanation=(
                    "Условие переносит расчёт при увольнении на обычный зарплатный график или разрешает "
                    "выплатить деньги позднее. По общему правилу статьи 140 ТК РФ расчёт производится "
                    "в день увольнения. Для работника, который в этот день не работал, действует "
                    "отдельный срок с момента предъявления требования о расчёте."
                ),
                evidence=[fragment], source_url=_DISMISSAL_SOURCE, rule_id="dismissal_pay",
            ))
            break
    return checks


def inspect_consistency(fragments: list[DocumentFragment]) -> list[DocumentCheck]:
    document = _normalize(" ".join(fragment.text for fragment in fragments))
    employment = bool(_EMPLOYMENT.search(document) and "работник" in document and "работодател" in document)
    return (
        _check_recipients(fragments) + _check_vehicle_duties(fragments)
        + _check_final_pay(fragments) + inspect_document_fields(fragments)
        + inspect_payment_timing(fragments, employment=employment)
    )


def refresh_consistency_checks(
    checks: list[DocumentCheck], fragments: list[DocumentFragment],
) -> list[DocumentCheck]:
    local = inspect_consistency(fragments)
    return [
        check for check in checks if not check.rule_id
        and not any(duplicates_financial_field(check, found) for found in local)
    ] + local
