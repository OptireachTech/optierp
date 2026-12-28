"""Guard: scripts/seed_demo_accounts.py, the built-in roles and docs/DEMO_ACCOUNTS.md agree.

Every role a person can be given by hand has a one-role demo login; every demo mobile number is
unique and already in the form the app stores; the doc lists every login with its number.
"""

import json
from pathlib import Path

from scripts.seed_demo_accounts import DEMO_MOBILES, PRACTICE_ROLE_LOGINS, ROLE_LOGINS, all_mobiles, display

from app.services.reminders.my_settings import normalise_mobile

BACKEND = Path(__file__).resolve().parents[2]
DOC = BACKEND.parent / "docs" / "DEMO_ACCOUNTS.md"


def _roles() -> list[dict]:
    return json.loads((BACKEND / "data" / "seeds" / "roles.json").read_text(encoding="utf-8"))


def test_every_hand_assignable_role_has_a_one_role_login():
    roles = [r for r in _roles() if r.get("assignable") and r.get("kind") != "inactive"]
    business = {r["name"] for r in roles if r["kind"] in ("owner", "module", "extra")}
    practice = {r["name"] for r in roles if r["kind"] == "practice"}
    assert {r.role for r in ROLE_LOGINS} == business
    assert len(ROLE_LOGINS) == len(business), "one login per role"
    assert set(PRACTICE_ROLE_LOGINS) == practice
    assert set(PRACTICE_ROLE_LOGINS.values()) <= set(DEMO_MOBILES)


def test_demo_numbers_are_unique_and_stored_as_the_app_stores_them():
    numbers = all_mobiles()
    assert len(numbers) == len(ROLE_LOGINS) + len(DEMO_MOBILES), "an email is listed twice"
    assert len(set(numbers.values())) == len(numbers), "two logins share a number"
    for email, number in numbers.items():
        assert normalise_mobile(number) == number, email
        assert normalise_mobile(display(number)) == number, email
    assert "admin@example.com" not in numbers, "the platform admin must not sign in by a published number"


def test_the_doc_lists_every_demo_login_with_its_number():
    text = DOC.read_text(encoding="utf-8")
    for email, number in all_mobiles().items():
        assert f"`{email}`" in text, f"{email} missing from docs/DEMO_ACCOUNTS.md"
        line = next(ln for ln in text.splitlines() if f"`{email}`" in ln and "|" in ln)
        assert display(number) in line, f"{email}: the doc's number is not {display(number)}"
    for r in ROLE_LOGINS:
        line = next(ln for ln in text.splitlines() if f"`{r.email}`" in ln and "|" in ln)
        assert r.role in line, f"{r.email}: the doc does not name its role {r.role}"
