from datetime import date, datetime, timezone

from app import db, monitoring, official_editions
from app.norm_review import auto_select_norms, register_norm_catalog
from app.schemas import DocumentFragment


def setup_catalog(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "norms.db")
    db.init_db()
    register_norm_catalog()
    monitoring.register_official_sources()


def test_official_feed_edition_becomes_available_only_after_effective_date(tmp_path, monkeypatch):
    setup_catalog(tmp_path, monkeypatch)
    feed = """<rss version="2.0"><channel><item>
      <title>О внесении изменения в Трудовой кодекс Российской Федерации</title><guid>test-1</guid>
      <link>https://publication.pravo.gov.ru/document/0001202612150001</link>
      <pubDate>Tue, 15 Dec 2026 10:00:00 +0300</pubDate>
      <description>Краткое описание, не текст нормы.</description></item></channel></rss>"""
    monkeypatch.setattr(monitoring, "fetch_url", lambda _: feed.encode())
    source = "official-pravo-federal"
    result = monitoring.check_source(source)
    publication_id, = result["requirement_ids"]
    text = (
        "Часть шестую статьи 136 Трудового кодекса Российской Федерации изложить в следующей редакции: "
        "«День выплаты заработной платы определяется в трудовом договоре с учётом условий настоящей статьи». "
        "Настоящий Федеральный закон вступает в силу с 1 января 2027 года."
    )
    monkeypatch.setattr(official_editions, "fetch_official_text", lambda _: text)
    publication = db.get_requirement(publication_id)
    assert official_editions.sync_official_catalog(
        (source,), now=datetime(2026, 12, 17, tzinfo=timezone.utc),
    ) == ["indexed"]
    assert official_editions.sync_official_catalog(
        (source,), now=datetime(2026, 12, 17, tzinfo=timezone.utc),
    ) == []
    assert official_editions.import_publication(publication) == "indexed"
    assert official_editions.import_publication(publication) == "indexed"
    assert db.get_requirement(publication_id)["effective_at"] == "2027-01-01"
    assert db._zapros("SELECT count(*) FROM review_norm_editions", fetch="scalar") == 1

    document = [DocumentFragment(
        text="Трудовой договор. Работник и работодатель согласовали оклад.",
        source="Документ.docx", location_kind="paragraph", page_or_para=1,
    )]
    _, before = auto_select_norms(document, as_of=date(2026, 12, 31))
    selection, after = auto_select_norms(document, as_of=date(2027, 1, 1))
    assert before["tk-136-dates"].edition_id is None
    assert after["tk-136-dates"].edition_id
    assert after["tk-136-dates"].effective_on == "2027-01-01"
    assert after["tk-136-dates"].url == publication["source_url"]
    assert selection.as_of == date(2027, 1, 1)
    assert "Краткое описание" not in after["tk-136-dates"].requirement


def test_unknown_and_mixed_effective_dates_are_not_guessed():
    assert official_editions.effective_date("Настоящее Указание вступает в силу после опубликования.") is None
    assert official_editions.effective_date(
        "Настоящий Федеральный закон вступает в силу с 1 января 2027 года, за исключением статьи 2."
    ) is None
    assert official_editions.effective_date("Настоящее Положение вступает в силу с 01.02.2027.") == date(2027, 2, 1)


def test_unrelated_act_with_same_article_number_does_not_replace_tracked_norm():
    text = "В Гражданский кодекс внести изменение. Часть шестую статьи 136 изложить в следующей редакции: «Установить срок отчёта»."
    assert official_editions.extract_replacements(text) == {}


def test_new_publication_with_unknown_date_does_not_displace_applicable_edition(tmp_path, monkeypatch):
    setup_catalog(tmp_path, monkeypatch)
    from app.norm_review import review_catalog

    publications = (
        ("first", "2026-12-01", "1 января 2027 года", "Первый вариант проверяемого правила."),
        ("second", "2026-12-05", "1 февраля 2027 года", "Второй вариант проверяемого правила."),
        ("uncertain", "2026-12-15", "после опубликования", "Неподтверждённый по дате вариант правила."),
    )
    for publication_id, pubdate, effect, replacement in publications:
        publication = {
            "id": publication_id, "title": "Изменение ТК РФ", "text": "",
            "source_name": "Тестовая официальная лента", "source_url": "https://publication.pravo.gov.ru/document/0001202612150001",
            "category": None, "applicability": None, "published_at": pubdate, "effective_at": None,
            "source_id": "official-pravo-federal", "status": "new", "created_by": None,
            "created_at": db.sejchas_utc(), "updated_at": None,
        }
        db.create_requirement(publication)
        text = (
            f"Часть шестую статьи 136 Трудового кодекса изложить в следующей редакции: «{replacement}». "
            f"Настоящий Федеральный закон вступает в силу с {effect}."
        )
        monkeypatch.setattr(official_editions, "fetch_official_text", lambda _, body=text: body)
        official_editions.import_publication(publication)
    assert review_catalog(date(2027, 1, 20))["tk-136-dates"].requirement == publications[0][3]
    assert review_catalog(date(2027, 2, 5))["tk-136-dates"].requirement == publications[1][3]


def test_official_pdf_paths_are_restricted():
    from pytest import raises

    assert official_editions.official_pdf_url("https://publication.pravo.gov.ru/Document/View/0001202612150001") == (
        "https://publication.pravo.gov.ru/file/pdf?eoNumber=0001202612150001"
    )
    with raises(ValueError):
        official_editions.official_pdf_url("https://www.cbr.ru.example.org/Queries/UniDbQuery/File/90134/8653")


def test_rule_link_uses_verified_pdf_page_only(tmp_path, monkeypatch):
    setup_catalog(tmp_path, monkeypatch)
    publication = {
        "id": "bank", "title": "Указание Банка России № 1234-У",
        "source_url": "https://www.cbr.ru/Queries/UniDbQuery/File/90134/9999",
        "source_id": "official-cbr", "published_at": "2026-10-01",
    }
    first = "1. Банк обязан предоставлять клиенту порядок подачи обращения и условия рассмотрения со сроками."
    second = "2. Настоящее Указание вступает в силу со дня его официального опубликования."
    text = official_editions.PublicationText(
        first + "\n" + second, publication["source_url"], publication["source_url"], ("Обложка", first, second),
    )
    monkeypatch.setattr(official_editions, "fetch_official_text", lambda _: text)
    assert official_editions.import_publication(publication) == "indexed"
    row, = db.list_review_norms("official", as_of="2026-10-01")
    assert row["edition_url"] == publication["source_url"] + "#page=2"
    assert db.edition_source_links([row["edition_id"]])[(row["edition_id"], row["id"])] == row["edition_url"]


def test_mixed_entry_dates_activate_only_parts_covered_by_general_date(tmp_path, monkeypatch):
    setup_catalog(tmp_path, monkeypatch)
    publication = {
        "id": "mixed", "title": "Федеральный закон № 880-ФЗ «О правилах обслуживания»",
        "source_url": "https://publication.pravo.gov.ru/document/0001202612010001",
        "source_id": "official-pravo-federal", "published_at": "2026-12-01",
    }
    body = (
        "Статья 7\n"
        "1. Организация обязана предоставлять заявителю информацию о сроках рассмотрения обращений.\n"
        "2. Организация обязана предоставлять заявителю копии решений по результатам проверки.\n"
        "Статья 8\n"
        "1. Организация обязана вести отдельный журнал зарегистрированных обращений клиентов.\n"
        "Статья 9\n"
        "1. Настоящий Федеральный закон вступает в силу со дня его официального опубликования, "
        "за исключением положений, для которых настоящей статьёй установлены иные сроки вступления их в силу.\n"
        "2. Часть 2 статьи 7 и статья 8 настоящего Федерального закона вступают в силу с 1 февраля 2027 года."
    )
    monkeypatch.setattr(official_editions, "fetch_official_text", lambda _: body)
    assert official_editions.import_publication(publication) == "indexed"
    assert not any(row["edition_id"] for row in db.list_review_norms("official", as_of="2026-11-30"))
    rows = [row for row in db.list_review_norms("official", as_of="2026-12-01") if row["edition_id"]]
    assert [(row["edition_reference"], row["effective_on"]) for row in rows] == [
        ("Ч. 1 ст. 7 акта № 880-ФЗ", "2026-12-01"),
    ]
