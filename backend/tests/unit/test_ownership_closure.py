"""Unit: which tables an entity hand-over moves.

The set of tables is discovered from the ORM (``ownership.closure_plan``) rather than
listed, because a stale list fails *silently*: the rows it forgot stay readable to the old
owner after the records have "moved". These tests are what stops a future phase adding a
table to the entity graph without anyone deciding how it moves.

No database: this is a property of the model metadata, and of the migration that grants
the row-level-security move policy to the same set.
"""

import importlib.util
import pathlib

from app.models.base import Base
from app.services.secretarial import ownership
from app.services.secretarial.ownership import _HANDLED_SEPARATELY, _NEVER_MOVE, closure_plan

MIGRATION = (
    pathlib.Path(__file__).resolve().parents[2]
    / "migrations"
    / "versions"
    / "0115_entity_transfer_offers.py"
)


def _names() -> set[str]:
    return {s.table.name for s in closure_plan()}


def test_the_entity_root_comes_first_and_the_plan_is_not_empty():
    plan = closure_plan()
    assert plan[0].table.name == "secretarial_entities"
    assert plan[0].kind == "root"
    assert len(plan) > 20


def test_child_tables_are_in_the_closure():
    """The first version moved 'every table with company_id and entity_id', which left
    these behind in the firm's tenant while their parents moved. Most hang off a parent
    (meeting, circulation, circular, committee...) rather than carrying an entity column."""
    names = _names()
    for table in (
        "secretarial_agenda_items",
        "secretarial_attendance",
        "secretarial_circulation_recipients",
        "secretarial_consent_responses",
        "secretarial_committee_members",
        "secretarial_compliance_reminders",
        "secretarial_share_transfer_details",
        "secretarial_portal_events",
    ):
        assert table in names, f"{table} would be stranded in the firm's tenant"


def test_the_firms_own_operational_records_are_never_moved():
    """Handing a client the firm's internal work queue would be a leak, not a handover."""
    names = _names()
    for table in (
        "secretarial_tasks",
        "secretarial_task_checklist_items",
        "secretarial_approvals",
        "engagements",
        "engagement_invitations",
        "entity_transfer_offers",
        "secretarial_practice_clients",
        "user_entity_access",
    ):
        assert table not in names, table


def test_persons_and_attachments_are_handled_explicitly_not_walked():
    names = _names()
    assert "secretarial_persons" not in names
    assert "attachments" not in names
    assert set(_HANDLED_SEPARATELY) == {"secretarial_persons", "attachments"}


def test_every_child_is_reached_through_tables_that_are_themselves_in_the_closure():
    names = _names()
    for step in closure_plan():
        if step.kind == "child":
            assert step.via, f"{step.table.name} is a child with no parent to find it through"
            for _col, parent in step.via:
                assert parent in names, f"{step.table.name} hangs off {parent}, which is not moved"


def test_a_child_with_several_parents_is_found_through_all_of_them():
    """Agenda items hang off a meeting *and* a circular. The first version froze a table's
    parents at the moment its first one joined the set, so these were planned with only the
    circular link and never collected through their meeting -- found by the first test that
    counted them after a move. Membership is now settled before any parent list is built."""
    agenda = next(s for s in closure_plan() if s.table.name == "secretarial_agenda_items")
    assert {p for _c, p in agenda.via} == {"secretarial_meetings", "secretarial_circulars"}


def test_anchored_tables_are_planned_before_the_children_that_hang_off_them():
    """Collection is a fixpoint, so order is not needed for correctness -- but the plan
    reads root, then entity-anchored, then children, and that is what a reader expects."""
    order = [s.kind for s in closure_plan()]
    assert order == sorted(order, key={"root": 0, "entity": 1, "child": 2}.get)


def test_every_closure_table_carries_the_tenant_column():
    for step in closure_plan():
        assert "company_id" in step.table.c, step.table.name


def test_person_columns_are_discovered_so_copied_people_get_repointed():
    """Attendance and appointments point at a person by id. If those columns were not
    found, the moved rows would still reference the firm's copy of the director."""
    by_name = {s.table.name: s for s in closure_plan()}
    assert "person_id" in by_name["secretarial_appointments"].person_cols
    assert "person_id" in by_name["secretarial_attendance"].person_cols


def test_every_entity_scoped_table_is_moved_or_deliberately_excluded():
    """The drift guard. Any ORM table that carries both ``entity_id`` and ``company_id``
    must either be in the closure or be named in ``_NEVER_MOVE`` with a reason. Adding one
    without deciding fails here rather than in a production transfer.

    ``metadata.tables`` and not ``sorted_tables``: sorting degrades when FK cycles exist,
    and if it ever dropped a table both sides of this comparison would lose it together,
    passing while the transfer silently left rows behind."""
    every = Base.metadata.tables.values()
    entity_scoped = {t.name for t in every if "entity_id" in t.c and "company_id" in t.c}
    unaccounted = entity_scoped - _names() - set(_NEVER_MOVE) - set(_HANDLED_SEPARATELY)
    assert not unaccounted, f"entity-scoped tables neither moved nor excluded: {unaccounted}"


def test_no_tenant_table_points_at_an_entity_by_any_column_without_being_accounted_for():
    """The stricter form of the guard above. ``entity_id`` is only a naming convention; a
    table could reference an entity as ``subject_entity_id`` and be missed by both the
    walk and the check. Any tenant table with *any* foreign key to an entity has to be
    moved, deliberately excluded, or (for the person/attachment tables) handled by name."""
    entities = Base.metadata.tables["secretarial_entities"]
    pointing = {
        t.name
        for t in Base.metadata.tables.values()
        if "company_id" in t.c
        and t.name != "secretarial_entities"
        and any(fk.column.table is entities for fk in t.foreign_keys)
    }
    unaccounted = pointing - _names() - set(_NEVER_MOVE) - set(_HANDLED_SEPARATELY)
    assert not unaccounted, f"tables pointing at an entity, neither moved nor excluded: {unaccounted}"


def test_the_exclusions_are_real_tables():
    """So a rename cannot leave a dead entry quietly protecting nothing."""
    all_tables = {t.name for t in Base.metadata.tables.values()}
    assert set(_NEVER_MOVE) <= all_tables, set(_NEVER_MOVE) - all_tables
    assert set(_HANDLED_SEPARATELY) <= all_tables


def test_every_exclusion_has_a_stated_reason():
    for table, reason in _NEVER_MOVE.items():
        assert reason.strip(), f"{table} is excluded without saying why"


def _load(path: pathlib.Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_grants_the_move_policy_to_exactly_the_closure():
    """Migration 0115 hard-codes ``REHOME_TABLES`` (a migration must not import code that
    will change after it ships), and a later migration adds a table with its own
    ``REHOME_ADDED`` (0146: the draft-agenda comments). If the ORM's idea of the closure drifts
    from them, either a table's rows cannot be moved (the transfer fails, loudly, in
    production) or a table holds a move policy it should not. This makes that a test failure
    instead."""
    granted = list(_load(MIGRATION).REHOME_TABLES)
    for path in sorted(MIGRATION.parent.glob("*.py")):
        if path.name > MIGRATION.name and "REHOME_ADDED" in path.read_text(encoding="utf-8"):
            granted += _load(path).REHOME_ADDED
    assert len(granted) == len(set(granted)), "a table is granted the move policy twice"
    assert sorted(granted) == ownership.closure_table_names()


def test_closure_table_names_includes_attachments_because_they_move_explicitly():
    assert "attachments" in ownership.closure_table_names()
