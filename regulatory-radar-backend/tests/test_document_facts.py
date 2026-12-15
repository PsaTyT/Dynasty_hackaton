from datetime import date
from struct import pack, pack_into

import pytest

from app.document_facts import confirm_calendar_match, inspect_facts
from app.legacy_word import _read_main_story, _visible_text
from app.schemas import DocumentFragment


def test_verifies_dates_without_confusing_the_start_and_end_dates():
    fragment = DocumentFragment(
        text=(
            "С 20.10.2021 по 31.03.2027. Дата акта 31.02.2022. "
            "Федеральный закон от «05» апреля 2013 года № 44-ФЗ."
        ),
        source="contract.doc", location_kind="paragraph", page_or_para=4,
    )
    dates, references, checks = inspect_facts([fragment])
    assert [value.normalized for value in dates] == [
        date(2021, 10, 20), date(2027, 3, 31), None, date(2013, 4, 5),
    ]
    assert references[0].official_date == date(2013, 4, 5)
    assert [(check.category, check.status) for check in checks] == [
        ("date", "inconsistency"), ("reference", "match"),
    ]


def test_date_matches_require_two_genuine_quotes_of_the_same_date():
    snippets = ["Начало работ — 20.10.2021.", "Дата начала — 20 октября 2021 года."]
    assert confirm_calendar_match(["20.10.2021", "20 октября 2021"], snippets)
    assert not confirm_calendar_match(["20.10.2021", "21 октября 2021"], snippets)
    assert not confirm_calendar_match(["20.10.2021", "21 октября 2021"], [
        snippets[0], "Дата окончания — 21 октября 2021 года.",
    ])


def test_checks_only_same_year_law_and_resolves_date_on_previous_line():
    paragraphs = [
        "23 июня 2016 года", "№ 191-ФЗ",
        "Федеральный закон от 7 августа 2002 года № 115-ФЗ",
        "Федеральный закон № 218-ФЗ от 30.12.2004",
    ]
    fragments = [
        DocumentFragment(text=text, source="law.docx", location_kind="paragraph", page_or_para=index)
        for index, text in enumerate(paragraphs, 1)
    ]
    _, refs, checks = inspect_facts(fragments)
    assert refs[0].official_date == date(2016, 6, 23)
    assert refs[1].official_date is None
    assert refs[2].official_date == date(2004, 12, 30)
    assert [check.status for check in checks] == ["match", "match"]


def test_legacy_word_piece_table_reads_only_main_story():
    data = bytearray(128)
    data[32:35] = b"DOC"
    data[60:64] = "Да".encode("utf-16-le")
    plc = bytearray(pack("<III", 0, 3, 5) + bytes(16))
    pack_into("<I", plc, 14, 0x40000000 | 64)
    pack_into("<I", plc, 22, 60)
    clx = b"\x01\x01\x00\x00\x02" + pack("<I", len(plc)) + plc
    assert _read_main_story(data, clx, 0, len(clx), 4) == "DOCД"
    assert _visible_text("Контракт \x13DATE\x1420.10.2021\x15") == "Контракт 20.10.2021"
    with pytest.raises(ValueError, match="за границы"):
        _read_main_story(data[:62], clx, 0, len(clx), 5)
