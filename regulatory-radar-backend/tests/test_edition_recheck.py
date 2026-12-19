from datetime import date, datetime, timedelta, timezone

from docx import Document

from app import ai_client, config, db, document_analysis, edition_recheck, official_editions
from app.edition_recheck import recheck_effective_editions
from app.norm_review import register_norm_catalog
from app.schemas import DocumentReport, NormReview, NormSelection


def moment(day, hour=0):
    return datetime(2027, 1, day, hour, tzinfo=timezone.utc)


def setup_recheck(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "NORM_RECHECK_GIGACHAT", False)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "db.sqlite")
    monkeypatch.setattr(document_analysis, "UPLOAD_DIR", tmp_path)
    db.init_db()
    register_norm_catalog()
    publication = {
        "id": "test-136", "title": "Тестовое изменение Трудового кодекса Российской Федерации",
        "text": "", "source_name": "Тестовая лента",
        "source_url": "https://publication.pravo.gov.ru/document/0001202612150001",
        "category": None, "applicability": None, "published_at": "2026-12-15",
        "effective_at": None, "source_id": "official-pravo-federal", "status": "new",
        "created_by": None, "created_at": db.sejchas_utc(), "updated_at": None,
    }
    db.create_requirement(publication)
    monkeypatch.setattr(
        official_editions, "fetch_official_text", lambda _: (
            "Часть шестую статьи 136 Трудового кодекса Российской Федерации изложить в следующей редакции: "
            "«Точные дни выдачи заработной платы определяются в письменном соглашении». "
            "Настоящий Федеральный закон вступает в силу с 2 января 2027 года."
        ),
    )
    assert official_editions.import_publication(publication) == "indexed"
    def reject_model(*args):
        raise AssertionError("Background recheck must stay local")

    monkeypatch.setattr(ai_client, "analyze_requirement", reject_model)


def saved_doc(tmp_path, identity, paragraphs, *, approved=True, historical=False):
    path = tmp_path / f"{identity}.docx"
    document = Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    document.save(path)
    db.insert_doc(dict(
        id=identity, org_id="org", uploaded_by=None, original_name=path.name,
        stored_name=path.name, ext="docx", size_bytes=path.stat().st_size, mime=None,
        status="ready", pages_or_paras=len(paragraphs), error=None,
        analysis_requested=approved, created_at=db.sejchas_utc(),
    ))
    report = DocumentReport(
        document_id=identity, document_name=path.name, checked_at="2026-12-20T00:00:00Z",
        normative_basis_verified_on=None, scope="test", model="test", extracted_fragments=len(paragraphs),
        summary={}, findings=[], norm_reviews=[NormReview(
            norm_id="tk-57-pay", reference="Первичная сверка", source_url="https://example.org",
            requirement="Оклад указан", status="compliant", explanation="Первичный вывод", method="local",
        )],
        auto_norm_selection=NormSelection(profile="employment", as_of=date(2026, 12, 20), pinned_date=True)
        if historical else None,
    )
    db._zapros("UPDATE documents SET analysis_report = ? WHERE id = ?", (report.model_dump_json(), identity))
    return db.get_doc(identity)["analysis_report"]


_LABOR = [
    "Трудовой договор",
    "Работодатель выплачивает работнику заработную плату с 5 по 10 числа месяца.",
]
_OTHER = ["Договор поставки", "Поставщик передаёт покупателю оборудование."]


def checked_report(doc_id):
    return DocumentReport.model_validate_json(db.get_doc(doc_id)["analysis_report"])


def test_scheduler_waits_for_effective_date_and_rechecks_only_related_docs(tmp_path, monkeypatch):
    setup_recheck(tmp_path, monkeypatch)
    unrelated = saved_doc(tmp_path, "supplier", _OTHER)
    pending_opt_in = saved_doc(tmp_path, "unapproved", _LABOR, approved=False)
    historical = saved_doc(tmp_path, "historical", _LABOR, historical=True)
    initial = saved_doc(tmp_path, "worker", _LABOR)
    assert recheck_effective_editions(now=moment(1)) == {}
    assert db.get_doc("worker")["analysis_report"] == initial
    assert recheck_effective_editions(now=moment(2)) == {"reviewed": 1, "unrelated": 1, "historical": 1}
    report = checked_report("worker")
    assert [item.norm_id for item in report.norm_reviews] == ["tk-57-pay", "tk-136-dates"]
    review = report.norm_reviews[-1]
    assert review.edition_id and review.rechecked_at == moment(2).isoformat()
    assert review.evidence[0].page_or_para == 2
    assert review.status == "needs_review" and review.method == "local"
    assert recheck_effective_editions(now=moment(2, 1)) == {}
    for key, previous in (("supplier", unrelated), ("unapproved", pending_opt_in), ("historical", historical)):
        assert db.get_doc(key)["analysis_report"] == previous


def test_read_failure_keeps_previous_report_and_retries(tmp_path, monkeypatch):
    setup_recheck(tmp_path, monkeypatch)
    previous = saved_doc(tmp_path, "worker", _LABOR)

    extract = edition_recheck._extract_fragments

    def unavailable(*args):
        raise OSError("Файл временно недоступен.")

    monkeypatch.setattr(edition_recheck, "_extract_fragments", unavailable)
    assert recheck_effective_editions(now=moment(2)) == {"retry": 1}
    assert db.get_doc("worker")["analysis_report"] == previous
    assert recheck_effective_editions(now=moment(2)) == {}
    monkeypatch.setattr(edition_recheck, "_extract_fragments", extract)
    assert recheck_effective_editions(now=moment(2, 1)) == {"reviewed": 1}


def test_midnight_uses_local_calendar_and_historical_report_can_be_unpinned(tmp_path, monkeypatch):
    setup_recheck(tmp_path, monkeypatch)
    initial = saved_doc(tmp_path, "worker", _LABOR, historical=True)
    local_midnight = datetime(2027, 1, 2, tzinfo=timezone(timedelta(hours=5)))
    assert recheck_effective_editions(now=local_midnight) == {"historical": 1}
    report = checked_report("worker")
    report.auto_norm_selection.pinned_date = False
    assert db.replace_ready_report("worker", initial, report.model_dump_json())
    assert recheck_effective_editions(now=local_midnight) == {"reviewed": 1}
    assert checked_report("worker").norm_reviews[-1].effective_on == date(2027, 1, 2)


def test_exact_quotation_is_distinguished_from_unverified_terms(tmp_path, monkeypatch):
    setup_recheck(tmp_path, monkeypatch)
    saved_doc(tmp_path, "worker", [
        "Трудовой договор",
        "Работодатель и работник согласовали условия.",
        "Точные дни выдачи заработной платы определяются в письменном соглашении.",
    ])
    assert recheck_effective_editions(now=moment(2)) == {"reviewed": 1}
    result = checked_report("worker").norm_reviews[-1]
    assert result.status == "compliant"
    assert result.evidence[0].page_or_para == 3
    assert "Совпадение относится к этому фрагменту" in result.explanation


def enable_model(monkeypatch):
    monkeypatch.setattr(config, "NORM_RECHECK_GIGACHAT", True)
    monkeypatch.setattr(ai_client, "ai_gotov", lambda: True)


def test_semantic_worker_sends_only_affected_paragraphs_from_approved_documents(tmp_path, monkeypatch):
    setup_recheck(tmp_path, monkeypatch)
    enable_model(monkeypatch)
    saved_doc(tmp_path, "worker", [*_LABOR, "Не относящиеся к оплате реквизиты образца."])
    unapproved = saved_doc(tmp_path, "unapproved", _LABOR, approved=False)
    unrelated = saved_doc(tmp_path, "supplier", _OTHER)
    calls = []

    def analyze(norm, chunks):
        assert "письменном соглашении" in norm
        assert chunks == [{"text": _LABOR[1], "candidate_index": 0}]
        calls.append(norm)
        return {"matches": chunks, "status": "needs_review", "explanation": "Дата задана диапазоном."}

    monkeypatch.setattr(ai_client, "analyze_requirement", analyze)
    assert recheck_effective_editions(now=moment(1)) == {}
    assert recheck_effective_editions(now=moment(2)) == {"reviewed_model": 1, "unrelated": 1}
    assert recheck_effective_editions(now=moment(2, 1)) == {}
    assert len(calls) == 1
    report = checked_report("worker")
    assert report.norm_reviews[-1].evidence[0].page_or_para == 2
    assert report.norm_reviews[-1].method == "gigachat"
    assert db.get_doc("unapproved")["analysis_report"] == unapproved
    assert db.get_doc("supplier")["analysis_report"] == unrelated


def test_model_activation_can_recheck_a_local_result_and_retries_on_error(tmp_path, monkeypatch):
    setup_recheck(tmp_path, monkeypatch)
    saved_doc(tmp_path, "worker", _LABOR)
    assert recheck_effective_editions(now=moment(2)) == {"reviewed": 1}
    previous = db.get_doc("worker")["analysis_report"]
    enable_model(monkeypatch)

    def failed(*args):
        raise ai_client.GigaChatError("Временная ошибка")

    monkeypatch.setattr(ai_client, "analyze_requirement", failed)
    assert recheck_effective_editions(now=moment(2)) == {"retry": 1}
    assert db.get_doc("worker")["analysis_report"] == previous
    assert recheck_effective_editions(now=moment(2)) == {}
    monkeypatch.setattr(ai_client, "analyze_requirement", lambda norm, chunks: {
        "matches": chunks, "status": "needs_review", "explanation": "Проверка проведена.",
    })
    assert recheck_effective_editions(now=moment(2, 1)) == {"reviewed_model": 1}


def test_page_or_table_material_is_not_sent_for_automatic_semantic_check(tmp_path, monkeypatch):
    setup_recheck(tmp_path, monkeypatch)
    enable_model(monkeypatch)
    saved_doc(tmp_path, "worker", _LABOR)
    extract = edition_recheck._extract_fragments
    monkeypatch.setattr(edition_recheck, "_extract_fragments", lambda doc: [
        item.model_copy(update={"location_kind": "page"}) for item in extract(doc)
    ])
    assert recheck_effective_editions(now=moment(2)) == {"local_only": 1}
    assert checked_report("worker").norm_reviews[-1].method == "local"
    assert recheck_effective_editions(now=moment(2, 1)) == {}
