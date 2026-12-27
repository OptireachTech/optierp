"""Reminders: the catalogue's consistency, stages, which setting wins, and return keys
(docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §5–§8). No database."""

from datetime import date
from pathlib import Path

import pytest

from app.services.reminders import catalogue as cat
from app.services.reminders import channels as ch
from app.services.reminders import filing
from app.services.reminders.people import Member, may_receive, resolve
from app.services.reminders.stages import due_label, rupees, stage_for

# Types delivered by an event (alerts.py) or by a job rather than a finder.
_EVENTS = {
    "cosec.approval_decided", "requests.client_responded", "requests.client_silent", "practice.assigned",
    "access.changed", "team.invite_accepted", "team.role_changed", "account.reminders_nobody",
}


def _known_roles() -> str:
    root = Path(__file__).resolve().parents[2]
    text = "".join(p.read_text(encoding="utf-8") for p in (root / "migrations" / "versions").glob("*.py"))
    return text + "".join(p.read_text(encoding="utf-8") for p in (root / "app" / "services").rglob("*.py")
                          if "reminders" not in p.parts)


def test_catalogue_is_consistent():
    keys = [t.key for t in cat.TYPES]
    assert len(keys) == len(set(keys)), "duplicate type keys"
    roles = _known_roles()
    for t in cat.TYPES:
        assert t.category in cat.CATEGORIES, t.key
        assert t.kind in ("reminder", "alert"), t.key
        assert t.email_default in cat.EMAIL_MODES, t.key
        assert t.needs, f"{t.key} says nobody may receive it"
        assert set(t.before_default) <= set(t.before_options), t.key
        assert set(t.after_default) <= set(t.after_options), t.key
        if t.repeat_options:
            assert t.repeat_default in t.repeat_options, t.key
        for role, value in t.defaults.items():
            assert value in ("on", "mine", "off"), t.key
            assert role == "*" or f'"{role}"' in roles, f"{t.key}: unknown role {role!r}"
            if value == "mine":
                assert t.scope, f"{t.key}: 'mine' default without a scope choice"
        assert len(t.key) <= 60 and len(t.label) <= 80


def test_every_phase_one_type_has_a_finder_or_an_event():
    from app.services.reminders.finders import FINDERS

    missing = [t.key for t in cat.TYPES if t.phase == 1 and t.key not in FINDERS and t.key not in _EVENTS]
    assert not missing


def test_whatsapp_templates_cover_only_known_types():
    from app.services.reminders.channels.whatsapp import TEMPLATES

    extra = {"ext.client_documents", "ext.customer_payment", "summary"}  # outsiders and the daily summary
    assert set(TEMPLATES) <= {t.key for t in cat.TYPES} | extra


def test_only_in_app_and_email_are_listed_during_development():
    assert [c.key for c in ch.enabled()] == ["in_app", "email"]


@pytest.mark.parametrize(
    "due,today,before,after,repeat,expected",
    [
        (date(2026, 12, 20), date(2026, 12, 13), (7, 3, 1, 0), (), 0, "before_7"),
        (date(2026, 12, 20), date(2026, 12, 15), (7, 3, 1, 0), (), 0, "before_7"),  # still the 7-day stage
        (date(2026, 12, 20), date(2026, 12, 17), (7, 3, 1, 0), (), 0, "before_3"),
        (date(2026, 12, 20), date(2026, 12, 20), (7, 3, 1, 0), (), 0, "due"),
        (date(2026, 12, 20), date(2026, 12, 20), (7, 3), (), 0, None),
        (date(2026, 12, 20), date(2026, 12, 1), (7, 3), (), 0, None),
        (date(2026, 12, 20), date(2026, 12, 21), (), (1,), 7, "after_1"),
        (date(2026, 12, 20), date(2026, 12, 27), (), (1,), 7, "after_1"),
        (date(2026, 12, 20), date(2026, 12, 28), (), (1,), 7, "after_8"),
        (date(2026, 12, 20), date(2026, 12, 21), (), (3,), 7, None),
        (date(2026, 12, 20), date(2027, 6, 1), (), (1,), 7, "after_50"),  # capped at max_sends=8
        (date(2026, 12, 20), date(2027, 1, 30), (), (1,), 0, "after_1"),
    ],
)
def test_stage_for(due, today, before, after, repeat, expected):
    assert stage_for(due, today, before_days=before, after_days=after, repeat_every=repeat) == expected


def test_labels():
    assert due_label(date(2026, 12, 19), date(2026, 12, 26)) == "7 days overdue"
    assert due_label(date(2026, 12, 29), date(2026, 12, 26)) == "Due in 3 days"
    assert rupees(4850000) == "₹48,50,000"


def _member(*roles, perms=None):
    import uuid

    return Member(uuid.uuid4(), "a@b.c", "A", "Asia/Kolkata", set(roles), perms)


def test_who_may_receive():
    gst = cat.BY_KEY["gst.return_due"]
    assert may_receive(_member("System Manager"), gst)
    assert may_receive(_member("Accounts Manager", perms={"GST Return": {"read"}}), gst)
    assert not may_receive(_member("Sales User", perms={"Sales Invoice": {"read"}}), gst)
    assert not may_receive(_member("Accounts Manager", perms={}), cat.BY_KEY["access.consent_waiting"])
    assert may_receive(_member("Viewer", perms={}), cat.BY_KEY["team.role_changed"])  # addressed to one person


class _Pref:
    def __init__(self, **kw):
        self.enabled = kw.get("enabled")
        self.channels = kw.get("channels")
        self.scope = kw.get("scope")
        self.before_days = kw.get("before_days")
        self.after_days = kw.get("after_days")
        self.repeat_every_days = kw.get("repeat_every_days")


def test_which_setting_wins():
    t = cat.BY_KEY["receivable.invoice_overdue"]
    s = resolve(t, {"Sales User"}, pref_all=None, pref_company=None, compulsory_roles=None)
    assert s.enabled and s.scope == "mine" and s.source == "role_default"
    assert s.channels["email"] == "digest"

    s = resolve(t, {"Sales User"}, pref_all=_Pref(scope="all", channels={"email": "instant"}), pref_company=None,
                compulsory_roles=None)
    assert s.scope == "all" and s.channels["email"] == "instant" and s.source == "all_companies"

    s = resolve(t, {"Sales User"}, pref_all=_Pref(enabled=True), pref_company=_Pref(enabled=False),
                compulsory_roles=None)
    assert not s.enabled and s.source == "this_company"

    s = resolve(t, {"Sales User"}, pref_all=None, pref_company=_Pref(enabled=False),
                compulsory_roles=["Sales User"], company_name="Mango Traders")
    assert s.enabled and s.locked and s.source == "compulsory"
    assert s.locked_reason == "Required by Mango Traders for Sales User"

    # timing outside the type's choices is ignored; in_app cannot be switched off
    s = resolve(t, {"Sales User"}, pref_all=None, pref_company=_Pref(after_days=[2, 3], channels={"in_app": "off"}),
                compulsory_roles=None)
    assert s.after_days == [3] and s.channels["in_app"] == "on"

    locked = resolve(cat.BY_KEY["team.role_changed"], {"Viewer"}, pref_all=None, pref_company=_Pref(enabled=False),
                     compulsory_roles=None)
    assert locked.enabled and locked.locked


def test_filing_keys_and_due_dates():
    ob = filing.parse("GSTR3B:2026-11")
    assert ob and ob.due_on == date(2026, 12, 20) and ob.kind == "gst"
    assert filing.parse("GSTR1:2026-12").due_on == date(2027, 1, 11)
    assert filing.parse("TDSRET:2026-Q3").due_on == date(2027, 1, 31)
    assert filing.parse("TDSRET:2026-Q4").due_on == date(2027, 5, 31)
    assert filing.parse("TDSRET:2026-Q1").due_on == date(2026, 7, 31)
    assert filing.parse("NOPE:1") is None
    keys = [o.key for o in filing.gst_obligations(date(2026, 12, 1), date(2026, 12, 31))]
    assert keys == ["GSTR1:2026-11", "GSTR3B:2026-11"]
    assert filing.gst_obligations(date(2026, 12, 1), date(2026, 12, 31), not_before=date(2026, 12, 5)) == []
