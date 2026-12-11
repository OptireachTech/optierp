"""Regenerate the two generated appendices of the mobile developer guide.

    cd backend
    python -m scripts.export_mobile_reference

Writes, from the code itself (no database needed):

* ``docs/MOBILE_PERMISSION_MATRIX.md``: every built-in role's default actions on every document
  type in the permission catalogue, as ``scripts/seed.py`` writes them on a new database
  (``seed_permission_matrix``). A company may customise a business role (Setup → Roles), so a
  live app must read ``GET /auth/me/access`` rather than trust this table.
* ``docs/MOBILE_API_REFERENCE_INDEX.md``: every API route, grouped by OpenAPI tag, with the
  permission it checks (from the route's ``require_permission`` / ``require_any_permission``
  dependency, or the reason in ``tests/unit/test_route_gating.py`` when it has none).

Read-only: imports the app and the seed definitions, touches nothing else.
"""

from __future__ import annotations

import inspect
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

from fastapi.routing import APIRoute

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "tests" / "unit"))

from app.core.permission_catalogue import CATALOGUE, MODULES  # noqa: E402
from app.main import app  # noqa: E402
from app.services.organisation import module_level  # noqa: E402
from scripts.seed import seed_permission_matrix  # noqa: E402
from test_route_gating import ALLOWLIST, _dependencies, _walk  # noqa: E402

CODES = (
    ("read", "R"), ("create", "C"), ("write", "W"), ("delete", "D"), ("submit", "S"), ("cancel", "X"),
    ("amend", "A"), ("print", "P"), ("email", "E"), ("report", "Q"), ("download", "L"), ("export", "O"),
)
FIELD_GATES = (("read_pii", "pii"), ("read_restricted", "rst"))

# Columns: (role, short header). Business roles first, then practice, then the roles a firm
# person receives inside a client's books (never assigned by hand).
BUSINESS_ROLES = (
    ("Sales Manager", "SM"), ("Sales User", "SU"), ("Purchase Manager", "PM"), ("Purchase User", "PU"),
    ("Stock Manager", "StM"), ("Stock User", "StU"), ("Manufacturing Manager", "MfM"),
    ("Manufacturing User", "MfU"), ("Accounts Manager", "AM"), ("Accounts User", "AU"),
    ("Company Secretary", "CoS"), ("CS Associate", "CSA"), ("CS Trainee", "CST"),
    ("Compliance Reviewer", "CR"), ("Viewer", "VW"),
)
PRACTICE_ROLES = (("Practice Manager", "PrM"), ("Practice Staff", "PrS"), ("Practice Article", "PrA"))
PROJECTED_ROLES = (
    ("Practice Accountant", "PAc"), ("Practice Preparer", "PPr"), ("Practice Viewer", "PVw"),
    ("Delegated CA Bookkeeping", "DBk"), ("Delegated CA Preparer", "DPr"), ("Delegated GST Returns", "DGST"),
    ("Delegated TDS Returns", "DTDS"), ("Delegated Income Tax", "DIT"), ("Delegated CS Secretarial", "DCS"),
    ("Delegated CS Observer", "DObs"), ("Delegated CS Facts", "DFct"), ("Delegated CS Reports", "DRep"),
    ("Delegated CS Ledger", "DLed"), ("Delegated CS Banking", "DBnk"),
)


def cell(actions: set[str]) -> str:
    out = "".join(c for a, c in CODES if a in actions)
    gates = [g for a, g in FIELD_GATES if a in actions]
    if gates:
        out += " +" + "+".join(gates)
    return out or "·"


def _legend() -> str:
    codes = ", ".join(f"**{c}** {a}" for a, c in CODES)
    return (
        f"Action codes: {codes}. **+pii** sees personal fields unmasked (PAN, phone, bank details); "
        "**+rst** sees restricted fields (KYC tier). **·** no access. Owner (System Manager) and a "
        "practice Partner hold every action on every document type and are not shown."
    )


def _matrix_table(matrix: dict[str, dict[str, set[str]]], roles: tuple[tuple[str, str], ...]) -> list[str]:
    lines = []
    for module_key, module_label in MODULES.items():
        doctypes = [d for d, e in CATALOGUE.items() if e.module == module_key]
        if not doctypes:
            continue
        lines.append(f"\n### {module_label}\n")
        lines.append("| Document type | " + " | ".join(h for _, h in roles) + " |")
        lines.append("|---|" + "---|" * len(roles))
        for d in doctypes:
            cells = [cell(set(matrix.get(r, {}).get(d, set()))) for r, _ in roles]
            if all(c == "·" for c in cells):
                continue
            flag = " (doc)" if CATALOGUE[d].submittable else ""
            lines.append(f"| {d}{flag} | " + " | ".join(cells) + " |")
    return lines


def _levels_table(matrix: dict[str, dict[str, set[str]]], roles: tuple[tuple[str, str], ...]) -> list[str]:
    lines = ["| Role | " + " | ".join(MODULES.values()) + " |", "|---|" + "---|" * len(MODULES)]
    for role, _ in roles:
        perms = {d: set(a) for d, a in matrix.get(role, {}).items()}
        lines.append(f"| {role} | " + " | ".join(module_level(k, perms) for k in MODULES) + " |")
    return lines


def permission_matrix_md() -> str:
    matrix = seed_permission_matrix()
    head = [
        "# Mobile app: role permission matrix (generated)",
        "",
        f"> **Generated** {date.today().isoformat()} by `backend/scripts/export_mobile_reference.py` from "
        "`scripts/seed.py` (`seed_permission_matrix`) and `app/core/permission_catalogue.py`. Do not edit "
        "by hand: rerun the script. Companion to [MOBILE_APP_DEVELOPER_GUIDE.md](MOBILE_APP_DEVELOPER_GUIDE.md).",
        "> These are the **defaults** on a new database. An owner can customise any business role for their "
        "company (Setup → Roles), and the server re-reads roles on every request, so the app must take what a "
        "person can do from `GET /auth/me/access`, never from this table.",
        "",
        "## 1. Module level per role",
        "",
        "Levels as `GET /auth/me/access` reports them: **manage** (can cancel, amend or delete something in "
        "the module), **enter** (can create, edit or submit), **view** (reads its documents), **lookup** (reads "
        "only the lists other work picks from), **none**. An owner or partner is **full** everywhere.",
        "",
        "### Business roles",
        "",
        *_levels_table(matrix, BUSINESS_ROLES),
        "",
        "### Practice (firm) roles, in the firm's own organisation",
        "",
        *_levels_table(matrix, PRACTICE_ROLES),
        "",
        "### Roles a firm person holds inside a client's organisation (projected; never assigned by hand)",
        "",
        *_levels_table(matrix, PROJECTED_ROLES),
        "",
        "## 2. Business roles × document types",
        "",
        _legend(),
        "",
        "Column keys: " + ", ".join(f"**{h}** {r}" for r, h in BUSINESS_ROLES) + ". "
        "**(doc)** marks a submittable document (draft → submitted → cancelled).",
        *_matrix_table(matrix, BUSINESS_ROLES),
        "",
        "## 3. Practice roles × document types",
        "",
        _legend(),
        "",
        "Column keys: " + ", ".join(f"**{h}** {r}" for r, h in PRACTICE_ROLES) + ".",
        *_matrix_table(matrix, PRACTICE_ROLES),
        "",
        "## 4. Projected and delegated roles × document types",
        "",
        "What a firm person can do *inside a client's books*: managed clients through Practice "
        "Accountant / Preparer / Viewer (by the person's level on that client), connected businesses through "
        "the Delegated roles the business consented to. " + _legend(),
        "",
        "Column keys: " + ", ".join(f"**{h}** {r}" for r, h in PROJECTED_ROLES) + ".",
        *_matrix_table(matrix, PROJECTED_ROLES),
        "",
    ]
    return "\n".join(head)


def _route_permission(route: APIRoute) -> str:
    found = []
    for dep in _dependencies(route.dependant):
        qn = getattr(dep.call, "__qualname__", "")
        if "require_permission" in qn or "require_any_permission" in qn:
            cv = inspect.getclosurevars(dep.call).nonlocals
            if "pairs" in cv:
                found.append(" or ".join(f"{d}: {a}" for d, a in cv["pairs"]))
            else:
                found.append(f"{cv.get('doctype')}: {cv.get('action')}")
    if not found:
        try:
            src = inspect.getsource(route.endpoint)
        except OSError:  # pragma: no cover
            src = ""
        hits = re.findall(r'has_permission\([^)]*?"([^"]+)",\s*"([^"]+)"', src)
        found = [f"{d}: {a} (in handler)" for d, a in hits] or (["checked in handler"] if "has_permission" in src else [])
    return "; ".join(dict.fromkeys(found))


_REASONS = {
    "public": "public (no sign-in)",
    "about the signed-in user or their own organisation": "any signed-in user",
    "owner / partner only": "owner or partner (checked in service)",
    "platform admin only": "platform admin",
    "checks the doctype's own permission through a helper": "the doctype's own permission (resolved per call)",
}


def api_index_md() -> str:
    groups: dict[str, list[tuple[str, str, str, str]]] = defaultdict(list)
    for route in _walk(app.routes):
        if not isinstance(route, APIRoute):
            continue
        tag = (route.tags or ["other"])[0]
        for method in sorted(route.methods):
            perm = _route_permission(route)
            if not perm:
                note = ALLOWLIST.get((method, route.path), "")
                perm = next((v for k, v in _REASONS.items() if note.startswith(k)), note or "—")
            summary = (route.summary or route.name or "").replace("|", "/")
            path = route.path if route.path == "/health" else f"/api/v1{route.path}"
            groups[tag].append((method, path, summary, perm.replace("|", "/")))
    total = sum(len(v) for v in groups.values())
    lines = [
        "# Mobile app: API endpoint index (generated)",
        "",
        f"> **Generated** {date.today().isoformat()} by `backend/scripts/export_mobile_reference.py` from the "
        f"running FastAPI app ({total} operations). Do not edit by hand: rerun the script. Request and "
        "response bodies are in the live OpenAPI document (`/openapi.json`, `/docs`). Conventions, auth and "
        "errors: [MOBILE_APP_DEVELOPER_GUIDE.md](MOBILE_APP_DEVELOPER_GUIDE.md) §4.",
        "",
        "**Permission** is what the server checks before the handler runs, as `Document type: action`. "
        "`A or B` means either is enough. An owner (System Manager) passes every document-type check.",
        "",
    ]
    for tag in sorted(groups):
        lines += [f"## {tag}", "", "| Method | Path | What it does | Permission |", "|---|---|---|---|"]
        lines += [f"| {m} | `{p}` | {s} | {perm} |" for m, p, s, perm in groups[tag]]
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    docs = ROOT / "docs"
    (docs / "MOBILE_PERMISSION_MATRIX.md").write_text(permission_matrix_md(), encoding="utf-8")
    (docs / "MOBILE_API_REFERENCE_INDEX.md").write_text(api_index_md(), encoding="utf-8")
    print("wrote docs/MOBILE_PERMISSION_MATRIX.md and docs/MOBILE_API_REFERENCE_INDEX.md")


if __name__ == "__main__":
    main()
