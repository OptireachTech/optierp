"""The access review CSV never hands a spreadsheet a formula (names and emails are typed by people)."""

from app.services.access_review import LEVEL_WORDS, _cell


def test_text_that_a_spreadsheet_would_run_is_quoted():
    for risky in ("=HYPERLINK(\"http://x\")", "+1", "-2+3", "@SUM(A1)", "\tx", "\rx"):
        assert _cell(risky) == "'" + risky
    for plain in ("Asha Rao", "rep@delta.in", "Sales User; Viewer", "", "0"):
        assert _cell(plain) == plain
    assert _cell(None) == "" and _cell(3) == "3"


def test_every_module_level_has_words():
    assert set(LEVEL_WORDS) == {"full", "manage", "enter", "view", "lookup", "none"}
