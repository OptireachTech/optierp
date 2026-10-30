"""Integration: every column of every report has a plain-language explanation for its info icon.

Runs each report with its defaults and then once per choice of every choice parameter (group-by, view, basis ...)
because those change the columns. An empty company is enough: the columns do not depend on the data."""

import json
import os

import pytest

from app.services.reports import registry
from tests.integration.analytics_helpers import API

pytestmark = pytest.mark.asyncio


def _variants(report):
    yield {}
    for p in report.params:
        for choice in p.choices or ():
            yield {p.name: choice}


async def test_every_column_of_every_report_is_explained(ctx):
    client, _company, headers = ctx
    missing: dict[tuple[str, str], tuple[str, str]] = {}
    too_short: set[tuple[str, str]] = set()
    seen = 0
    for report in registry.all_reports():
        for params in _variants(report):
            r = await client.get(f"{API}/analytics/reports/{report.id}", params=params, headers=headers)
            assert r.status_code == 200, (report.id, params, r.text)
            for column in r.json()["columns"]:
                seen += 1
                text = (column.get("help") or "").strip()
                if not text:
                    missing[(report.id, column["key"])] = (column["label"], column["type"])
                elif len(text) < 15:
                    too_short.add((report.id, column["key"]))
    assert seen > 200  # the loop really visited the columns
    dump = os.environ.get("COLUMN_HELP_DUMP")
    if dump:
        with open(dump, "w", encoding="utf-8") as f:
            json.dump([[rid, key, label, kind] for (rid, key), (label, kind) in sorted(missing.items())], f, indent=0)
    assert not missing, f"{len(missing)} columns have no explanation: " + ", ".join(f"{r}.{k}" for r, k in sorted(missing))
    assert not too_short, f"explanations too short to help: {sorted(too_short)}"
