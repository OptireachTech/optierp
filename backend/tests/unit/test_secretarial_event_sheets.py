"""Unit: the event-form data sheets (workbench plan 2.2). Law read on 25 December 2026."""

from datetime import date
from types import SimpleNamespace

from app.services.secretarial import event_sheets, form_data
from app.services.secretarial.events import EVENT_RULES, event_code


def test_every_event_form_has_a_sheet():
    assert set(event_sheets.FORMS) == {"DIR-12", "INC-22", "CHG-1", "CHG-4", "MGT-14", "PAS-3", "SH-7"}
    assert set(event_sheets.FORMS) - {"PAS-3"} <= set(EVENT_RULES), "PAS-3 is prepared by the allotment, not the calendar"
    assert not set(event_sheets.FORMS) & set(form_data.SUPPORTED)


def test_the_sheet_finds_its_source_from_the_row_code():
    code = event_code("DIR-12", date(2026, 7, 15), "0f3c2a91-1111-2222-3333-444455556666a")
    assert event_sheets.source_key(code) == (date(2026, 7, 15), "0f3c2a91")
    assert event_sheets.source_key("MGT-14:20261120") == (date(2026, 11, 20), None), "raised by hand: no source"


def test_a_private_placement_is_returned_in_fifteen_days_and_other_allotments_in_thirty():
    """s.42(8): "within fifteen days from the date of the allotment"; Rule 12(1) of the Prospectus and
    Allotment Rules: "within thirty days thereafter"."""
    pp = SimpleNamespace(event_type="private_placement", allotted_on=date(2026, 6, 24))
    rights = SimpleNamespace(event_type="right_issue", allotted_on=date(2026, 6, 24))
    assert event_sheets.pas3_due(pp) == (date(2026, 7, 9), "Fifteen days from the allotment (s.42(8)).")
    assert event_sheets.pas3_due(rights)[0] == date(2026, 7, 24)
    # Rule 13(1) of the Share Capital Rules: a preferential issue "should also comply with conditions laid
    # down in section 42", including s.42(8).
    pref_due, why = event_sheets.pas3_due(SimpleNamespace(event_type="preferential_allotment", allotted_on=date(2026, 6, 24)))
    assert pref_due == date(2026, 7, 9) and "Rule 13(1)" in why
    assert event_sheets.pas3_due(SimpleNamespace(event_type="right_issue", allotted_on=None))[0] is None


def test_the_previous_office_is_read_back_from_the_row_note():
    note = ("Registered office changed. Raised by change of the registered office on 2026-12-01; due within 30 days "
            f"(s.12(4)). {event_sheets.PREVIOUS_OFFICE}12 Old Road, Pune, 411001{event_sheets.PREVIOUS_OFFICE_END}")
    assert event_sheets.previous_office(note) == "12 Old Road, Pune, 411001"
    assert event_sheets.previous_office("Registered office changed.") is None


def test_mgt14_names_the_clause_of_s117_3():
    item = SimpleNamespace(resolution_kind="special", title="Alter the articles")
    assert event_sheets._mgt14_clause(item, None, None)[0] == "s.117(3)(a): special resolution"
    board = SimpleNamespace(resolution_kind="board", title="Term loan")
    clause, src = event_sheets._mgt14_clause(
        board, None, "Filing of resolutions — Board resolution (s.117(3)(g); read from its wording as s.179(3)(d), confirm): Term loan")
    assert clause == "s.117(3)(g); read from the wording, confirm" and src == "Calendar row"
