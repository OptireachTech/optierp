"""AI-call-site guard — `app/services/ai_gateway.py` is the only module allowed
to make an outbound call to an external AI vendor (docs/PRIVACY_IMPLEMENTATION_PLAN.md
Phase 3/4; docs/DATA_PRIVACY_ARCHITECTURE.md §6). Static, introspection-only —
same idiom as `test_rls_coverage.py` and `test_sensitivity_coverage.py`: a new
ungated AI call site fails the build at review time, not after data has
already left the process.

Phase 3 is currently deferred: the OCR feature itself (`app/services/ocr.py`)
is owned and actively developed by another engineer, outside this privacy
work's scope, and predates the gateway. Rather than pretend that gap doesn't
exist, it's a tracked, named, dated exception — see
`docs/AI_EXCEPTIONS_REGISTER.md`. This test enforces two things: no *new*
file joins that list unannounced, and every file already on it still exists
(a stale entry would hide a regression this test can't otherwise catch —
e.g. the exception being deleted along with the code it excused, silently
narrowing what's actually covered).
"""

from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2] / "app"

GATEWAY_MODULE = "app/services/ai_gateway.py"

# One entry per docs/AI_EXCEPTIONS_REGISTER.md row. Keep the two in sync —
# this test checks the exception still exists, not that it's still justified;
# that judgment call belongs in the register and the quarterly review it
# describes (docs/PRIVACY_IMPLEMENTATION_PLAN.md §5).
ALLOWED_LEGACY_AI_CALL_SITES = frozenset({"app/services/ocr.py"})

# "This httpx usage is an outbound call to an AI vendor", not just any HTTP
# client — a future non-AI integration (e.g. GSP/e-invoicing) importing httpx
# shouldn't false-positive here. Matches the vocabulary this codebase's own
# OCR module already uses (provider names, chat-completion shaped payloads).
_AI_SHAPED_MARKERS = ("openai", "anthropic", "gpt-", "gpt4", "claude-", "chat/completions", "vision")


def _relpath(path: Path) -> str:
    return path.relative_to(APP_DIR.parent).as_posix()


def _looks_like_a_direct_ai_call(path: Path) -> bool:
    text = path.read_text(encoding="utf-8")
    if "import httpx" not in text:
        return False
    lowered = text.lower()
    return any(marker in lowered for marker in _AI_SHAPED_MARKERS)


def test_only_the_gateway_calls_an_ai_vendor_directly() -> None:
    allowed = {GATEWAY_MODULE, *ALLOWED_LEGACY_AI_CALL_SITES}
    offenders = [
        _relpath(path)
        for path in sorted(APP_DIR.rglob("*.py"))
        if _relpath(path) not in allowed and _looks_like_a_direct_ai_call(path)
    ]
    assert not offenders, (
        "these modules appear to call an AI vendor directly instead of through "
        f"app/services/ai_gateway.py — either route the call through the gateway, or add "
        f"a dated entry to docs/AI_EXCEPTIONS_REGISTER.md and this test's allow-list: {offenders}"
    )


def test_tracked_ai_exceptions_still_exist() -> None:
    missing = [rel for rel in ALLOWED_LEGACY_AI_CALL_SITES if not (APP_DIR.parent / rel).exists()]
    assert not missing, (
        f"docs/AI_EXCEPTIONS_REGISTER.md lists exceptions that no longer exist in the "
        f"codebase — remove them from both places: {missing}"
    )
