from datetime import date, datetime
from io import BytesIO

from docx import Document
from fastapi.testclient import TestClient

from app import ai_client, config, db, document_analysis, monitoring, official_editions, official_rules, router_docs, storage
from app.main import app
from app.publication_impact import check_published_impacts
from app.schemas import DocumentFragment


def account(client, email, inn):
    user = client.post("/api/auth/register", json={
        "email": email, "name": "Тест", "password": "demo-pass-123",
    }).json()
    headers = {"Authorization": f"Bearer {user['token']}"}
    response = client.post("/api/orgs", headers=headers, json={"name": "Тестовая организация", "inn": inn})
    assert response.status_code == 201, response.text
    return headers, response.json()["id"]


def upload(client, headers, org_id, name, heading, clause):
    word = Document()
    word.add_paragraph(heading)
    word.add_paragraph(clause)
    payload = BytesIO()
    word.save(payload)
    response = client.post("/api/documents/upload", params={"org_id": org_id}, headers=headers,
                           files={"file": (name, payload.getvalue())})
    assert response.status_code == 201, response.text
    return response.json()["document"]["id"]


def test_publication_shows_exact_passage_before_effective_date_and_keeps_org_scope(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "impact.db")
    monkeypatch.setattr(config, "MONITORING_SCHEDULER", False)
    for module in (storage, document_analysis, router_docs):
        monkeypatch.setattr(module, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(storage, "TMP_DIR", tmp_path / "uploads" / "tmp")

    def unexpected_model_call(*args, **kwargs):
        raise AssertionError("Publication screening must stay local")

    monkeypatch.setattr(ai_client, "inspect_document", unexpected_model_call)
    monkeypatch.setattr(ai_client, "analyze_requirement", unexpected_model_call)
    with TestClient(app) as client:
        owner, org_id = account(client, "impact-owner@example.org", "7700222333")
        outsider, another_org = account(client, "impact-other@example.org", "7700222444")
        bank_clause = "2.1. Для идентификации Клиент передаёт Банку адрес юридического лица."
        bank = upload(client, owner, org_id, "Банковский договор.docx", "Договор банковского счёта", bank_clause)
        upload(client, owner, org_id, "Поставка.docx", "Договор поставки", "Поставщик указывает адрес юридического лица.")
        upload(client, outsider, another_org, "Закрытый договор.docx", "Договор банковского счёта", bank_clause)

        today = date.today().isoformat()
        rss = f"""<rss><channel><item><title>Тестовое указание Банка России № 9999-У</title>
            <link>https://www.cbr.ru/Queries/UniDbQuery/File/90134/9999</link>
            <guid>impact-9999</guid><pubDate>{today}</pubDate></item></channel></rss>""".encode()
        monkeypatch.setattr(monitoring, "fetch_url", lambda _: rss)
        assert monitoring.check_source("official-cbr")["created"] == 1
        publication = db.get_requirement_by_source("official-cbr", "impact-9999")
        assert publication
        url = f"/api/requirements/official/{publication['id']}/impact"
        assert client.get(url, headers=owner, params={"org_id": org_id}).json()["state"] == "waiting_for_text"

        monkeypatch.setattr(official_editions, "fetch_official_text", lambda _: (
            "1. Внести изменения в нормативный акт.\n"
            "1.1. В Положении Банка России от 1 января 2015 года № 950-П:\n"
            "1.1.1. Подпункт 1.5 изложить в следующей редакции:\n"
            "«Иной адрес исполнительного органа юридического лица, отличный от адреса в ЕГРЮЛ, "
            "учитывается банком при наличии указанных сведений».\n"
            "2. Настоящее Указание вступает в силу по истечении 10 дней после дня официального опубликования."
        ))
        assert official_editions.import_publication(publication) == "indexed"
        assert not any(row["edition_id"] for row in db.list_review_norms(as_of=today))
        assert client.get(url, headers=owner, params={"org_id": org_id}).json()["state"] == "checking"
        assert check_published_impacts(("official-cbr",), now=datetime.now().astimezone()) == 3
        assert check_published_impacts(("official-cbr",)) == 0

        response = client.get(url, headers=owner, params={"org_id": org_id})
        assert response.status_code == 200, response.text
        payload = response.json()
        assert (payload["state"], payload["checked_documents"], payload["affected_documents"]) == ("complete", 2, 1)
        item, = payload["items"]
        assert item["id"] == bank
        match, = item["findings"]
        assert "1.1.1" in match["reference"]
        assert [(item["page_or_para"], item["clause"], item["text"]) for item in match["evidence"]] == [
            (2, "2.1", bank_clause),
        ]
        assert db.get_doc(bank)["analysis_report"] is None
        assert client.get(url, headers=outsider, params={"org_id": org_id}).status_code == 403
        assert client.get(url, headers=owner, params={"org_id": another_org}).status_code == 403
        assert "Закрытый договор" not in response.text

        assert client.delete(f"/api/documents/{bank}", headers=owner).status_code == 200
        assert db._zapros("SELECT COUNT(*) FROM review_publication_impacts WHERE doc_id = ?", (bank,), fetch="scalar") == 0
        assert client.get(url, headers=owner, params={"org_id": org_id}).json()["items"] == []


def test_insurer_requirement_keeps_its_audience_when_wording_overlaps_bank_document():
    publication = {
        "id": "insurance-test",
        "title": "Указание № 9876-У «О внесении изменений в требования к финансовой устойчивости страховщиков»",
    }
    passage, = official_rules.extract_passages(publication, (
        "1. Изложить в следующей редакции:\n"
        "«Сведения об операциях с цифровыми активами хранятся в журнале бухгалтерского учёта организации.»."
    ), tracked={})

    def fragments(title, clause):
        return [DocumentFragment(text=text, source="Демо.docx", location_kind="paragraph", page_or_para=index)
                for index, text in enumerate((title, clause), 1)]

    bank = fragments("Договор банковского счёта", passage.text)
    insurer = fragments("Договор страхования", passage.text)
    assert not official_rules.matching_fragments(passage.text, bank, passage.audience)
    assert insurer[1] in official_rules.matching_fragments(passage.text, insurer, passage.audience)
