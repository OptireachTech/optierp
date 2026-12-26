"""The secretarial audit workbench's checks (workbench plan 3.1), without a database.

Each test names the provision it holds the check to. The records answer what they can; what they cannot
is "cannot tell" or an open question for the auditor, never a pass.
"""

import json
import pathlib
from datetime import UTC, date, datetime
from types import SimpleNamespace

from app.services.secretarial import audit_workbench as aw

SEED = pathlib.Path(__file__).resolve().parents[2] / "data" / "seeds" / "secretarial_content_packs.json"
START, END = date(2025, 4, 1), date(2026, 3, 31)


def _meeting(day: date, **extra):
    values = {
        "id": f"m-{day.isoformat()}", "meeting_type": "board", "serial_no": None,
        "held_at": datetime(day.year, day.month, day.day, 5, 30, tzinfo=UTC),
        "notice_due_on": None, "notice_sent_on": None, "shorter_notice": False, "quorum_met": None,
        "minutes_signed_due_on": None, "minutes_signed_on": None, "minutes_entry_no": None,
    }
    values.update(extra)
    return SimpleNamespace(**values)


def _entity(entity_class="private"):
    return SimpleNamespace(entity_class=entity_class, is_listed=False, cin=None, fy_end_mmdd="0331")


def _count(days, regime="four", before=None):
    return aw._board_count(_entity(), [_meeting(d) for d in days], _meeting(before) if before else None, START, END, regime)


def test_four_meetings_never_more_than_120_days_apart_comply():
    """s.173(1): at least four board meetings a year, not more than 120 days between two consecutive ones."""
    check = _count([date(2025, 4, 20), date(2025, 7, 30), date(2025, 11, 10), date(2026, 3, 1)], before=date(2025, 1, 15))
    assert check.result == aw.COMPLIED
    assert "s.173(1)" in check.law_ref


def test_a_gap_over_120_days_or_fewer_than_four_meetings_does_not_comply():
    """s.173(1). The gap is counted from the last meeting of the previous year and to the year end."""
    check = _count([date(2025, 5, 10), date(2025, 8, 20), date(2025, 12, 20)], before=date(2025, 2, 1))
    assert check.result == aw.NOT_COMPLIED
    assert "3 board meeting(s) held; s.173(1) asks for at least four" in check.finding
    assert "122 days between the meetings of 20 Aug 2025 and 20 Dec 2025" in check.finding
    assert "98 days" not in check.finding, "1 Feb to 10 May is within 120 days"


def test_without_the_size_figures_the_count_cannot_be_settled():
    """s.173(5) lets a small company hold one meeting in each half of the calendar year; whether it is small
    needs its paid-up capital and the preceding year's turnover (s.2(85))."""
    check = _count([date(2025, 5, 10), date(2025, 11, 10)], regime="unknown")
    assert check.result == aw.CANNOT_TELL
    assert "s.173(5)" in check.finding


def test_a_small_company_needs_one_meeting_in_each_half_at_least_ninety_days_apart():
    """s.173(5): one board meeting in each half of a calendar year, the gap between the two not less than
    ninety days. A half-year only partly inside the financial year cannot be judged from this year alone."""
    ok = _count([date(2025, 5, 10), date(2025, 9, 1), date(2026, 2, 1)], regime="two")
    assert ok.result == aw.COMPLIED, ok.finding
    close = _count([date(2025, 5, 10), date(2025, 8, 1)], regime="two")
    assert close.result == aw.NOT_COMPLIED
    assert "only 83 days between" in close.finding
    extra = _count([date(2025, 5, 10), date(2025, 9, 1), date(2025, 9, 20), date(2026, 2, 1)], regime="two")
    assert extra.result == aw.COMPLIED, "a third meeting close to another does not break the ninety days"
    gap = _count([date(2025, 5, 10), date(2026, 2, 1)], regime="two")
    assert gap.result == aw.NOT_COMPLIED and "no board meeting in the half-year 01 Jul 2025 to 31 Dec 2025" in gap.finding
    partial = _count([date(2025, 7, 10), date(2025, 12, 1)], regime="two")
    assert partial.result == aw.CANNOT_TELL, "January to June 2025 is mostly in the previous financial year"


def test_a_sole_director_opc_has_no_meeting_count():
    """Proviso to s.173(5): neither that sub-section nor s.174 applies to a One Person Company with only one
    director; s.122(4): the director's resolutions are entered in the minute book."""
    check = aw._board_count(_entity("opc"), [_meeting(date(2025, 6, 1))], None, START, END, "opc_sole")
    assert check.result == aw.NOT_APPLICABLE and "s.122(4)" in check.law_ref


def test_a_section_8_company_is_not_held_to_four_meetings():
    check = aw._board_count(_entity("section8"), [], None, START, END, "section8")
    assert check.result == aw.CANNOT_TELL and "5 June 2015" in check.finding


def test_the_notice_check_reads_the_recorded_dates():
    """s.173(3): seven days' notice of a board meeting; s.101(1): twenty-one clear days of a general meeting.
    Shorter notice is an open question: the provisos ask for things the records do not hold."""
    on_time = aw._notice(_meeting(date(2025, 5, 10), notice_due_on=date(2025, 5, 3), notice_sent_on=date(2025, 5, 1)))
    assert on_time.result == aw.COMPLIED and "s.173(3)" in on_time.law_ref
    late = aw._notice(_meeting(date(2025, 8, 20), notice_due_on=date(2025, 8, 13), notice_sent_on=date(2025, 8, 15)))
    assert late.result == aw.NOT_COMPLIED and "after the last day" in late.finding
    unknown = aw._notice(_meeting(date(2025, 8, 20)))
    assert unknown.result == aw.CANNOT_TELL
    short = aw._notice(_meeting(date(2025, 12, 20), meeting_type="egm", shorter_notice=True))
    assert short.result == aw.OPEN and "s.101(1)" in short.law_ref and "consent of the members" in short.finding


def test_the_quorum_and_minutes_checks():
    """s.174 (board quorum), s.103 (general meeting quorum); s.118(1) and SS-1 para 7.6: minutes signed within
    thirty days of the meeting."""
    assert aw._quorum(_meeting(date(2025, 5, 10), quorum_met=True)).result == aw.COMPLIED
    assert aw._quorum(_meeting(date(2025, 5, 10), quorum_met=False)).result == aw.NOT_COMPLIED
    assert aw._quorum(_meeting(date(2025, 5, 10))).result == aw.CANNOT_TELL
    assert aw._quorum(_meeting(date(2025, 5, 10), meeting_type="agm")).law_ref == "s.103"
    today = date(2026, 1, 15)
    signed = aw._minutes(_meeting(date(2025, 5, 10), minutes_signed_due_on=date(2025, 6, 9), minutes_signed_on=date(2025, 6, 1),
                                  minutes_entry_no=12), today)
    assert signed.result == aw.COMPLIED and "Entry no. 12" in signed.finding
    overdue = aw._minutes(_meeting(date(2025, 8, 20), minutes_signed_due_on=date(2025, 9, 19)), today)
    assert overdue.result == aw.NOT_COMPLIED
    pending = aw._minutes(_meeting(date(2026, 1, 10), minutes_signed_due_on=date(2026, 2, 9)), today)
    assert pending.result == aw.OPEN


def test_deposits_are_read_from_the_years_figures():
    """s.73 to s.76: nil is a pass, an amount is for the auditor, no figure is cannot tell."""
    assert aw._deposits({"deposits": 0}, "2025-26").result == aw.COMPLIED
    assert aw._deposits({"deposits": 500000}, "2025-26").result == aw.OPEN
    assert aw._deposits({}, "2025-26").result == aw.CANNOT_TELL


def test_every_check_belongs_to_an_area_of_the_form_it_is_used_in():
    for check in aw._MANUAL:
        assert check.mr3 or check.mgt8, check.code
        assert check.mr3 is None or check.mr3 in aw.MR3_AREAS, check.code
        assert check.mgt8 is None or check.mgt8 in aw.MGT8_AREAS, check.code
    assert list(aw.MGT8_AREAS) == ["A"] + [f"B{i}" for i in range(1, 19)], "Form MGT-8: item A, then items 1 to 18 of B"


def test_the_signatory_voice():
    """The forms print 'I/ We'; the report prints one, for a CS signing alone or for a firm."""
    assert aw._voice(False) == {"we_cap": "I", "we": "I", "our": "my", "us": "me"}
    assert aw._voice(True)["we_cap"] == "We"


def _pack(code):
    return next(p for p in json.loads(SEED.read_text(encoding="utf-8")) if p["code"] == code)


def test_the_mgt8_template_has_a_place_for_each_items_remarks():
    """Form MGT-8, note: a qualification, reservation or adverse remark is stated at the relevant place.
    The letter holds A and the slot for its remarks; B's opening line and each item are their own sections."""
    pack = _pack("annual-return-certificate-mgt8")
    assert pack.get("review_status", "draft") == "draft", "the seed never publishes"
    fragments = pack["fragments"]
    assert set(fragments) == {"letter", "part_b"} | {f"item_{i}" for i in range(1, 19)}
    letter = fragments["letter"]
    slot = next(i for i, b in enumerate(letter) if b.get("slot") == "agenda")
    assert letter[slot - 1]["text"].startswith("A. the Annual Return states the facts")
    assert fragments["part_b"][0]["text"].startswith("B. during the aforesaid financial year")
    assert not any("B. during" in b.get("text", "") for b in letter)


def test_the_mr3_template_takes_the_observations_after_the_opening_of_its_report():
    pack = _pack("secretarial-audit-mr3")
    letter = pack["fragments"]["letter"]
    slot = next(i for i, b in enumerate(letter) if b.get("slot") == "agenda")
    assert letter[slot - 1]["text"].rstrip().endswith("subject to the following observations:")
    names = {v["name"] for v in pack["variables"]}
    assert {"other_laws", "specific_events", "stock_exchanges", "udin"} <= names
