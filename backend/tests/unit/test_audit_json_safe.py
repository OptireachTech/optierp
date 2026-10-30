"""Audit payloads must be storable in a JSONB column whatever the caller put in them.

Regression: settling a circular resolution logged its tally, which carried the deadline as a
``datetime``. ``json.dumps`` rejected it at flush time, so the vote that settled any
circular *with a deadline* -- and the nightly expiry sweeper -- failed with a 500 and rolled
the whole transaction back.
"""

import json
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from app.services.audit import json_safe


def test_a_tally_carrying_a_datetime_becomes_storable():
    tally = {
        "status": "expired",
        "tally": {"consented": 0, "expires_at": datetime(2026, 9, 24, 4, 56, 36, tzinfo=UTC)},
    }
    safe = json_safe(tally)
    json.dumps(safe)  # would raise TypeError before the fix
    assert safe["tally"]["expires_at"] == "2026-09-24T04:56:36+00:00"


def test_dates_uuids_and_decimals_are_stringified():
    ident = uuid.uuid4()
    safe = json_safe({"on": date(2026, 1, 2), "id": ident, "amount": Decimal("10.50")})
    assert safe == {"on": "2026-01-02", "id": str(ident), "amount": "10.50"}


def test_nested_containers_and_sets_are_walked():
    ident = uuid.uuid4()
    safe = json_safe({"rows": [{"id": ident}, (ident,)], "seen": {1}})
    json.dumps(safe)
    assert safe["rows"][0]["id"] == str(ident)
    assert safe["rows"][1] == [str(ident)]
    assert safe["seen"] == [1]


def test_plain_json_values_pass_through_unchanged():
    payload = {"a": 1, "b": "x", "c": None, "d": True, "e": [1, 2], "f": {"g": 1.5}}
    assert json_safe(payload) == payload
