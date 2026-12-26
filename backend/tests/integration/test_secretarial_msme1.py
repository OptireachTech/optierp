"""Integration: MSME-1 dues as at the half-year end (workbench plan 2.4).

MSME-1 reports what was due to micro and small suppliers for more than 45 days at 30 September or 31
March (the order of 22 January 2019 under s.405; MSMED Act s.15). It is filed a month later, so the books
have moved on by then. A bill paid in October still counts in the return for the half ending 30 September.
"""

from datetime import date
from decimal import Decimal

import pytest

from tests.integration.analytics_helpers import bank_account, purchase_invoice, supplier, tenant_session
from tests.integration.test_analytics_msme import _pay

pytestmark = pytest.mark.asyncio

HALF_END = date(2026, 9, 30)  # 45 days earlier: 16 August


async def test_dues_are_read_as_they_stood_at_the_half_year_end(ctx):
    from app.services.secretarial.form_data import msme_dues_at

    client, company, headers = ctx
    bank = await bank_account(client, company, headers)
    tiny = await supplier(client, headers, "Tiny Works", msme_category="Micro")
    small = await supplier(client, headers, "Small Forge", msme_category="Small")
    mid = await supplier(client, headers, "Mid Mills", msme_category="Medium")

    paid_after = await purchase_invoice(client, headers, tiny["id"], "2026-07-01", 2000)
    await _pay(client, headers, tiny["id"], bank, paid_after, "2026-10-10", 2000)   # paid after: still due at 30 Sep
    part_paid = await purchase_invoice(client, headers, tiny["id"], "2026-07-05", 1000)
    await _pay(client, headers, tiny["id"], bank, part_paid, "2026-09-15", 600)     # paid before: 400 left
    returned = await purchase_invoice(client, headers, small["id"], "2026-07-10", 800)
    await purchase_invoice(client, headers, small["id"], "2026-10-02", 300, is_return=True, return_against_id=returned["id"])
    await purchase_invoice(client, headers, small["id"], "2026-09-01", 700)          # under 45 days at 30 Sep
    await purchase_invoice(client, headers, tiny["id"], "2026-10-05", 900, bill_date="2026-07-01")  # booked after
    await purchase_invoice(client, headers, mid["id"], "2026-06-01", 1500)           # Medium: not covered

    async with tenant_session(company["id"]) as db:
        rows = await msme_dues_at(db, company["id"], HALF_END)
    got = {(r["supplier"], r["bill_date"].isoformat()): (r["outstanding_at_half_end"], r["settled_since"], r["outstanding_now"]) for r in rows}
    assert got == {
        ("Tiny Works", "2026-07-01"): (Decimal(2000), Decimal(2000), Decimal(0)),
        ("Tiny Works", "2026-07-05"): (Decimal(400), Decimal(0), Decimal(400)),
        ("Small Forge", "2026-07-10"): (Decimal(800), Decimal(300), Decimal(500)),
    }
    assert {r["days_outstanding"] for r in rows} == {91, 87, 82}
