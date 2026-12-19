from datetime import date
import re

from .schemas import DocumentFragment, OrganizationalImpact, RegulatoryChange, RegulatoryReview

SOURCE = "https://www.cbr.ru/Collection/Collection/File/29065/June2016.pdf#page=1"


def verified_review(fragments: list[DocumentFragment]) -> RegulatoryReview | None:
    """Проверенный разбор исторической редакции 191-ФЗ по фрагментам акта."""
    header = " ".join(fragment.text for fragment in fragments[:10]).casefold()
    signature = " ".join(fragment.text for fragment in fragments[-8:]).casefold()
    if not (
        "федеральный закон" in header
        and "внесении изменений" in header
        and "в статью 5" in header and "статью 7" in header
        and 'о банках и банковской' in header
        and "23 июня 2016 года" in signature
        and re.search(r"\b191[-–‑]фз\b", signature)
    ):
        return None

    def evidence(*phrases: str) -> list[int]:
        return list(dict.fromkeys(
            index for phrase in phrases for index, fragment in enumerate(fragments)
            if phrase.casefold() in fragment.text.casefold()
        ))

    def change(title, provision, action, areas, consequences, phrases):
        locations = evidence(*phrases)
        if len(locations) < len(phrases):
            return None
        return RegulatoryChange(
            title=title, provision=provision, action=action,
            impact=OrganizationalImpact(areas=areas, consequences=consequences),
            evidence=[fragments[index] for index in locations],
        )

    changes = [
        change("Сведения из государственных реестров", "Статья 1",
               "При открытии счета проверить регистрационные данные и постановку на налоговый учет по применимому реестру.",
               ["Открытие счетов", "Интеграции с госреестрами"],
               "Клиента могут попросить представить лишние свидетельства, а проверка регистрационных данных может затянуться.",
               ("Открытие кредитными организациями банковских счетов",)),
        change("Открытие счета без личного присутствия представителя", "Статья 2, пункт 2",
               "Проверить полномочия представителя юрлица, его прежнюю очную идентификацию в этом же банке, действующее обслуживание и актуальность сведений. Отдельно проверить основания для запрета.",
               ["Дистанционное открытие счетов", "Идентификация клиентов", "ПОД/ФТ"],
               "Банк может применить дистанционный порядок к клиенту, для которого условия исключения не выполнены.",
               ("Кредитная организация вправе открыть банковский счет клиенту", "Кредитной организации запрещается открывать банковский счет юридическому лицу")),
        change("Электронные документы с УКЭП", "Статья 2, пункт 3",
               "Для предусмотренного законом дистанционного сценария принимать документы и сведения юрлица в электронной форме с усиленной квалифицированной электронной подписью.",
               ["Электронный документооборот", "Проверка электронной подписи"],
               "Документы могут пройти обработку без проверки требуемой электронной подписи.",
               ("клиент представляет документы и сведения в форме электронного документа",)),
        change("Идентификация и проверка сведений", "Статья 2, пункты 1, 3 и 4",
               "Сверить перечень реквизитов российских и иностранных юридических лиц, проверку по государственным системам и учет сведений об учредителях.",
               ["Анкеты клиентов", "Проверка сведений", "ПОД/ФТ"],
               "Анкеты и проверки могут не охватить часть сведений о клиентах или связанных с ними лицах.",
               ("для юридических лиц, зарегистрированных в соответствии с законодательством иностранного государства",
                "При подтверждении достоверности сведений", "о своих выгодоприобретателях, учредителях")),
    ]
    dates = evidence("вступает в силу с 1 сентября 2016 года")
    return RegulatoryReview(
        changes=[item for item in changes if item is not None],
        effective_from=date(2016, 9, 1) if dates else None,
        effective_evidence=[fragments[index] for index in dates],
        source_url=SOURCE,
        historical=True,
    )
