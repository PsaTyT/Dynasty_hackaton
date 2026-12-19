"""Find payment schedules that need clarification."""

import re

from .schemas import DocumentCheck, DocumentFragment

_WAGE_SOURCE = "https://mintrud.gov.ru/ministry/programms/28"
_MONTHLY = re.compile(r"\b(?:ежемесячно|раз\s+в\s+месяц|каждый\s+месяц|ежемесячн[а-я]*\s+оплат[а-я]*|по итогам каждого месяца)\b")
_PAY = re.compile(r"\b(?:оплат[а-я]*|оплачива[а-я]*|платеж[а-я]*|расчет[а-я]*)\b")
_ACCEPTANCE_ACT = re.compile(r"\bакт[а-я]*\s+(?:(?:сдачи[-\s]*)?приемк[а-я]*|(?:выполненн|оказанн)[а-я]*\s+(?:работ|услуг)[а-я]*)\b")
_ACT_PREREQUISITE = re.compile(r"\b(?:на основании|при наличии|с приложением|после подписания|по (?:подписанному\s+)?акт[а-я]*)\b")
_AFTER_STAGE = re.compile(r"\b(?:по итогам|по окончании|по завершении|после (?:завершения|окончания)|со дня (?:окончания|завершения))\s+(?:каждого\s+)?(?:этап[а-я]*|контракт[а-я]*|договор[а-я]*)\b")
_ACT_CREATION = re.compile(r"\b(?:составл[а-я]*|составит[а-я]*|оформл[а-я]*|оформ[а-я]*|направ[а-я]*|представ[а-я]*|подпис[а-я]*)\b")
_MONTHLY_STAGE = re.compile(
    r"\b(?:этап[а-я]*\s*(?:является|считается|исполнения\s+является|[-–—:=])\s*(?:один\s+)?(?:календарн[а-я]*\s+)?месяц|"
    r"(?:каждый\s+)?(?:календарный\s+)?месяц\s+(?:является|считается)\s+(?:отдельным\s+)?этапом|"
    r"(?:длительность|продолжительность)\s+этапа\s+(?:составляет\s+)?(?:один\s+|1\s+)?месяц)\b"
)
_APPENDIX = re.compile(r"\bприложени[а-я]*\s*(?:№|n|номер)?\s*(\d+)")
_PAYROLL = re.compile(r"\b(?:заработн[а-я]*\s+плат[а-я]*|зарплат[а-я]*|авансов[а-я]*\s+выплат[а-я]*|окончательн[а-я]*\s+расчет[а-я]*\s+за\s+предыдущий\s+месяц)\b")
_DAY = r"(?:0?[1-9]|[12]\d|3[01])(?:-(?:е|го))?"
_PAY_RANGE = re.compile(rf"(?<![\d.]){_DAY}\s*(?:по|до|[-–—])\s*{_DAY}\s+числ[а-я]*\b")
_EARNINGS_PERIOD = re.compile(r"\bза\s+(?:(?:период|дни)\s+)?(?:с\s*)?$")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z])|;\s*")


def inspect_payment_timing(
    fragments: list[DocumentFragment], *, employment: bool,
) -> list[DocumentCheck]:
    texts = [fragment.text.casefold().replace("ё", "е") for fragment in fragments]
    checks = []
    if employment:
        for fragment in fragments:
            for sentence in _SENTENCE.split(fragment.text):
                wording = sentence.casefold().replace("ё", "е")
                ranges = _PAY_RANGE.finditer(wording)
                if not _PAYROLL.search(wording) or not any(
                    not _EARNINGS_PERIOD.search(wording[:match.start()]) for match in ranges
                ):
                    continue
                checks.append(DocumentCheck(
                    category="terms", status="needs_review", title="Даты выплаты зарплаты указаны диапазоном",
                    explanation="Сверьте конкретные дни выплаты в трудовом договоре, коллективном договоре или правилах внутреннего трудового распорядка по статье 136 ТК РФ.",
                    evidence=[fragment], source_url=_WAGE_SOURCE, rule_id="payroll_date_range",
                ))
                break

    if any(_MONTHLY_STAGE.search(text) for text in texts):
        return checks

    monthly_pay, stage_acceptance = [], []
    for fragment, text in zip(fragments, texts, strict=True):
        if not _ACCEPTANCE_ACT.search(text):
            continue
        links = set(_APPENDIX.findall(text))
        if _MONTHLY.search(text) and _PAY.search(text) and _ACT_PREREQUISITE.search(text):
            monthly_pay.append((fragment, links))
        if _AFTER_STAGE.search(text) and _ACT_CREATION.search(text) and not _MONTHLY.search(text):
            stage_acceptance.append((fragment, links))
    for payment, payment_links in monthly_pay:
        for acceptance, acceptance_links in stage_acceptance:
            if payment == acceptance or (payment_links and acceptance_links and not payment_links & acceptance_links):
                continue
            checks.append(DocumentCheck(
                category="terms", status="needs_review", title="Сверить графики оплаты и приёмки",
                explanation=(
                    "Ежемесячная оплата привязана к акту, который оформляется по окончании этапа или договора. "
                    "Проверьте, совпадают ли этапы с расчётными месяцами либо предусмотрены отдельные ежемесячные акты."
                ),
                evidence=[payment, acceptance], rule_id="payment_acceptance_schedule",
            ))
            break
    return checks
