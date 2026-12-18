"""Find potentially affected document passages when an official act is published."""

import json
import logging
import re
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

from . import db, official_editions, official_rules
from .document_analysis import _extract_fragments
from .norm_review import NORMS, _SEED_PROFILES, Norm, document_profile, official_explanation, select_evidence
from .schemas import DocumentFragment, PublicationImpact, PublicationImpactDocument, PublicationImpactMatch

logger = logging.getLogger(__name__)
_RECENT_DAYS = 90
_NO_PATTERN = re.compile("")


@lru_cache(maxsize=32)
def _provisions(publication_id: str, title: str, source_id: str, source_url: str,
                body: str, published_on: str, effective_on: str | None) -> tuple[tuple[str, Norm], ...]:
    federal = source_id == "official-pravo-federal"
    tracked = official_editions.extract_replacements(body) if federal else {}
    dated_by_article = (
        federal and not effective_on and official_editions.article_dates(body, date.fromisoformat(published_on[:10]))
    )
    passages = official_rules.extract_passages(
        {"id": publication_id, "title": title}, body, tracked=tracked, distinguish_articles=bool(dated_by_article),
    )
    norms = [
        (norm_id, replace(NORMS[norm_id], requirement=text, url=source_url))
        for norm_id, text in tracked.items()
    ]
    norms.extend(
        (official_rules.catalog_id(passage), Norm(
            passage.reference, source_url, passage.text, _NO_PATTERN, official=True, audience=passage.audience,
        ))
        for passage in passages
    )
    return tuple(norms)


def _snapshot_provisions(snapshot) -> tuple[tuple[str, Norm], ...]:
    return _provisions(snapshot["publication_id"], snapshot["title"], snapshot["source_id"], snapshot["source_url"],
                       snapshot["body"], snapshot["published_on"], snapshot["effective_on"])


def _find_impacts(
    fragments: list[DocumentFragment], norms: tuple[tuple[str, Norm], ...],
    source_links: dict[str, str],
) -> list[dict]:
    profile = document_profile(fragments)
    findings = []
    for norm_id, norm in norms:
        if not norm.official and _SEED_PROFILES[norm_id] != profile:
            continue
        evidence = select_evidence(norm, fragments)
        if evidence:
            explanation = (official_explanation(norm.requirement) if norm.official
                           else "Сверьте этот пункт с опубликованным текстом изменения.")
            findings.append(PublicationImpactMatch(
                reference=norm.reference, source_url=source_links.get(norm_id, norm.url),
                explanation=explanation, evidence=evidence,
            ).model_dump())
    return findings


def check_published_impacts(source_ids: tuple[str, ...], *, now: datetime | None = None, limit: int = 12) -> int:
    now = now or datetime.now().astimezone()
    earliest = (now.date() - timedelta(days=_RECENT_DAYS)).isoformat()
    utc = now.astimezone(timezone.utc)
    retry_at = (utc + timedelta(minutes=15)).isoformat()
    jobs = db.pending_publication_impacts(source_ids, earliest, utc.isoformat(), limit)
    snapshots = {}
    fragments_by_doc = {}
    checked = 0
    for job in jobs:
        publication_id, doc_id = job["publication_id"], job["id"]
        if publication_id not in snapshots:
            snapshot = db.publication_impact_snapshot(publication_id)
            norms = _snapshot_provisions(snapshot) if snapshot and snapshot["body"] else ()
            links = db.edition_source_links([snapshot["id"]]) if norms else {}
            snapshots[publication_id] = snapshot, norms, {norm_id: url for (_, norm_id), url in links.items()}
        snapshot, norms, source_links = snapshots[publication_id]
        if not snapshot or snapshot["id"] != job["snapshot_id"]:
            continue
        if not norms:
            db.save_publication_impact(snapshot["id"], doc_id, "[]")
            continue
        if doc_id not in fragments_by_doc:
            try:
                fragments_by_doc[doc_id] = _extract_fragments(dict(job))
            except Exception as error:
                logger.info("Не удалось прочитать документ %s для предварительной сверки (%s).",
                            doc_id, type(error).__name__)
                fragments_by_doc[doc_id] = None
        fragments = fragments_by_doc[doc_id]
        if fragments is None:
            db.save_publication_impact(snapshot["id"], doc_id, None, retry_at)
            continue

        findings = _find_impacts(fragments, norms, source_links)
        db.save_publication_impact(snapshot["id"], doc_id, json.dumps(findings, ensure_ascii=False))
        checked += 1
    return checked


def publication_impact(publication_id: str, org_id: str, limit: int, offset: int) -> PublicationImpact:
    snapshot = db.publication_impact_snapshot(publication_id)
    if not snapshot:
        return PublicationImpact(state="waiting_for_text")
    if not snapshot["body"]:
        return PublicationImpact(state="text_unavailable")
    if not _snapshot_provisions(snapshot):
        return PublicationImpact(state="no_provisions")

    counts = dict(db.publication_impact_counts(snapshot["id"], org_id))
    rows = db.publication_impact_matches(snapshot["id"], org_id, limit + 1, offset)
    pending = counts["checked_documents"] + counts["unreadable_documents"] < counts["total_documents"]
    state = "complete"
    if pending:
        earliest = (date.today() - timedelta(days=_RECENT_DAYS)).isoformat()
        state = "archived" if snapshot["published_on"] < earliest else "checking"
    return PublicationImpact(
        state=state, **counts, has_more=len(rows) > limit,
        items=[PublicationImpactDocument(
            id=row["id"], original_name=row["original_name"], findings=json.loads(row["findings"]),
        ) for row in rows[:limit]],
    )
