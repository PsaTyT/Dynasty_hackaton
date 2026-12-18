import json
from time import time
from uuid import UUID

import httpx
import pytest


@pytest.fixture
def ai(monkeypatch):
    from app import ai_client

    monkeypatch.setattr(ai_client, "AI_API_KEY", "fake-key")
    monkeypatch.setattr(ai_client, "AI_BASE_URL", "https://api.giga.chat/v1")
    monkeypatch.setattr(ai_client, "AI_MODEL", "GigaChat-2-Pro")
    monkeypatch.setattr(ai_client, "AI_SCOPE", "GIGACHAT_API_PERS")
    monkeypatch.setattr(ai_client, "_cached_token", None)
    return ai_client


def _completion(match_ids):
    content = {
        "matched_chunk_ids": match_ids,
        "explanation": "Срок превышен.",
        "problems": ["Срок ответа"],
        "status": "must_change",
        "recommendations": ["Уточнить срок в регламенте."],
    }
    return httpx.Response(200, json={
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(content)}}],
    })


def test_sends_oauth_and_model_requests_and_reuses_token(ai, monkeypatch):
    requests = []
    chunks = [{"text": "30 рабочих дней", "source": "demo.docx", "page_or_para": 3}]

    def respond(request):
        requests.append(request)
        if str(request.url) == ai.OAUTH_URL:
            assert request.headers["Authorization"] == "Basic fake-key"
            assert UUID(request.headers["RqUID"]).version == 4
            assert request.content == b"scope=GIGACHAT_API_PERS"
            return httpx.Response(200, json={"access_token": "token", "expires_at": int((time() + 1800) * 1000)})
        assert str(request.url) == "https://api.giga.chat/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer token"
        body = json.loads(request.content)
        assert body["model"] == "GigaChat-2-Pro"
        assert body["response_format"]["type"] == "json_schema"
        assert json.loads(body["messages"][1]["content"])["chunks"] == [{"id": 0, "text": chunks[0]["text"]}]
        return _completion([0, 0])

    monkeypatch.setattr(ai, "_open_session", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    for _ in range(2):
        result = ai.analyze_requirement("15 рабочих дней", chunks)
        assert result["status"] == "must_change"
        assert result["matches"] == chunks
    assert len(requests) == 3


def test_refreshes_rejected_token_and_retries_a_temporary_error(ai, monkeypatch):
    tokens_issued = []
    delays = []
    model_responses = iter([httpx.Response(401), httpx.Response(503), _completion([])])

    def respond(request):
        if str(request.url) == ai.OAUTH_URL:
            token = f"token-{len(tokens_issued) + 1}"
            tokens_issued.append(token)
            return httpx.Response(200, json={"access_token": token, "expires_at": int(time() + 1800)})
        assert request.headers["Authorization"] == f"Bearer {tokens_issued[-1]}"
        return next(model_responses)

    monkeypatch.setattr(ai, "_open_session", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    monkeypatch.setattr(ai, "sleep", delays.append)
    result = ai.analyze_requirement("15 рабочих дней", [])

    assert result["status"] == "insufficient_data"
    assert tokens_issued == ["token-1", "token-2"]
    assert delays == [1]


def test_rejects_model_reference_to_an_unknown_chunk(ai, monkeypatch):
    def respond(request):
        if str(request.url) == ai.OAUTH_URL:
            return httpx.Response(200, json={"access_token": "token", "expires_at": int(time() + 1800)})
        return _completion([-1])

    monkeypatch.setattr(ai, "_open_session", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    with pytest.raises(ai.GigaChatError, match="отсутствующий фрагмент"):
        ai.analyze_requirement("15 рабочих дней", [{"text": "30 рабочих дней"}])


def test_missing_key_makes_no_request(ai, monkeypatch):
    monkeypatch.setattr(ai, "AI_API_KEY", "")
    with pytest.raises(ai.GigaChatError, match="AI_API_KEY"):
        ai.analyze_requirement("15 рабочих дней", [])


def test_document_review_rejects_unsupported_law_and_date_matches(ai, monkeypatch):
    chunks = [
        {"text": "Маршрут 648 начинает работу 07 февраля 2022 года.", "source": "contract.doc", "page_or_para": 1},
        {"text": "Маршрут 803 начинает работу 21 февраля 2022 года.", "source": "contract.doc", "page_or_para": 2},
    ]
    content = {
        "document_type": "Контракт", "topic": "Маршруты", "summary": "Работы по двум маршрутам.",
        "normative_profile": "none",
        "checks": [
            {
                "category": "date", "status": "match", "title": "Даты совпадают",
                "explanation": "Совпадают даты начала.",
                "fragment_ids": [0, 1], "compared_dates": ["07 февраля 2022", "21 февраля 2022"],
            },
            {
                "category": "terms", "status": "match", "title": "График соответствует законодательству",
                "explanation": "График соответствует закону.", "fragment_ids": [0, 1], "compared_dates": [],
            },
            {
                "category": "date", "status": "inconsistency", "title": "Разные даты начала по маршрутам",
                "explanation": "Необходимо проверить обоснованность разных дат.",
                "affected_areas": ["Планирование работ", "Планирование работ"],
                "consequence": "Команды могут использовать разные даты начала.",
                "fragment_ids": [0, 1], "compared_dates": [],
            },
        ],
    }

    def respond(request):
        if str(request.url) == ai.OAUTH_URL:
            return httpx.Response(200, json={"access_token": "token", "expires_at": int(time() + 1800)})
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(content)}}],
        })

    monkeypatch.setattr(ai, "_open_session", lambda: httpx.Client(transport=httpx.MockTransport(respond)))
    check, = ai.inspect_document(chunks)["checks"]
    assert (check["status"], check["title"]) == ("needs_review", "Разные даты начала по маршрутам")
    assert check["evidence"] == chunks
    assert check["impact"] == {
        "areas": ["Планирование работ"],
        "consequences": "Команды могут использовать разные даты начала.",
    }
