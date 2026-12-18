"""Compare passages against a reference edition identified by its number and date."""
import json
import logging
import os
import re
import unicodedata
from collections import defaultdict
from datetime import date
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator

from .schemas import DocumentCheck, DocumentFragment, LegalReference

logger = logging.getLogger(__name__)
_WORDS = re.compile(r"\d+(?:[.,]\d+)?|[^\W\d_]+|[%‰№§≤≥]", re.UNICODE)
_ANCHOR_WORDS = 3
_MAX_FINDINGS = 40


class ReferenceEdition(BaseModel):
    number: str
    signed_on: date
    source_url: str
    passages: list[str] = Field(max_length=200)

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, value: str) -> str:
        url = urlsplit(value)
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError("Укажите HTTPS-ссылку на публикацию.")
        return value


def tokens(text: str) -> tuple[str, ...]:
    return tuple(_WORDS.findall(unicodedata.normalize("NFKC", text).casefold().replace("ё", "е")))


@lru_cache(maxsize=4)
def _read_catalog(path: Path, _mtime: int, _size: int) -> tuple[ReferenceEdition, ...]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or len(raw) > 500:
        raise ValueError("Ожидается список из не более 500 редакций.")
    return tuple(ReferenceEdition.model_validate(edition) for edition in raw)


def _catalog() -> tuple[ReferenceEdition, ...]:
    configured = os.getenv("RADAR_REFERENCE_CATALOG")
    paths = [Path(__file__).with_name("reference_editions.json")]
    if configured:
        paths.append(Path(configured).expanduser())
    editions = {}
    for path in paths:
        try:
            info = path.stat()
            if info.st_size > 2_000_000:
                raise ValueError("Каталог источников слишком велик.")
            for edition in _read_catalog(path, info.st_mtime_ns, info.st_size):
                editions[(edition.number, edition.signed_on)] = edition
        except (OSError, ValueError) as error:
            logger.warning("Каталог источников %s недоступен (%s).", path.name, type(error).__name__)
    return tuple(editions.values())


def compare_passages(
    fragments: list[DocumentFragment], passages: list[str], source_url: str | None = None,
    *, whole_passages: bool = False,
) -> list[DocumentCheck]:
    """Compare strongly anchored quotations while ignoring punctuation and layout."""
    lookup = defaultdict(list)
    grouped = defaultdict(list)
    for fragment in fragments:
        key = (fragment.source, fragment.location_kind, fragment.page_or_para, fragment.clause)
        grouped[key].append(fragment)
    for group in grouped.values():
        fragment = group[0]
        if len(group) > 1:
            fragment = fragment.model_copy(update={"text": " ".join(chunk.text for chunk in group)})
        words = tokens(fragment.text)
        for start in range(len(words) - _ANCHOR_WORDS + 1):
            lookup[words[start:start + _ANCHOR_WORDS]].append((fragment, words, start))

    checks = []
    seen = set()
    compared = set()
    for passage in passages:
        expected = tokens(passage)
        if expected in compared or not 9 <= len(expected) <= 220:
            continue
        compared.add(expected)
        head, tail = expected[:_ANCHOR_WORDS], expected[-_ANCHOR_WORDS:]
        candidates_by_location = defaultdict(list)
        head_hits = lookup.get(head, ())
        for fragment, actual, start in head_hits if len(head_hits) <= 128 else ():
            first_end = start + max(2 * _ANCHOR_WORDS, len(expected) // 2) - _ANCHOR_WORDS
            last_end = min(len(actual) - _ANCHOR_WORDS, start + len(expected) * 2)
            located = [
                actual[start:end + _ANCHOR_WORDS]
                for end in range(first_end, last_end + 1)
                if actual[end:end + _ANCHOR_WORDS] == tail
            ]
            key = (fragment.source, fragment.location_kind, fragment.page_or_para, fragment.clause)
            if located:
                candidates_by_location[key].append((fragment, located))
        if whole_passages:
            midpoint = len(expected) // 2
            interior = expected[midpoint - 1:midpoint - 1 + _ANCHOR_WORDS]
            interior_hits = lookup.get(interior, ())
            for fragment, actual, _ in interior_hits if len(interior_hits) <= 128 else ():
                key = (fragment.source, fragment.location_kind, fragment.page_or_para, fragment.clause)
                if key not in candidates_by_location and 0.75 <= len(actual) / len(expected) <= 1.3:
                    candidates_by_location[key].append((fragment, [actual]))
        for key, matches in candidates_by_location.items():
            fragment = matches[0][0]
            candidates = list(dict.fromkeys(candidate for _, group in matches for candidate in group))
            if not candidates or expected in candidates:
                continue
            matcher = max(
                (SequenceMatcher(None, expected, candidate, autojunk=False) for candidate in candidates),
                key=lambda candidate: candidate.ratio(),
            )
            if matcher.ratio() < 0.72:
                continue
            finding_key = (*key, expected)
            if finding_key in seen:
                continue
            seen.add(finding_key)
            expected_excerpt = " ".join(passage.split())
            explanation = "Сверьте этот фрагмент и редакцию документа."
            if not source_url:
                explanation += f" В источнике: «{expected_excerpt}»."
            checks.append(DocumentCheck(
                category="reference",
                status="needs_review",
                title="Формулировка отличается от источника",
                explanation=explanation,
                evidence=[fragment],
                source_url=source_url,
                requirement_text=expected_excerpt if source_url else None,
            ))
            if len(checks) >= _MAX_FINDINGS:
                return checks
    return checks


def compare_known_editions(
    fragments: list[DocumentFragment], references: list[LegalReference],
) -> list[DocumentCheck]:
    return [
        check
        for edition in matching_editions(references)
        for check in compare_passages(fragments, edition.passages, edition.source_url)
    ]


def matching_editions(references: list[LegalReference]) -> list[ReferenceEdition]:
    identities = {(ref.number, ref.stated_date) for ref in references if ref.stated_date}
    if not identities:
        return []
    return [edition for edition in _catalog() if (edition.number, edition.signed_on) in identities]
