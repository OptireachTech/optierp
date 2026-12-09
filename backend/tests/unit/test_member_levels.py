"""Per-client staff levels never give more than the client granted (docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md §8).

``roles_for(engagement)`` is what the business consented to; ``roles_for_member`` is what one
firm member gets at View, Prepare or Full. Checked permission by permission over every shape a
grant can take, so a new role or rung cannot quietly widen a level.
"""

from __future__ import annotations

import itertools
from types import SimpleNamespace

import pytest

from app.schemas.organisation import ClientTeamIn
from app.services.practice.assignments import BOOKS_ROLES, CS_ROLES, max_level
from app.services.secretarial.engagement import (
    ROLE_LEDGER_PREPARE,
    ROLE_LEDGER_WRITE,
    member_level,
    roles_for,
    roles_for_member,
)
from scripts.seed import seed_permission_matrix

MATRIX = seed_permission_matrix()
UNDO = {"cancel", "amend", "delete"}
CHANGE = {"write", "create", "submit", *UNDO}


def _grants(roles: list[str]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for role in roles:
        assert role in MATRIX, f"{role} has no permission rows in the seed"
        for doctype, actions in MATRIX[role].items():
            out.setdefault(doctype, set()).update(actions)
    return out


def _shapes():
    for scope, sec, fin, banking in itertools.product(
        ("secretarial", "accounting", "both"), ("read", "write"),
        ("none", "derived_only", "reports_read", "ledger_read", "ledger_write"), (False, True),
    ):
        if fin == "ledger_write" and scope == "secretarial":
            continue  # refused by the database (0108 ck_engagement_ledger_write_scope)
        for n in range(4):
            for services in itertools.combinations(("gst", "tds", "itr"), n):
                yield SimpleNamespace(scope=scope, secretarial_access=sec, financial_access=fin,
                                      include_banking=banking, services=list(services), member_levels={})


SHAPES = list(_shapes())


@pytest.mark.parametrize("level", ["view", "prepare", "full"])
def test_a_level_never_exceeds_the_grant(level):
    for grant in SHAPES:
        ceiling = _grants(roles_for(grant))
        for doctype, actions in _grants(roles_for_member(grant, level)).items():
            assert actions <= ceiling.get(doctype, set()), (vars(grant), level, doctype, actions - ceiling.get(doctype, set()))


def test_full_is_the_grant_as_it_stands():
    for grant in SHAPES:
        assert roles_for_member(grant, "full") == roles_for(grant)


def test_view_changes_nothing():
    for grant in SHAPES:
        for doctype, actions in _grants(roles_for_member(grant, "view")).items():
            assert not actions & CHANGE, (vars(grant), doctype, actions & CHANGE)


def test_prepare_drafts_but_never_undoes_or_posts_the_books():
    for grant in SHAPES:
        roles = roles_for_member(grant, "prepare")
        assert ROLE_LEDGER_WRITE not in roles
        if grant.financial_access == "ledger_write":
            assert ROLE_LEDGER_PREPARE in roles
        for doctype, actions in _grants(roles).items():
            assert not actions & UNDO, (doctype, actions)
            # The income-tax service finalises its own computation; nothing in the books is submitted.
            assert "submit" not in actions or doctype == "Income Tax Computation", doctype


def test_the_preparer_roles_are_the_full_roles_without_posting():
    for prepare, full in (("Delegated CA Preparer", "Delegated CA Bookkeeping"),
                          ("Practice Preparer", "Practice Accountant")):
        assert MATRIX[prepare], prepare
        for doctype, actions in MATRIX[prepare].items():
            assert actions <= MATRIX[full][doctype], (prepare, doctype)
            assert not actions & {"submit", *UNDO}, (prepare, doctype)
        # Everything the full role drafts, the preparer drafts too. GL entries are written by
        # submitting a document, which a preparer cannot do.
        drafting = {d for d, a in MATRIX[full].items() if {"create", "write"} <= a} - {"GL Entry"}
        assert drafting and all({"create", "write"} <= MATRIX[prepare][d] for d in drafting), prepare
    for doctype, actions in MATRIX["Practice Viewer"].items():
        assert actions <= MATRIX["Practice Accountant"][doctype]
        assert actions <= {"read", "print", "report", "read_pii", "download", "export"}, doctype


def test_the_books_and_secretarial_roles_per_level():
    assert BOOKS_ROLES == {"view": "Practice Viewer", "prepare": "Practice Preparer", "full": "Practice Accountant"}
    assert CS_ROLES["view"] == "CS Trainee" and CS_ROLES["full"] == "CS Associate"


def test_an_article_is_held_to_prepare():
    assert max_level({"Practice Article"}) == "prepare"
    assert max_level({"Practice Article", "CS Trainee"}) == "prepare"
    for senior in ("Practice Staff", "Practice Manager", "System Manager"):
        assert max_level({"Practice Article", senior}) == "full"
    assert max_level({"Practice Staff"}) == "full"


def test_a_person_not_listed_is_full_and_junk_is_full():
    grant = SimpleNamespace(member_levels={"u1": "view", "u2": "bogus"})
    assert member_level(grant, "u1") == "view"
    assert member_level(grant, "u2") == "full"
    assert member_level(grant, "u3") == "full"


def test_a_team_request_takes_members_or_user_ids():
    uid = "00000000-0000-0000-0000-000000000001"
    assert list(ClientTeamIn(members=[{"user_id": uid, "access_level": "view"}]).levels().values()) == ["view"]
    assert list(ClientTeamIn(user_ids=[uid]).levels().values()) == [None]
    with pytest.raises(ValueError):
        ClientTeamIn()
    with pytest.raises(ValueError):
        ClientTeamIn(user_ids=[uid], members=[])
    with pytest.raises(ValueError):
        ClientTeamIn(members=[{"user_id": uid, "access_level": "admin"}])
