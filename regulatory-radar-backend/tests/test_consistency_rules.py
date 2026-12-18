from app.consistency_rules import inspect_consistency, refresh_consistency_checks
from app.schemas import DocumentCheck, DocumentFragment


def make_fragments(*paragraphs):
    return [
        DocumentFragment(text=text, source="Условия.docx", location_kind="paragraph", page_or_para=number)
        for number, text in enumerate(paragraphs, 1)
    ]


def test_inherited_actor_and_recipient_disagree_with_another_clause():
    fragments = make_fragments(
        "1.2. Арендатор направляет арендодателю уведомление о ремонте согласно приложению № 3.",
        "7.1. Арендатор обязан:",
        "7.1.1. Представлять уведомление о ремонте арендатору согласно приложению № 3.",
        "7.2. Адреса сторон.",
    )
    finding, = inspect_consistency(fragments)
    assert finding.rule_id == "delivery_recipient"
    assert finding.status == "inconsistency"
    assert finding.evidence == [fragments[2], fragments[0]]


def test_bidirectional_workflow_and_distinct_objects_do_not_trigger():
    fragments = make_fragments(
        "1.1. Поставщик направляет покупателю акт осмотра по приложению № 2.",
        "1.2. Покупатель направляет поставщику подписанный акт осмотра по приложению № 2.",
        "1.3. Поставщик направляет поставщику акт осмотра по приложению № 7.",
    )
    assert inspect_consistency(fragments) == []


def test_different_nonself_recipients_flag_for_review_but_not_conditional_copy():
    fragments = make_fragments(
        "1.1. Исполнитель направляет уведомление о ремонте заказчику по приложению № 3.",
        "1.2. Исполнитель направляет уведомление о ремонте поставщику по приложению № 3.",
    )
    finding, = inspect_consistency(fragments)
    assert finding.status == "needs_review"
    alternate = make_fragments(
        fragments[0].text,
        "1.2. Исполнитель по запросу направляет уведомление о ремонте поставщику по приложению № 3.",
    )
    assert inspect_consistency(alternate) == []


def test_equipment_in_duties_matches_specialization_and_ignores_prohibitions():
    fragments = make_fragments(
        "Работника принимают на должность водителя легкового автомобиля.",
        "В обязанности входит парковка легкового автомобиля на территории организации.",
        "Работнику запрещается управлять экскаватором.",
        "По окончании смены выполнить постановку погрузчика в гараж.",
    )
    finding, = inspect_consistency(fragments)
    assert finding.rule_id == "vehicle_duty"
    assert finding.evidence == [fragments[3], fragments[0]]


def test_final_pay_flags_delayed_deadlines_and_allows_lawful_exception():
    header = "Работодатель и работник заключили настоящий трудовой договор."
    compliant = (
        "Окончательный расчёт производится в день увольнения. "
        "Если в день увольнения работник не работал, суммы выплачиваются не позднее "
        "следующего дня после предъявления требования о расчёте."
    )
    assert inspect_consistency(make_fragments(header, compliant)) == []
    fragments = make_fragments(
        header,
        "При увольнении окончательный расчёт производится по обычному графику.",
        "Выплата причитающихся сумм производится в течение пяти рабочих дней после расторжения трудового договора.",
    )
    findings = inspect_consistency(fragments)
    assert [finding.rule_id for finding in findings] == ["dismissal_pay", "dismissal_pay"]
    assert [finding.evidence[0].page_or_para for finding in findings] == [2, 3]
    assert all(finding.source_url for finding in findings)


def test_same_rules_requires_a_payroll_schedule_in_context():
    header = "Работодатель и работник заключили настоящий трудовой договор."
    assert inspect_consistency(make_fragments(
        header, "При увольнении начисление заработной платы производится по тем же правилам.",
    )) == []
    fragments = make_fragments(
        header,
        "Заработная плата выплачивается два раза в месяц.",
        "При увольнении заработная плата выплачивается по тем же правилам.",
        "При увольнении заработная плата выплачивается по тем же правилам, но в день увольнения.",
    )
    finding, = inspect_consistency(fragments)
    assert finding.evidence == [fragments[2]]


def test_commercial_termination_is_not_treated_as_dismissal():
    assert inspect_consistency(make_fragments(
        "Работодателем заказчика получен акт.",
        "Окончательный расчёт производится в течение пяти дней после расторжения договора поставки.",
    )) == []


def test_missing_prices_and_rates_require_review_even_when_units_are_present():
    fragments = make_fragments(
        "Общая стоимость поставки с учётом НДС составляет [указать сумму] руб. 40 коп.",
        "Уплата процентов за пользование займом производится в размере … % годовых.",
        "Работнику устанавливается должностной оклад в размере __ рублей.",
        "После повышения процентная ставка составляет 19,5 % годовых.",
        "Цена договора составляет 12 500 (_________) рублей, НДС: ___.",
        "При беспроцентном займе процентная ставка составляет 0 %.",
    )
    findings = inspect_consistency(fragments)
    assert [(finding.rule_id, finding.evidence[0].page_or_para) for finding in findings] == [
        ("missing_contract_price", 1), ("missing_interest_rate", 2), ("missing_wage_rate", 3),
    ]
    assert all(finding.status == "needs_review" for finding in findings)


def test_empty_price_cell_is_distinct_from_a_populated_cell():
    first, second = make_fragments("Цена соглашения | | руб.", "Цена соглашения | 240 | руб.")
    table = [item.model_copy(update={"location_kind": "table"}) for item in (first, second)]
    finding, = inspect_consistency(table)
    assert finding.rule_id == "missing_contract_price"
    assert finding.evidence == [table[0]]


def test_guarantee_with_unresolved_options_is_flagged_but_explicit_choice_resolves_it():
    clauses = (
        "Полное поручительство",
        "Поручитель несёт полную ответственность за обязательства заёмщика.",
        "Частичное поручительство",
        "Поручитель отвечает в пределах 300 000 рублей.",
    )
    fragments = make_fragments(*clauses)
    finding, = inspect_consistency(fragments)
    assert finding.rule_id == "guarantee_scope"
    assert finding.status == "needs_review"
    assert finding.evidence == fragments
    assert inspect_consistency(make_fragments(*clauses, "Стороны выбрали частичное поручительство.")) == []


def test_guarantee_for_separate_guarantors_and_full_debt_with_a_single_cap_are_valid():
    assert inspect_consistency(make_fragments(
        "Поручитель № 1 несёт полную ответственность.",
        "Поручитель № 2 отвечает в пределах 300 000 рублей.",
        "Поручитель полностью отвечает за обязательство в пределах суммы 300 000 рублей.",
    )) == []


def test_local_field_replaces_duplicate_without_removing_a_broader_finding():
    wage, another = make_fragments("Тарифная ставка составляет ___ руб.", "Дата подписания ___")
    existing = DocumentCheck(
        category="missing_field", status="needs_review", title="Не указано значение тарифной ставки",
        explanation="Проверить заполнение.", evidence=[wage],
    )
    broader = existing.model_copy(update={"title": "Не заполнены условия и дата", "evidence": [wage, another]})
    checks = refresh_consistency_checks([existing, broader], [wage, another])
    assert checks[0] == broader
    assert len(checks) == 2
    assert checks[1].rule_id == "missing_wage_rate"


def test_monthly_payment_and_stage_acceptance_are_compared():
    clauses = (
        "Услуги оплачиваются раз в месяц после подписания акта сдачи-приёмки по приложению № 2.",
        "Акт сдачи-приёмки оформляется по завершении каждого этапа по приложению № 2.",
    )
    fragments = make_fragments(*clauses)
    finding, = inspect_consistency(fragments)
    assert finding.rule_id == "payment_acceptance_schedule"
    assert finding.status == "needs_review"
    assert finding.evidence == fragments
    assert not inspect_consistency(make_fragments(*clauses, "Каждый календарный месяц является отдельным этапом."))
    assert not inspect_consistency(make_fragments(clauses[0], clauses[1].replace("№ 2", "№ 8")))


def test_wage_date_range_differs_from_an_earnings_period_and_fixed_payday():
    fragments = make_fragments(
        "Работодатель и работник заключили трудовой договор.",
        "Заработная плата за период с 1 по 15 число выплачивается 25 числа.",
        "Зарплата перечисляется 10 и 25 числа каждого месяца.",
        "Зарплата выплачивается с 8-го по 12-е число.",
    )
    finding, = inspect_consistency(fragments)
    assert finding.rule_id == "payroll_date_range"
    assert finding.evidence == [fragments[3]]


def test_blanket_consent_to_debt_transfer_requires_review():
    for clause in (
        "Поручитель согласен отвечать за каждого нового должника.",
        "Поручитель даёт согласие на сохранение поручительства при переводе долга на любое третье лицо.",
    ):
        fragment, = make_fragments(clause)
        finding, = inspect_consistency([fragment])
        assert finding.rule_id == "guarantee_new_debtor"
        assert finding.status == "needs_review"
        assert finding.evidence == [fragment]
        assert finding.source_url


def test_debt_transfer_with_identified_group_or_no_consent_is_not_flagged():
    assert not inspect_consistency(make_fragments(
        "Поручитель согласен отвечать за любого нового должника из числа организаций, перечисленных в приложении № 3.",
        "Поручитель не даёт согласия отвечать за любого нового должника.",
    ))
    assert not inspect_consistency(make_fragments(
        "Поручитель согласен отвечать за любого нового должника.",
        "Круг таких лиц определяется приложением № 3.",
    ))
