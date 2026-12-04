import re
from datetime import date

from .schemas import DateMention, DocumentCheck, DocumentFragment, LegalReference

_MONTHS = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)
_DATE_BODY = (
    r"\d{1,2}[./-]\d{1,2}[./-]\d{4}"
    rf"|[«\"“]?\d{{1,2}}[»\"”]?\s+(?:{'|'.join(_MONTHS)})\s+\d{{4}}"
)
_DATE = re.compile(rf"(?<!\d)(?:{_DATE_BODY})(?!\d)", re.IGNORECASE)
_DATE_RANGE = re.compile(
    rf"\bс\s+({_DATE_BODY})(?:\s+г(?:ода|\.))?\s+(?:по|до)\s+({_DATE_BODY})(?!\d)",
    re.IGNORECASE,
)
_ACT_NUMBER = re.compile(r"(?<![\w-])(\d{1,5})\s*[-‑–—]\s*(ФКЗ|ФЗ)\b", re.IGNORECASE)
_DATE_TO_NUMBER = re.compile(r"\s*(?:года|г\.)?\s*(?:№|N|No\.?|N°)?\s*", re.IGNORECASE)
_NUMBER_TO_DATE = re.compile(r"\s+от\s+", re.IGNORECASE)

# Signing dates and official references. This list does not track amendments.
_OFFICIAL_DATES = {
    ("17-ФЗ", 1996): (
        date(1996, 2, 3),
        "https://www.cbr.ru/queries/xsltblock/file/117713/0/2301#page=34",
    ),
    ("44-ФЗ", 2013): (
        date(2013, 4, 5),
        "https://www.nalog.gov.ru/rn77/about_fts/docs/4632003/",
    ),
    ("115-ФЗ", 2001): (
        date(2001, 8, 7),
        "https://to06.minjust.gov.ru/uploaded/files/"
        "federalnyij-zakon-ot-7-avgusta-2001-g-n-115-fz-o-protivodejstvii-legalizatsii-otm.pdf",
    ),
    ("191-ФЗ", 2016): (
        date(2016, 6, 23),
        "https://www.fedsfm.ru/content/files/documents/2017/otchet_final.pdf#page=10",
    ),
    ("218-ФЗ", 2004): (
        date(2004, 12, 30),
        "https://www.cbr.ru/press/pr/?file=060403_0957541.htm",
    ),
    ("220-ФЗ", 2015): (
        date(2015, 7, 13),
        "https://rostransnadzor.gov.ru/storage/files/%D0%9B%D0%B8%D1%86%D0%B5%D0%BD%D0%B7%D0%B8%D0%BE%D"
        "0%BD%D0%BD%D0%BE-%D1%80%D0%B0%D0%B7%D1%80%D0%B5%D1%88%D0%B8%D1%82%D0%B5%D0%BB%D1%8C%D0%BD%D0%B"
        "0%D1%8F%20%D0%B4%D0%B5%D1%8F%D1%82%D0%B5%D0%BB%D1%8C%D0%BD%D0%BE%D1%81%D1%82%D1%8C/2026/%D0%9D"
        "%D0%BE%D1%80%D0%BC%D0%B0%D1%82%D0%B8%D0%B2%D0%BD%D1%8B%D0%B5%20%D0%B4%D0%BE%D0%BA%D1%83%D0%BC%"
        "D0%B5%D0%BD%D1%82%D1%8B/%D0%A4%D0%B5%D0%B4%D0%B5%D1%80%D0%B0%D0%BB%D1%8C%D0%BD%D1%8B%D0%B9%20%"
        "D0%B7%D0%B0%D0%BA%D0%BE%D0%BD%20%D0%BE%D1%82%2013%20%D0%B8%D1%8E%D0%BB%D1%8F%202015%20%D0%B3%2"
        "0N%20220%20%D0%A4%D0%97%20%D0%9E%D0%B1%20%D0%BE%D1%80%D0%B3%D0%B0%D0%BD%D0%B8%D0%B7%D0%B0%D1%8"
        "6%D0%B8%D0%B8%20%D1%80%D0%B5%D0%B3%D1%83%D0%BB%D1%8F%D1%80%D0%BD%D1%8B%D1%85%20%D0%BF%D0%B5%D1"
        "%80%D0%B5%D0%B2%D0%BE%D0%B7%D0%BE%D0%BA.pdf#page=1",
    ),
    ("442-ФЗ", 2023): (
        date(2023, 8, 4),
        "https://www.cbr.ru/explan/442-fz/",
    ),
}


def _parse_date(text: str) -> date | None:
    pieces = text.casefold().split()
    if len(pieces) == 3:
        day, month, year = pieces
        day = day.strip('«»"“”')
        month = _MONTHS.index(month) + 1
    else:
        day, month, year = re.split(r"[./-]", text)
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def confirm_calendar_match(quoted_dates: list[str], fragments: list[str]) -> bool:
    if len(quoted_dates) != 2 or len(fragments) != 2:
        return False
    values = []
    for quoted, text in zip(quoted_dates, fragments, strict=True):
        if quoted not in text or _DATE.fullmatch(quoted) is None:
            return False
        values.append(_parse_date(quoted))
    return values[0] is not None and values[0] == values[1]


def _check_references(
    fragment: DocumentFragment, date_hits: list[re.Match], previous: DocumentFragment | None,
) -> list[LegalReference]:
    references = []
    for number in _ACT_NUMBER.finditer(fragment.text):
        candidates = [
            hit for hit in date_hits
            if hit.end() <= number.start() and _DATE_TO_NUMBER.fullmatch(fragment.text[hit.end():number.start()])
        ]
        stated = _parse_date(candidates[-1][0]) if candidates else None
        if stated is None:
            after = _NUMBER_TO_DATE.match(fragment.text, number.end())
            following = _DATE.match(fragment.text, after.end()) if after else None
            stated = _parse_date(following[0]) if following else None
        if stated is None and previous is not None and _DATE_TO_NUMBER.fullmatch(fragment.text[:number.start()]):
            date_only = _DATE.match(previous.text)
            if date_only is not None and _DATE_TO_NUMBER.fullmatch(previous.text[date_only.end():]):
                stated = _parse_date(date_only[0])

        reference_number = f"{number[1]}-{number[2].upper()}"
        known = _OFFICIAL_DATES.get((reference_number, stated.year)) if stated else None
        references.append(LegalReference(
            number=reference_number,
            stated_date=stated,
            evidence=fragment,
            official_date=known[0] if known else None,
            source_url=known[1] if known else None,
        ))
    return references


def inspect_facts(
    fragments: list[DocumentFragment],
) -> tuple[list[DateMention], list[LegalReference], list[DocumentCheck]]:
    """Find explicit dates, calendar errors, chronology, and known legal references."""
    dates = []
    references = {}
    checks = []
    previous = None
    for fragment in fragments:
        hits = list(_DATE.finditer(fragment.text))
        for hit in hits:
            normalized = _parse_date(hit[0])
            dates.append(DateMention(
                raw=hit[0],
                normalized=normalized,
                location_kind=fragment.location_kind,
                page_or_para=fragment.page_or_para,
                clause=fragment.clause,
                context=fragment.text[max(0, hit.start() - 64):hit.end() + 64],
            ))
            if normalized is None:
                checks.append(DocumentCheck(
                    category="date", status="inconsistency", title="Некорректная календарная дата",
                    explanation=f"Дата {hit[0]} отсутствует в календаре.", evidence=[fragment],
                ))

        for interval in _DATE_RANGE.finditer(fragment.text):
            start = _parse_date(interval[1])
            end = _parse_date(interval[2])
            if start and end and start > end:
                checks.append(DocumentCheck(
                    category="date", status="inconsistency", title="Обратный порядок дат в периоде",
                    explanation=f"Дата окончания {interval[2]} раньше даты начала {interval[1]}.",
                    evidence=[fragment],
                ))
        for reference in _check_references(fragment, hits, previous):
            key = (reference.number, reference.stated_date)
            references.setdefault(key, reference)
        previous = fragment

    # A date-free occurrence adds no separate check when the act is dated elsewhere.
    dated_numbers = {number for number, stated_date in references if stated_date is not None}
    distinct = [
        reference for (number, stated_date), reference in references.items()
        if stated_date is not None or number not in dated_numbers
    ]
    for reference in distinct:
        if reference.official_date is None:
            continue
        matches = reference.stated_date == reference.official_date
        explanation = f"Официальная дата документа — {reference.official_date:%d.%m.%Y}."
        if not matches:
            explanation = f"В проверяемом документе указано {reference.stated_date:%d.%m.%Y}. {explanation}"
        checks.append(DocumentCheck(
            category="reference",
            status="match" if matches else "inconsistency",
            title=f"Дата закона № {reference.number}",
            explanation=explanation,
            evidence=[reference.evidence],
            source_url=reference.source_url,
        ))
    return dates, distinct, checks
