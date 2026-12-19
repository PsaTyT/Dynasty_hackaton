"""Extract checkable passages and find local document evidence for public acts."""

import hashlib
import re
from dataclasses import dataclass, replace

from .schemas import DocumentFragment

PROFILE = "official"
_REGULATION = re.compile(r"(?:№\s*|^\s*)(\d{1,6}\s*[-‑–]\s*[а-яё]{1,4})\b", re.I)
_ACT_HEADER = re.compile(
    r"^(?:в\s+)?(?:положени[а-я]+|указани[а-я]+|инструкци[а-я]+|федеральн[а-я]+\s+закон[а-я]*)"
    r"[^«“\"]{0,125}?№\s*(\d{1,6}\s*[-‑–]\s*[а-яё]{1,4})\b", re.I,
)
_CODE = re.compile(r"\b(трудов[а-я]+|гражданск[а-я]+|налогов[а-я]+)\s+кодекс[а-я]*\b", re.I)
_SECTION = re.compile(
    r"(?m)^[ \t]*(?:(Статья)[ \t]+(\d+(?:\.\d+)*)\.?|(\d+(?:\.\d+){0,4})[.)])(?:[ \t]+|(?=\n|$))",
    re.I,
)
_CHANGE = re.compile(r"изложить в следующей редакции|дополнить\b.{0,190}?следующего содержания", re.I)
_QUOTED = re.compile(r"[«“\"](.{45,4500}?)[»”\"](?=\s*[.;)]|\s*$)", re.S)
_LOCATOR = re.compile(
    r"\b(приложени[а-я]*|подпункт[а-я]*|пункт[а-я]*|стать[а-я]*|абзац[а-я]*|част[а-я]+)"
    r"\s+(?:(?:перв|втор|трет|четверт|пят|шест|седьм|восьм|девят|десят)[а-я]+|\d+(?:[.\-]\d+)*(?:\^\d+)?)\b",
    re.I,
)
_BANK = re.compile(r"банк[а-я]*|кредитн[а-я]+\s+организац", re.I)
_BANK_DOC = re.compile(r"банковск[а-я]+\s+сч[её]т|открыти[а-я]+\s+сч[её]т|идентификац[а-я]+\s+клиент", re.I)
_ACT_DOC = re.compile(r"^(?:проект\s+)?(?:федеральный\s+закон|указание\s+банка\s+россии|постановление\s+правительства)\b", re.I)
_SHARED_CONSTRUCTION = re.compile(r"долев\w+\s+(?:строительств|участи)|\bдду\b", re.I)
_DIGITAL = re.compile(r"цифров\w+\s+(?:валют|актив|прав|уч[её]т|депозитари)|адресу-идентификатору", re.I)
_INSURANCE = re.compile(r"\bстраховщик\s+(?:обязан|предоставляет|указывает)\b", re.I)
_INSURANCE_DOC = re.compile(r"\bдоговор\w*\s+(?:добровольн\w+\s+)?страхован|\bстраховщик\b|\bстрахова\w+\s+преми", re.I)
_INSURANCE_TITLE = re.compile(
    r"\bфинансов\w+\s+устойчивост\w+.{0,75}\bстраховщик\w*|"
    r"\bтребовани\w+\s+к\s+страхов(?:ым|ой)\s+организаци\w*", re.I,
)
_REGION = re.compile(r"\b(?:Республик\w*\s+([А-ЯЁ][а-яё-]+)|([А-ЯЁ][а-яё-]+)\s+(?:област\w+|кра\w+)|г\.\s*([А-ЯЁ][а-яё-]+))")
_SCOPE = re.compile(r"^(?:особенности|правила|меры|положения),\s+установлен[а-я]+\s+пунктом\s+(\d+(?:\.\d+)*)\s+настоящ", re.I)
_NONBANK = re.compile(r"некредитн[а-я]+\s+финансов[а-я]+\s+организац", re.I)
_NONBANK_DOC = re.compile(r"страхов[а-я]+\s+брокер|микрофинансов[а-я]+|ломбард|некредитн[а-я]+\s+финансов", re.I)
_WORD = re.compile(r"[а-яё]{5,}", re.I)
_COMMON = {"случа", "основ", "требо", "сторо", "догов", "преду", "услов", "орган", "сведе",
           "насто", "указа", "федер", "росси", "юриди", "предс", "право", "лицам", "осущ", "произ"}
_IN_FORCE = re.compile(r"\bвступа(?:ет|ют) в силу\b", re.I)


@dataclass(frozen=True)
class Passage:
    key: str
    reference: str
    text: str
    audience: str = ""
    article: str | None = None
    part: str | None = None


@dataclass(frozen=True)
class Topic:
    source: re.Pattern
    evidence: re.Pattern
    action: str
    area: str
    bank: bool = False


_TOPICS = (
    Topic(re.compile(r"иной адрес.{0,140}(?:органа|уполномоченного)", re.I),
          re.compile(r"адрес\w*\s+юридическ\w+\s+лиц\w*|адрес.{0,60}(?:егрюл|исполнительн)"
                     r"|(?:где|мест\w+\s+(?:работы|нахождения)|местонахождени\w*).{0,55}(?:дирекц|руководств|директор)", re.I),
          "Проверить, где банк фиксирует иной адрес органа или уполномоченного лица, если он отличается от адреса в ЕГРЮЛ и банк располагает этими сведениями.",
          "Идентификация клиентов и ведение клиентского досье", True),
    Topic(re.compile(r"адрес юридическ\w+ лиц\w+.{0,160}едином государственном реестре", re.I),
          re.compile(r"адрес.{0,70}(?:егрюл|един\w+\s+государственн\w+\s+реестр|иностранн\w+\s+государств)|адрес.{0,25}регистрац", re.I),
          "Сверить, какой адрес юридического лица берётся из регистрационных данных при идентификации клиента.",
          "Идентификация клиентов и ведение клиентского досье", True),
    Topic(re.compile(r"причастност\w+\s+к\s+экстремистск|замораживани\w*.{0,30}блокировани", re.I),
          re.compile(r"включ\w*.{0,85}переч\w*|экстремис|терроризм|замораживани"
                     r"|(?:спис|переч)\w*.{0,115}(?:совет\w+\s+безопасности\s+оон|совбез\w+\s+оон)", re.I),
          "Сверить состав сведений в клиентском досье и порядок проверки по перечням. Применимость правил об отказе требует отдельной проверки.",
          "Проверка клиентов по перечням и ведение клиентского досье", True),
    Topic(_DIGITAL, _DIGITAL,
          "Сверить условия операций с цифровыми активами, указанных в норме.", "Операции с цифровыми активами"),
    Topic(re.compile(r"сервис[а-я]* быстр[а-я]+ платеж|использовани[а-я]* банкомат", re.I),
          re.compile(r"систем[а-я]* быстр[а-я]+ платеж|\bсбп\b|банкомат", re.I),
          "Сверить порядок идентификации при переводе средств описанным способом.", "Переводы и идентификация клиентов"),
    Topic(re.compile(r"(?:степень|уровень)\W{0,4}.{0,15}риск\w*.{0,75}подозрительн\w+\s+операц", re.I),
          re.compile(r"оцен\w*.{0,45}риск|подозрительн\w+\s+операц|категори\w+.{0,22}риск", re.I),
          "Сверить процедуру оценки риска подозрительных операций при идентификации клиента.",
          "Оценка риска по ПОД/ФТ", True),
    Topic(re.compile(r"неустойк\w*.{0,260}долев\w+\s+строительств|долев\w+\s+строительств.{0,150}неустойк", re.I),
          re.compile(r"неустойк|возмещени\w+\s+убытк|\bпен(?:я|и|ей|ю|е|ями)\b", re.I),
          "Сверить начисление неустойки и процентов, период просрочки и территориальную применимость нормы.",
          "Исполнение договоров долевого строительства и расчёт неустойки"),
    Topic(re.compile(r"информаци\w*.{0,115}случа\w*.{0,70}отказ\w*.{0,170}(?:сч[её]т|операци)", re.I),
          re.compile(r"(?:росфинмониторинг|банк\w*\s+россии).{0,150}отказ|отказ.{0,150}(?:росфинмониторинг|банк\w*\s+россии)", re.I),
          "Сверить порядок обработки сведений об отказах по операциям и банковским счетам.",
          "Обмен сведениями в рамках ПОД/ФТ", True),
    Topic(re.compile(r"лимит\w+\s+бюджетн\w+\s+обязательств.{0,900}(?:оплат|при[её]мк)|(?:оплат|при[её]мк).{0,850}лимит\w+\s+бюджетн", re.I),
          re.compile(r"отзыв\w*.{0,100}лимит\w+\s+бюджетн\w+\s+обязательств", re.I),
          "Сверить срок оплаты и условия его отсчёта после повторного доведения лимитов.",
          "Приёмка и расчёты по федеральным закупкам"),
    Topic(re.compile(r"банкротств.{0,2200}(?:военн\w+\s+служб|377[‑–-]ФЗ)|военн\w+\s+служб.{0,2200}банкротств", re.I),
          re.compile(r"банкротств.{0,370}(?:военн\w+\s+служб|377[‑–-]ФЗ)|военн\w+\s+служб.{0,370}банкротств", re.I),
          "Сверить, применяется ли специальный порядок к требованиям по этому кредиту.",
          "Работа с требованиями к заёмщикам"),
)


def _compact(value: str) -> str:
    return " ".join(value.replace("\u00ad", "").split())


def act_number(title: str) -> str | None:
    match = _REGULATION.search(title)
    return re.sub(r"\s+", "", match[1]).upper().replace("‑", "-").replace("–", "-") if match else None


def _target_number(value: str) -> str | None:
    match = _ACT_HEADER.match(value)
    return act_number(f"№ {match[1]}") if match else None


def _location(value: str) -> str:
    locations = []
    for match in _LOCATOR.finditer(value):
        kind = re.match(r"приложени|подпункт|пункт|стать|абзац|част", match[1].casefold())[0]
        word = match[0].split(maxsplit=1)[1].casefold()
        ordinal = re.match(r"перв|втор|трет|четверт|пят|шест|седьм|восьм|девят|десят", word)
        locations.append(f"{kind} {ordinal[0] if ordinal else word.replace('^', '')}")
    return "/".join(sorted(set(locations)))


def extract_passages(
    publication: dict, body: str, *, tracked: dict[str, str], distinguish_articles: bool = False,
) -> list[Passage]:
    number = act_number(publication["title"])
    body = re.sub(r"(?<=\d)¹", "^1", body)
    sections = list(_SECTION.finditer(body))
    if not sections:
        sections = list(re.finditer(r"(?i)\b(статья)\s+(\d+)\s+(?=[А-ЯЁ])", body))
    title_code = _CODE.search(publication["title"])
    target = title_code[1][:4].casefold() if title_code else None
    act_audience = "insurance" if _INSURANCE_TITLE.search(publication["title"]) else ""
    audience = act_audience
    is_amendment = bool(re.search(r'(?:^|[«“"])\s*о внесении изменен', publication["title"], re.I))
    passages = {}
    article = None
    for index, section in enumerate(sections):
        label = section[2] or (section[3] if section.lastindex == 3 else None)
        if section[1]:
            article = label
        part = None if section[1] else label
        end = sections[index + 1].start() if index + 1 < len(sections) else len(body)
        content = _compact(body[section.end():end])
        new_target = _target_number(content)
        if new_target:
            target = new_target
            if act_audience:
                audience = act_audience
            elif _NONBANK.search(content):
                audience = "nonbank"
            else:
                audience = "bank" if re.search(r"\bкредитн[а-я]+\s+организац", content, re.I) else ""
            continue
        if not label or not content:
            continue
        if not section[1] and len(label) == 4 and label.isdigit():
            continue
        if scope := _SCOPE.match(content):
            scoped = f"{number or publication['id']}/{scope[1]}"
            if scoped in passages:
                prior = passages[scoped]
                passages[scoped] = replace(prior, text=prior.text + " " + content)
                continue
        changes = list(_CHANGE.finditer(content))
        for position, match in enumerate(changes):
            after = content[match.end():changes[position + 1].start() if position + 1 < len(changes) else len(content)]
            quote = _QUOTED.search(after)
            if not quote:
                continue
            text = quote[1].strip()
            if text in tracked.values() or len(text) < 45:
                continue
            context_start = 0 if position == 0 else changes[position - 1].end()
            context = content[context_start:match.start()].rsplit("»", 1)[-1].rsplit("”", 1)[-1]
            parent = content[:changes[0].start()].split(":", 2)[:-1] if position else []
            location = _location(" ".join([*parent, context, match[0]]))
            local_key = f"{article}/{label}" if distinguish_articles and article else label
            identity = f"{target}/{location}" if target and location else f"{publication['id']}/{local_key}/{position}"
            reference = _reference(label, number, article, part)
            if target and "-" in target:
                reference += f" · изменение акта № {target}"
            passages[identity] = Passage(identity, reference, text, audience, article, part)
        topic = topic_for(content)
        if (topic or not is_amendment) and not changes and not _IN_FORCE.search(content) and 75 <= len(content) <= 4500:
            if topic or re.search(r"обязан|запреща|вправе|долж[енныа]+|установ(?:ить|лен[а-я]*|лива[а-я]*)"
                                              r"|осуществля|предоставля|порядок|не начисля", content, re.I):
                identity = (f"{publication['id']}/{article}/{part}" if distinguish_articles and article
                            else f"{number or publication['id']}/{label}")
                passages[identity] = Passage(identity, _reference(label, number, article, part), content,
                                             audience=act_audience, article=article, part=part)
    ranked = sorted(passages.values(), key=lambda passage: topic_for(passage.text) is None)
    return ranked[:50]


def _reference(label: str, number: str | None, article: str | None, part: str | None) -> str:
    if article:
        locator = f"Ч. {part} ст. {article}" if part else f"Ст. {article}"
    else:
        locator = f"П. {label}"
    return locator + (f" акта № {number}" if number else " акта")


def catalog_id(passage: Passage) -> str:
    return "act-" + hashlib.sha256(passage.key.encode()).hexdigest()[:26]


def topic_for(requirement: str) -> Topic | None:
    return next((item for item in _TOPICS if item.source.search(requirement)), None)


def _terms(value: str) -> set[str]:
    return {match[0].casefold().replace("ё", "е")[:5] for match in _WORD.finditer(value)} - _COMMON


def _without_parenthetical_exceptions(text: str) -> str:
    parts, cursor = [], 0
    for match in re.finditer(r"\(\s*за исключением\b", text, re.I):
        if match.start() < cursor:
            continue
        depth = 1
        for index in range(match.end(), len(text)):
            depth += (text[index] == "(") - (text[index] == ")")
            if not depth:
                parts.append(text[cursor:match.start()])
                cursor = index + 1
                break
    return " ".join([*parts, text[cursor:]])


def is_bank_account(fragments: list[DocumentFragment]) -> bool:
    header = " ".join(fragment.text for fragment in fragments[:4])
    return bool(_BANK.search(header) and _BANK_DOC.search(header))


def _regions(text: str) -> set[str]:
    return {next(name for name in match.groups() if name).casefold()[:5] for match in _REGION.finditer(text)}


def matching_fragments(requirement: str, fragments: list[DocumentFragment], audience: str = "") -> list[DocumentFragment]:
    header = " ".join(fragment.text for fragment in fragments[:4])
    if _ACT_DOC.search(header):
        return []
    positive_scope = _without_parenthetical_exceptions(requirement)
    if _INSURANCE.search(positive_scope) and not any(_INSURANCE_DOC.search(fragment.text) for fragment in fragments):
        return []
    if _SHARED_CONSTRUCTION.search(requirement):
        if not _SHARED_CONSTRUCTION.search(header):
            return []
        rule_regions, document_regions = _regions(requirement), _regions(header)
        if rule_regions and document_regions and rule_regions.isdisjoint(document_regions):
            return []
    topic = topic_for(positive_scope)
    bank_document = is_bank_account(fragments)
    if audience == "insurance" and (bank_document or not any(
        _INSURANCE_DOC.search(fragment.text) for fragment in fragments
    )):
        return []
    digital_banking = bool(_DIGITAL.search(header) and _BANK.search(header) and _DIGITAL.search(positive_scope))
    if audience == "bank" and not (bank_document or digital_banking):
        return []
    if audience == "nonbank" and (bank_document or not _NONBANK_DOC.search(header)):
        return []
    if topic and topic.bank:
        if not bank_document or audience == "nonbank" or _NONBANK.search(requirement):
            return []
        return [fragment for fragment in fragments if topic.evidence.search(fragment.text)][:3]
    if topic:
        return [fragment for fragment in fragments if topic.evidence.search(fragment.text)][:3]
    if (audience == "nonbank" or _NONBANK.search(requirement)) and bank_document:
        return []
    if re.search(r"кредитн[а-я]+\s+организац|бенефициарн", requirement, re.I) and not bank_document:
        return []
    source_words = _terms(positive_scope)
    ranked = []
    for index, fragment in enumerate(fragments):
        words = _terms(fragment.text)
        overlap = len(source_words & words)
        if overlap >= 4 and overlap >= 0.25 * min(len(source_words), len(words)):
            ranked.append((-overlap, index))
    return [fragments[index] for _, index in sorted(ranked)[:3]]


def public_summary(passages: list[Passage], effective_on: str | None) -> str:
    lines = []
    for item in passages:
        topic = topic_for(item.text)
        if topic and item.audience != "nonbank" and not _NONBANK.search(item.text) and topic.action not in lines:
            lines.append(topic.action)
    for item in passages:
        if len(passages) > 3 and topic_for(item.text):
            continue
        words = item.text.split()
        excerpt = " ".join(words[:27]) + ("…" if len(words) > 27 else "")
        lines.append(f"{item.reference} — {excerpt}")
        if len(lines) >= 4:
            break
    if effective_on:
        year, month, day = effective_on.split("-")
        lines.insert(0, f"Вступает в силу {day}.{month}.{year}.")
    else:
        lines.insert(0, "Дата вступления в силу требует подтверждения.")
    if not passages:
        lines.append("Официальный текст загружен. Отдельные положения для сверки с документами пока не выделены.")
    return " ".join(lines[:7])
