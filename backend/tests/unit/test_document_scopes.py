"""Own documents only: the area map, the models and migration 0133 agree (plan §20, Phase 6)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import app.models  # noqa: F401  (registers every model)
from app.core.document_scopes import (
    AREA_LABELS,
    OWN_DOCUMENT_AREAS,
    SCOPED_TABLES,
    area_of,
    own_only_setting,
)
from app.core.permission_catalogue import CATALOGUE
from app.models.base import Base
from app.models.core import MemberDocumentScope

MIGRATION = Path(__file__).resolve().parents[2] / "migrations/versions/0133_own_document_scopes.py"


def _migration():
    spec = importlib.util.spec_from_file_location("m0133", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_scoped_document_is_a_company_table_with_an_owner():
    tables = {m.class_.__tablename__: m.class_ for m in Base.registry.mappers}
    for area, docs in OWN_DOCUMENT_AREAS.items():
        assert area in AREA_LABELS
        for doctype, table in docs.items():
            assert doctype in CATALOGUE and CATALOGUE[doctype].submittable, doctype
            model = tables.get(table)
            assert model is not None, f"{doctype}: no table {table}"
            assert {"owner", "company_id"} <= set(model.__table__.c.keys()), table
            assert area_of(doctype) == area


def test_the_migration_covers_exactly_the_scoped_tables():
    migration = _migration()
    assert set(migration.TABLES) == SCOPED_TABLES
    assert migration.COMMANDS == ("select", "update", "delete")  # never insert: what you create is yours


def test_the_area_check_matches_the_areas():
    check = next(c for c in MemberDocumentScope.__table__.constraints if c.name == "ck_member_document_scope_area")
    assert str(check.sqltext) == "area IN (" + ", ".join(f"'{a}'" for a in OWN_DOCUMENT_AREAS) + ")"


def test_the_setting_lists_each_table_between_commas():
    assert own_only_setting([]) == ""
    selling = own_only_setting({"selling"})
    assert selling == ",delivery_notes,quotations,sales_invoices,sales_orders,"
    # A policy looks for ",<table>," so one table's name inside another's never matches by accident.
    assert ",purchase_orders," in own_only_setting({"buying"}) and ",quotations," not in own_only_setting({"buying"})
    assert own_only_setting({"selling", "buying"}).count(",") == len(SCOPED_TABLES) + 1
