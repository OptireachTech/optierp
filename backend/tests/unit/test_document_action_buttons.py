"""Submit, Cancel and Amend buttons show only to someone who may use them (access plan Phase 5).

The server refuses those actions without the permission; the screen should not offer them. This
reads every Vue screen and finds each ``<button>`` that submits, cancels or amends a document:

* a call like ``action('submit')``, ``docAction('cancel')`` or ``act('amend')``; or
* a handler whose function posts to ``…/submit``, ``…/cancel`` or ``…/amend``.

Such a button must be shown under a permission check: its ``v-if`` calls ``can(…)``
(``access.can`` or ``perms.can``), or names a ``canX`` computed whose body does.
"""

from __future__ import annotations

import re
from pathlib import Path

VIEWS = Path(__file__).resolve().parents[3] / "frontend/src/views"

BUTTON = re.compile(r"<button\b((?:[^>\"']|\"[^\"]*\"|'[^']*')*)>", re.S)
ATTR = re.compile(r"""(v-if|@click)=("([^"]*)"|'([^']*)')""", re.S)
DOC_ACTION_CALL = re.compile(r"""\b\w+\(\s*['"](submit|cancel|amend)['"]\s*\)""")
POSTS_DOC_ACTION = re.compile(r"""/(submit|cancel|amend)\b[`'"]""")


def _function_body(script: str, name: str) -> str:
    match = re.search(rf"(?:async\s+)?function\s+{re.escape(name)}\s*\(.*?\n\}}", script, re.S)
    return match.group(0) if match else ""


def _computed_body(script: str, name: str) -> str:
    match = re.search(rf"const\s+{re.escape(name)}\s*=\s*computed\(.*?\n?\);", script, re.S)
    return match.group(0) if match else ""


def _attrs(tag: str) -> dict[str, str]:
    return {m.group(1): (m.group(3) if m.group(3) is not None else m.group(4)) for m in ATTR.finditer(tag)}


def _is_document_action(click: str, script: str) -> bool:
    if DOC_ACTION_CALL.search(click):
        return True
    handler = re.fullmatch(r"\s*(\w+)(?:\(\s*\))?\s*", click)
    return bool(handler and POSTS_DOC_ACTION.search(_function_body(script, handler.group(1))))


def _is_guarded(condition: str, script: str) -> bool:
    if re.search(r"\bcan\(", condition):
        return True
    return any(re.search(r"\.can\(", _computed_body(script, name))
               for name in re.findall(r"\b(can[A-Z]\w*)\b", condition))


def _unguarded() -> list[str]:
    problems = []
    for path in sorted(VIEWS.rglob("*.vue")):
        source = path.read_text(encoding="utf-8")
        script = "\n".join(re.findall(r"<script[^>]*>(.*?)</script>", source, re.S))
        for match in BUTTON.finditer(source):
            attrs = _attrs(match.group(1))
            if "@click" not in attrs or not _is_document_action(attrs["@click"], script):
                continue
            if not _is_guarded(attrs.get("v-if", ""), script):
                line = source.count("\n", 0, match.start()) + 1
                problems.append(f"{path.relative_to(VIEWS)}:{line}: {attrs['@click']!r} shown without a permission check")
    return problems


def test_the_scan_finds_the_main_document_screens():
    found = set()
    for path in VIEWS.rglob("*.vue"):
        source = path.read_text(encoding="utf-8")
        script = "\n".join(re.findall(r"<script[^>]*>(.*?)</script>", source, re.S))
        if any("@click" in (a := _attrs(m.group(1))) and _is_document_action(a["@click"], script)
               for m in BUTTON.finditer(source)):
            found.add(path.stem)
    expected = {"InvoiceFormView", "OrderFormView", "FulfilmentView", "StockEntryFormView", "MaterialRequestFormView",
                "StockReconciliationFormView", "BomDetailView", "WorkOrderDetailView", "AssetDetailView",
                "QualityInspectionDetailView", "SubcontractJobDetailView", "JournalEntryDetailView",
                "PaymentEntryDetailView"}
    assert expected <= found, expected - found


def test_every_submit_cancel_and_amend_button_checks_permission():
    problems = _unguarded()
    assert not problems, "\n".join(problems)
