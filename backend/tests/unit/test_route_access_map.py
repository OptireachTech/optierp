"""The frontend's route → doctype map agrees with the backend (access plan Phase 2).

``frontend/src/config/routeAccess.ts`` tells the launcher, menus, router and New buttons what each
screen needs. If it named a doctype the screen's own API does not check, someone could be kept
out of a screen they may use, or shown one that refuses them. This reads the table and checks every
entry against the permission dependency of the API it lists from.
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.routing import APIRoute

from app.core.permission_catalogue import CATALOGUE, MODULES
from app.main import app

TS = Path(__file__).resolve().parents[3] / "frontend/src/config/routeAccess.ts"


def _table(name: str) -> str:
    source = TS.read_text(encoding="utf-8")
    match = re.search(rf"export const {name}[^=]*= \{{(.*?)\n\}};", source, re.S)
    assert match, f"{name} not found in {TS}"
    return match.group(1)


def _route_doctypes() -> dict[str, tuple[str, str]]:
    return {seg: (dt, action) for seg, dt, action in
            re.findall(r'"([a-z0-9/-]+)": \["([^"]+)", "([a-z_]+)"\]', _table("ROUTE_DOCTYPES"))}


def _pairs(mapping: str) -> dict[str, str]:
    return dict(re.findall(r'"([a-z0-9/-]+)": "([a-z0-9_/{}-]+)"', _table(mapping)))


def _any_of() -> dict[str, set[tuple[str, str]]]:
    return {seg: set(re.findall(r'\["([^"]+)", "([a-z_]+)"\]', body))
            for seg, body in re.findall(r'"([a-z0-9/-]+)": \[(\[.*?\])\],?$', _table("ROUTE_ANY_OF"), re.M)}


CATALOG = TS.parents[1] / "views/accounts/financialReportCatalog.ts"
REPORTS_VIEW = TS.parents[1] / "views/accounts/ReportsView.vue"


def _financial_reports() -> dict[str, tuple[str, str]]:
    """``{key: (api, doctype)}`` from financialReportCatalog.ts."""
    source = CATALOG.read_text(encoding="utf-8")
    return {key: (api, needs) for key, api, needs in
            re.findall(r'key: "([a-z-]+)",\n\s+api: "([^"]+)",\n\s+needs: "([^"]+)"', source)}


def _walk(routes):
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _walk(inner.routes)
        else:
            yield route


def _dependencies(dependant):
    for dep in dependant.dependencies:
        yield dep
        yield from _dependencies(dep)


def _get_checks() -> dict[str, set[tuple[str, str]]]:
    """``{path: {(doctype, action), ...}}`` required by each GET route (any one suffices)."""
    out: dict[str, set[tuple[str, str]]] = {}
    for route in _walk(app.routes):
        if not isinstance(route, APIRoute) or "GET" not in route.methods:
            continue
        found: set[tuple[str, str]] = set()
        for dep in _dependencies(route.dependant):
            fn = dep.call
            if getattr(fn, "__qualname__", "").split(".")[0] not in ("require_permission", "require_any_permission"):
                continue
            cells = dict(zip(fn.__code__.co_freevars, (c.cell_contents for c in fn.__closure__ or ())))
            if "doctype" in cells:
                found.add((cells["doctype"], cells["action"]))
            found.update(cells.get("pairs", ()))
        out[route.path] = found
    return out


def test_the_table_parses():
    table = _route_doctypes()
    assert len(table) >= 30 and table["quotations"] == ("Quotation", "read")


def test_every_route_doctype_is_what_its_api_checks():
    checks = _get_checks()
    api_path = _pairs("API_PATH_FOR")
    problems = []
    for segment, requirement in _route_doctypes().items():
        assert requirement[0] in CATALOGUE, f"{segment}: {requirement[0]} is not in the permission catalogue"
        path = "/" + api_path.get(segment, segment)
        if path not in checks:
            problems.append(f"{segment}: no GET {path} on the backend (add it to API_PATH_FOR)")
        elif requirement not in checks[path]:
            problems.append(f"{segment}: says {requirement}, GET {path} checks {sorted(checks[path]) or 'nothing'}")
    assert not problems, "\n".join(problems)


def test_workspace_modules_exist():
    for segment, module in _pairs("ROUTE_MODULES").items():
        assert module in MODULES, f"{segment}: unknown module {module}"


def test_every_any_of_screen_matches_what_its_api_or_reports_check():
    """``ROUTE_ANY_OF``: the GST settings page needs what its GET accepts; the financial reports
    page needs any one of the doctypes its reports check, and nothing else."""
    checks = _get_checks()
    any_of = _any_of()
    assert set(any_of) == {"reports", "gst-settings"}, any_of
    assert any_of["gst-settings"] == checks["/gst-settings"]
    assert any_of["reports"] == {(doctype, "report") for _api, doctype in _financial_reports().values()}
    for pairs in any_of.values():
        assert all(doctype in CATALOGUE for doctype, _ in pairs)


def test_every_financial_report_names_the_permission_its_api_checks():
    """The reports page lists only what someone may run, by each report's ``needs``."""
    checks = _get_checks()
    reports = _financial_reports()
    view = REPORTS_VIEW.read_text(encoding="utf-8")
    keys = set(re.findall(r'^\s+key: "([a-z-]+)",$', CATALOG.read_text(encoding="utf-8"), re.M))
    assert len(reports) >= 19 and set(reports) == keys, "every report needs api and needs, in that order"
    for key, (api, doctype) in reports.items():
        assert (doctype, "report") in checks.get(api, set()), f"{key}: GET {api} checks {checks.get(api)}"
        # The page calls that API (literally, or as /reports/${tab} for the reports named alike).
        assert api in view or f"/reports/{key}" == api, f"{key}: ReportsView does not call {api}"
