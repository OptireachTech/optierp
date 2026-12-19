"""Item search (the invoice/order item picker asks the server once the first 200 items are not
the whole catalogue): every typed word must match the code or the name, in any order."""

import os

import pytest

from tests.integration.test_module03_05_supply_chain import make_item, make_warehouse

TEST_DB = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL not set")


@pytest.mark.asyncio
async def test_item_search_matches_words_in_any_order(ctx):
    client, _company, headers = ctx
    wh = await make_warehouse(client, headers, "Main")
    await make_item(client, headers, "RS-XL", wh["id"], item_name="Red Shirt XL")
    await make_item(client, headers, "BS_M", wh["id"], item_name="Blue Shirt M")
    await make_item(client, headers, "RT-01", wh["id"], item_name="Red Towel")

    async def codes(q):
        res = await client.get("/api/v1/items", params={"search": q, "page_size": 50}, headers=headers)
        assert res.status_code == 200, res.text
        return sorted(i["item_code"] for i in res.json()["items"])

    assert await codes("shirt red") == ["RS-XL"]
    assert await codes("red") == ["RS-XL", "RT-01"]
    assert await codes("xl rs") == ["RS-XL"]  # code and name words mixed
    assert await codes("BS_") == ["BS_M"]  # "_" is literal, not a LIKE wildcard
    assert await codes("%") == []
