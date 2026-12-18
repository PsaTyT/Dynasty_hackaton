from datetime import date, datetime, timezone

from app import ai_client, config, db, official_editions
from app.document_analysis import _extract_fragments
from app.edition_recheck import recheck_effective_editions
from app.norm_review import auto_select_norms, visible_norm_checks

from test_edition_recheck import checked_report, saved_doc
from test_official_editions import setup_catalog


def test_feed_act_updates_only_matching_reports_at_new_edition(tmp_path, monkeypatch):
    setup_catalog(tmp_path, monkeypatch)
    monkeypatch.setattr("app.document_analysis.UPLOAD_DIR", tmp_path)
    monkeypatch.setattr(config, "NORM_RECHECK_GIGACHAT", True)
    monkeypatch.setattr(ai_client, "ai_gotov", lambda: True)
    calls = []

    def compare(requirement, paragraphs):
        calls.append(paragraphs)
        return {"matches": paragraphs, "status": "must_change", "explanation": "Неподтверждённый вывод модели."}

    monkeypatch.setattr(ai_client, "analyze_requirement", compare)
    bank_clause = "Для идентификации Клиент передаёт Банку адрес юридического лица."
    saved_doc(tmp_path, "bank", ["Договор банковского счёта", bank_clause])
    saved_doc(tmp_path, "other", ["Договор поставки", "Поставщик указывает адрес юридического лица."])
    saved_doc(tmp_path, "not-approved", ["Договор банковского счёта", bank_clause], approved=False)
    original_other = db.get_doc("other")["analysis_report"]

    def release(identity, pubdate, extra):
        publication = dict(
            id=identity, title=f"Указание Банка России № {identity}-У о внесении изменений", text="Вводный текст",
            source_id="official-cbr", source_name="Банк России",
            source_url=f"https://www.cbr.ru/Queries/UniDbQuery/File/90134/{identity}", category=None,
            applicability=None, published_at=pubdate, effective_at=None, status="new", created_by=None,
            created_at=db.sejchas_utc(), updated_at=None,
        )
        db.create_requirement(publication)
        monkeypatch.setattr(official_editions, "fetch_official_text", lambda _: (
            "1. Внести изменения в нормативный акт.\n"
            "1.1. В Положении Банка России от 1 января 2015 года № 950-П:\n"
            "1.1.1. В приложении 2:\n"
            "подпункт 1.5¹ изложить в следующей редакции:\n"
            "«Иной адрес нахождения исполнительного органа юридического лица, отличный от адреса "
            f"в ЕГРЮЛ, учитывается при наличии сведений у банка{extra}».\n"
            "2. Настоящее Указание вступает в силу по истечении 10 дней после дня официального опубликования."
        ))
        assert official_editions.import_publication(publication) == "indexed"

    release("8501", "2026-11-20", "")
    release("8502", "2026-11-25", " с указанием источника")
    assert db.get_requirement("8501")["effective_at"] == "2026-12-01"
    assert "адрес" in db.get_requirement("8501")["text"]
    assert recheck_effective_editions(now=datetime(2026, 11, 30, tzinfo=timezone.utc), limit=50) == {}

    def active(day):
        doc = db.get_doc("bank")
        _, catalog = auto_select_norms(_extract_fragments(doc), as_of=date(2026, 12, day))
        return catalog

    first_id, = active(1)
    second_id, = active(6)
    assert first_id == second_id
    assert "8501" in active(1)[first_id].url
    assert "8502" in active(6)[first_id].url

    recheck_effective_editions(now=datetime(2026, 12, 1, tzinfo=timezone.utc), limit=50)
    first = next(item for item in checked_report("bank").norm_reviews if item.norm_id == first_id)
    assert first.status == "needs_review" and first.evidence[0].page_or_para == 2
    assert first.source_url.endswith("/8501")
    assert db.get_doc("other")["analysis_report"] == original_other
    assert db._zapros("SELECT count(*) FROM review_rechecks WHERE doc_id='not-approved'", fetch="scalar") == 0

    recheck_effective_editions(now=datetime(2026, 12, 6, tzinfo=timezone.utc), limit=50)
    report = visible_norm_checks(checked_report("bank"))
    assert report.review_summary["needs_review"] == 1
    assert [check.source_url for check in report.document_checks if check.status == "needs_review"] == [
        "https://www.cbr.ru/Queries/UniDbQuery/File/90134/8502",
    ]
    assert calls == [[{"text": bank_clause, "candidate_index": 0}]] * 2
