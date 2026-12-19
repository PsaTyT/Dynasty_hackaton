import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app import db, monitoring, official_editions, pravo
from test_official_editions import setup_catalog


def install_transport(monkeypatch, handler):
    client_class = httpx.Client
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(pravo.httpx, "Client", lambda **kwargs: client_class(transport=transport, **kwargs))


def test_both_portal_feeds_save_items_when_tls_port_times_out(tmp_path, monkeypatch):
    setup_catalog(tmp_path, monkeypatch)
    monkeypatch.setattr(pravo, "_http_until", 0)
    requests = []
    numbers = {"president": "0001202609010001", "government": "0001202609010002"}

    def handler(request):
        requests.append(str(request.url))
        if request.url.scheme == "https":
            raise httpx.ConnectTimeout("TLS port unavailable", request=request)
        number = numbers[request.url.params["block"]]
        return httpx.Response(200, content=f"""<rss><channel><item>
          <title>Проверочная публикация</title>
          <guid>http://publication.pravo.gov.ru/document/{number}</guid>
          <link>http://publication.pravo.gov.ru/document/{number}</link>
          <pubDate>Tue, 01 Sep 2026 10:00:00 +0300</pubDate>
          </item></channel></rss>""".encode())

    install_transport(monkeypatch, handler)
    for source, number in zip(("official-pravo-federal", "official-pravo-government"), numbers.values()):
        assert monitoring.check_source(source)["created"] == 1
        assert monitoring.check_source(source)["created"] == 0
        assert db.get_source(source)["last_status"] == "ok"
        publication = db.get_requirement_by_source(source, number)
        assert publication["published_at"] == "2026-09-01"
    assert [urlsplit(url).scheme for url in requests] == ["https", "http", "http", "http", "http"]


def test_portal_uses_published_original_text_not_later_redaction(monkeypatch):
    seen = []

    def handler(request):
        query = parse_qs(urlsplit(str(request.url)).query)
        if request.url.path.endswith("/redactions/"):
            assert json.loads(query["t"][0]) == {"pnum": "0001202609010001", "ttl": 2}
            return httpx.Response(200, json={"redactions": [
                {"redid": 32, "redofficial": True, "redinitial": False, "hascontent": True},
                {"redid": 31, "redofficial": True, "redinitial": True, "hascontent": True},
            ]})
        seen.append(query["t"][0])
        return httpx.Response(200, json={"redtext": (
            "<html><head><style>Искажённые данные</style></head><body>"
            "<p>1. Установить особый порядок расчета неустойки по договорам "
            "участия в долевом строительстве при нарушении срока передачи объектов недвижимости.</p>"
            "<p>2. Настоящее постановление вступает в силу со дня его официального опубликования.</p>"
            "</body></html>"
        )})

    install_transport(monkeypatch, handler)
    publication = official_editions.fetch_official_text("http://publication.pravo.gov.ru/document/0001202609010001")
    assert publication.source_url == "http://publication.pravo.gov.ru/document/0001202609010001"
    assert seen == ["31"]
    assert "\n2. Настоящее постановление" in publication.body
    assert "Искажённые данные" not in publication.body


def test_failed_certificate_does_not_downgrade_portal_connection(monkeypatch):
    monkeypatch.setattr(pravo, "_http_until", 0)
    requests = []

    def handler(request):
        requests.append(request.url.scheme)
        raise httpx.ConnectError("certificate verify failed", request=request)

    install_transport(monkeypatch, handler)
    with pytest.raises(httpx.ConnectError):
        pravo.get_publication("https://publication.pravo.gov.ru/api/rss?block=government", max_bytes=1024)
    assert requests == ["https"]
