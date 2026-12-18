"""Read public law publications from the official portal."""

import json
import re
from html.parser import HTMLParser
from time import monotonic
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

HOST = "publication.pravo.gov.ru"
_TEXT_API = "http://actual.pravo.gov.ru:8000/api/ebpi/"
_HTTP_RETRY_WINDOW = 300
_http_until = 0.0


def publication_number(url: str) -> str | None:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return None
    if (parsed.hostname != HOST or parsed.scheme not in {"http", "https"} or parsed.username
            or parsed.password or port not in (None, 80, 443)):
        return None
    match = re.fullmatch(r"/document/(?:view/)?(\d{16})/?", parsed.path, re.I)
    if match:
        return match[1]
    if parsed.path.casefold() == "/file/pdf":
        numbers = parse_qs(parsed.query).get("eoNumber", [])
        if len(numbers) == 1 and re.fullmatch(r"\d{16}", numbers[0]):
            return numbers[0]
    return None


def read_bounded(client: httpx.Client, url: str, max_bytes: int, *, total_seconds: int = 25) -> bytes:
    deadline = monotonic() + total_seconds
    with client.stream("GET", url) as response:
        response.raise_for_status()
        data = bytearray()
        for part in response.iter_bytes():
            if monotonic() > deadline:
                raise httpx.ReadTimeout("Источник слишком долго передавал текст.", request=response.request)
            if len(data) + len(part) > max_bytes:
                raise ValueError("Публикация портала превышает допустимый размер.")
            data.extend(part)
    return bytes(data)


def get_publication(url: str, max_bytes: int) -> tuple[bytes, str]:
    """Try HTTPS, with same-host HTTP when the official TLS port times out."""
    global _http_until
    parsed = urlsplit(url)
    if (parsed.hostname != HOST or parsed.scheme not in {"http", "https"} or parsed.username
            or parsed.password or parsed.port not in (None, 80, 443)):
        raise ValueError("Неподдерживаемый адрес портала правовой информации.")
    https = parsed._replace(scheme="https", netloc=HOST, fragment="").geturl()
    http = parsed._replace(scheme="http", netloc=HOST, fragment="").geturl()
    with httpx.Client(timeout=httpx.Timeout(14, connect=4), follow_redirects=False) as client:
        if monotonic() >= _http_until:
            try:
                return read_bounded(client, https, max_bytes), https
            except httpx.ConnectTimeout:
                data = read_bounded(client, http, max_bytes)
                _http_until = monotonic() + _HTTP_RETRY_WINDOW
                return data, http
        return read_bounded(client, http, max_bytes), http


class _ActText(HTMLParser):
    _BLOCK = {"p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4"}
    _SKIP = {"head", "script", "style", "template"}

    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self.hidden += 1
        elif not self.hidden and tag in self._BLOCK:
            self.parts.append("\n")
        elif not self.hidden and tag == "sup":
            self.parts.append("^")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self.hidden:
            self.hidden -= 1
        elif not self.hidden and tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)

    def text(self) -> str:
        return "\n".join(line for row in "".join(self.parts).splitlines() if (line := " ".join(row.split())))


def original_text(number: str, *, max_chars: int) -> str | None:
    if not re.fullmatch(r"\d{16}", number):
        raise ValueError("Некорректный номер опубликования.")
    query = urlencode({"bpa": "ebpi", "t": json.dumps({"pnum": number, "ttl": 2})})
    with httpx.Client(timeout=httpx.Timeout(12, connect=4), follow_redirects=False) as client:
        record = json.loads(read_bounded(client, f"{_TEXT_API}redactions/?{query}", 512_000))
        if not isinstance(record, dict) or record.get("error") or not isinstance(record.get("redactions"), list):
            return None
        variants = [item["redid"] for item in record["redactions"] if isinstance(item, dict)
                    and item.get("redinitial") is True
                    and type(item.get("redid")) is int and item["redid"] > 0]
        if len(variants) != 1:
            return None
        query = urlencode({"bpa": "ebpi", "ttl": 2, "t": variants[0]})
        version = json.loads(read_bounded(
            client, f"{_TEXT_API}redtext?{query}", 5 * 1024 * 1024, total_seconds=55,
        ))
    if not isinstance(version, dict) or version.get("error") or not isinstance(version.get("redtext"), str):
        return None
    parser = _ActText()
    parser.feed(version["redtext"])
    parser.close()
    text = parser.text()
    if len(text) > max_chars:
        raise ValueError("Текст правового акта превышает допустимый размер.")
    return text
