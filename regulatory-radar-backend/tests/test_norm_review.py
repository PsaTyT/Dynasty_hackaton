from app.norm_review import review_norms, visible_norm_checks
from app.schemas import DocumentFragment, DocumentReport


def fragment(text, number=1):
    return DocumentFragment(text=text, page_or_para=number, location_kind="paragraph", source="test.docx")


def test_selected_norm_limits_review_and_preserves_paragraph():
    clause = fragment("Поручитель согласен отвечать за любого нового должника.", 12)
    result, = review_norms([clause], ["gk-367-3"])
    assert result.status == "needs_review"
    assert result.evidence == [clause]
    assert result.source_url.startswith("https://")


def test_missing_referenced_appendix_does_not_prove_compliance():
    clause = fragment("Поручитель согласен отвечать за любого нового должника из числа лиц, указанных в приложении № 3.")
    result, = review_norms([clause], ["gk-367-3"])
    assert result.status == "needs_review"
    assert "приложени" in result.explanation


def test_model_receives_only_candidates_and_disagreement_requires_review(monkeypatch):
    import app.norm_review as review

    clause = fragment("Поручитель согласен отвечать за любого нового должника.", 12)

    def analyze(text, chunks):
        assert "367" in text
        assert [item["text"] for item in chunks] == [clause.text]
        return {"matches": chunks, "status": "compliant", "explanation": "Модель сочла условие согласованным."}

    monkeypatch.setattr(review.ai_client, "analyze_requirement", analyze)
    result, = review_norms([fragment("Дата составления договора"), clause], ["gk-367-3"], use_model=True)
    assert result.status == "needs_review"
    assert result.method == "gigachat"
    assert result.evidence == [clause]


def test_full_context_pilot_sends_every_fragment_and_retains_evidence(monkeypatch):
    import app.norm_review as review

    header = fragment("Дата и название договора.")
    clause = fragment("Поручитель согласен отвечать за любого нового должника.", 12)

    def analyze(text, chunks):
        assert [item["text"] for item in chunks] == [header.text, clause.text]
        return {"matches": [chunks[1]], "status": "needs_review", "explanation": "Круг лиц не указан."}

    monkeypatch.setattr(review.ai_client, "analyze_requirement", analyze)
    result, = review_norms([header, clause], ["gk-367-3"], use_model=True, full_model_context=True)
    assert result.method == "gigachat"
    assert result.evidence == [clause]


def test_auto_selection_loads_catalog_and_does_not_rely_on_filename(tmp_path, monkeypatch):
    from app import db
    from app.norm_review import auto_select_norms, register_norm_catalog

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "catalog.db")
    register_norm_catalog()
    register_norm_catalog()
    fragments = [
        fragment("Договор поручительства"),
        fragment("Поручитель отвечает перед кредитором за обязательства должника. "
                 "Поручитель согласен отвечать за любого нового должника.", 2),
    ]
    selection, catalog = auto_select_norms(fragments)
    assert selection.profile == "guarantee"
    assert selection.norm_ids == ["gk-367-3"]
    assert catalog["gk-367-3"].reference == "Пункт 3 статьи 367 ГК РФ"

    db.register_review_norm({
        "id": "additional", "profile": "guarantee", "reference": "Дополнительный пункт",
        "source_url": "https://example.org", "requirement": "Проверить срок действия.",
        "candidate_pattern": "срок", "local_rule": None, "requires_evidence": 0,
    })
    selection, _ = auto_select_norms(fragments)
    assert selection.norm_ids == ["additional", "gk-367-3"]


def test_auto_selection_keeps_employment_and_unknown_profiles_separate(tmp_path, monkeypatch):
    from app import db
    from app.norm_review import auto_select_norms, register_norm_catalog, review_auto_selected_norms

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "catalog.db")
    register_norm_catalog()
    doc = [
        fragment("Трудовой договор"),
        fragment("Работник и работодатель согласовали размер оклада.", 2),
        fragment("Расчёт при увольнении производится по графику.", 3),
    ]
    selection, reviews = review_auto_selected_norms(doc, use_model=False)
    assert selection.profile == "employment"
    assert set(selection.norm_ids) == {"tk-57-pay", "tk-136-dates", "tk-140-dismissal"}
    assert {review.norm_id for review in reviews} == set(selection.norm_ids)
    unknown, catalog = auto_select_norms([fragment("Договор поставки")])
    assert (unknown.profile, unknown.norm_ids, catalog) == ("unknown", [], {})


def test_selected_result_projects_to_existing_checks_without_duplicate():
    from app.consistency_rules import inspect_consistency

    clause = fragment("Поручитель согласен отвечать за любого нового должника.")
    report = DocumentReport(
        document_id="x", document_name="test.docx", checked_at="2026-01-01",
        normative_basis_verified_on=None, scope="test", model="test", extracted_fragments=1,
        summary={}, findings=[], document_checks=inspect_consistency([clause]),
        norm_reviews=review_norms([clause], ["gk-367-3"]),
    )
    view = visible_norm_checks(report)
    assert len(view.document_checks) == 1
    assert view.document_checks[0].title == "Пункт 3 статьи 367 ГК РФ"
    assert view.document_checks[0].requirement_text == report.norm_reviews[0].requirement
    assert view.review_summary["needs_review"] == 1
    assert report.document_checks[0].rule_id == "guarantee_new_debtor"
