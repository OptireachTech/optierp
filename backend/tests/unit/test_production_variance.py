"""Unit: the usage / price split of a material's cost variance."""

from decimal import Decimal as D

from app.services.reports.production import material_variance


def test_price_only_variance():
    # standard 10 × 4,000; used 10 but they cost 4,200 each
    usage, price = material_variance(D(10), D(4000), D(10), D(42000))
    assert (usage, price) == (0, 2000)


def test_usage_only_variance():
    # standard 10 × 500; used 12 at exactly 500
    usage, price = material_variance(D(10), D(500), D(12), D(6000))
    assert (usage, price) == (1000, 0)


def test_both_and_they_add_up_to_the_cost_difference():
    # standard 10 × 100 = 1,000; used 9 costing 1,080 (120 each)
    usage, price = material_variance(D(10), D(100), D(9), D(1080))
    assert (usage, price) == (-100, 180)  # used 1 unit less, but paid 20 more on each of 9
    assert usage + price == D(1080) - D(1000)


def test_unplanned_material_is_all_usage():
    assert material_variance(D(0), D(0), D(3), D(450), planned=False) == (450, 0)
