import json
from datetime import date

from app.schemas import DocumentCheck, DocumentFragment, LegalReference
from app.source_comparison import compare_known_editions, compare_passages


def fragment(text, paragraph):
    return DocumentFragment(
        text=text, source="Порядок обработки.docx", location_kind="paragraph", page_or_para=paragraph,
    )


def test_comparison_selects_concrete_paragraph_and_ignores_formatting():
    source = "Оператор должен завершить очередную плановую проверку в течение 15 рабочих дней после получения заявки."
    paragraphs = [
        fragment(source.upper().replace(" ", "\u00a0"), 3),
        fragment(source.replace("15", "30"), 8),
        fragment(source.replace("в течение", "(после согласования с директором) в течение"), 10),
        fragment("Проверку новой заявки проводят отделы при наличии технической возможности.", 12),
    ]
    source_url = "https://example.org/reference"
    checks = compare_passages(paragraphs, [source], source_url)
    assert [(item.status, item.evidence[0].page_or_para) for item in checks] == [
        ("needs_review", 8), ("needs_review", 10),
    ]
    assert all(item.source_url == source_url for item in checks)
    assert checks[0].requirement_text == source
    assert source not in checks[0].explanation

    saved = checks[0].model_dump(exclude={"requirement_text"})
    saved["explanation"] += f" В источнике: «{source}»."
    assert DocumentCheck.model_validate(saved) == checks[0]


def test_catalog_can_check_a_different_edition_without_program_changes(tmp_path, monkeypatch):
    path = tmp_path / "catalog.json"
    passage = "Ответственный сотрудник направляет отчёт в архив после проверки и подтверждения итоговых сведений."
    path.write_text(json.dumps([{
        "number": "75-ФЗ",
        "signed_on": "2025-03-12",
        "source_url": "https://example.org/75",
        "passages": [passage],
    }], ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("RADAR_REFERENCE_CATALOG", str(path))
    evidence = fragment(passage.replace("в архив", "в подразделение"), 6)
    reference = LegalReference(number="75-ФЗ", stated_date=date(2025, 3, 12), evidence=evidence)

    check, = compare_known_editions([evidence], [reference])
    assert check.status == "needs_review"
    assert check.evidence == [evidence]
    another_edition = reference.model_copy(update={"stated_date": date(2024, 3, 12)})
    assert compare_known_editions([evidence], [another_edition]) == []


def test_whole_passage_can_flag_a_change_at_its_boundary():
    source = "Руководитель отдела назначает ответственного исполнителя до окончания установленного срока исполнения договора."
    paragraph = fragment(source.replace("Руководитель отдела", "Сотрудник подрядчика"), 20)
    check, = compare_passages([paragraph], [source], whole_passages=True)
    assert check.evidence == [paragraph]
