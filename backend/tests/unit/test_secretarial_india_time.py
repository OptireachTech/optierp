"""Unit: a meeting's stored instant is shown as Indian wall-clock time (services/secretarial/common.py)."""

from datetime import UTC, datetime

from app.services.secretarial.common import india_time


def test_an_instant_is_shown_in_indian_time():
    # 11:00 a.m. in India is stored as 05:30 UTC; the notice printed "5:30 AM" before.
    assert india_time(datetime(2027, 2, 10, 5, 30, tzinfo=UTC)).strftime("%d %B %Y %I:%M %p") == "10 February 2027 11:00 AM"


def test_the_indian_date_is_used_across_midnight_utc():
    # 1:30 a.m. on 10 February in India is 20:00 on 9 February in UTC.
    assert india_time(datetime(2027, 2, 9, 20, 0, tzinfo=UTC)).date().isoformat() == "2027-02-10"


def test_a_naive_value_is_taken_as_already_indian():
    naive = datetime(2027, 2, 10, 11, 0)
    assert india_time(naive) is naive
