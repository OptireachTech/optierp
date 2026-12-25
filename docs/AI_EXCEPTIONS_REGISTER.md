# AI Exceptions Register

> Referenced by [PRIVACY_IMPLEMENTATION_PLAN.md](PRIVACY_IMPLEMENTATION_PLAN.md) §5: "a short,
> living log, one line per named exception... so every deliberate deviation from default-deny is
> visible and reviewable instead of buried in a code comment nobody revisits."

The rule this file tracks deviations from: every outbound call to an external AI vendor goes
through `backend/app/services/ai_gateway.py` — the mandatory choke point for Tier-3 hard-blocking
and vendor approval (`docs/DATA_PRIVACY_ARCHITECTURE.md` §6). `backend/tests/unit/test_ai_call_sites.py`
enforces this at the file level: a module on the list below is allowed to import `httpx` and call
an AI-shaped host directly; any other module that does the same fails the build.

Update this file and that test's `ALLOWED_LEGACY_AI_CALL_SITES` together — the test checks a listed
exception still exists in the codebase, not that the list is complete or still justified. That
judgment is this table's job, reviewed on the cadence below.

| Module | Sends | Why excepted | Approved by | Since | Remove when |
|---|---|---|---|---|---|
| `backend/app/services/ocr.py` | one invoice image/PDF → OpenAI-compatible vision API, for line-item extraction | Shipped before the gateway existed; owned and actively developed by a separate engineer, outside this privacy work's scope — see `docs/PRIVACY_IMPLEMENTATION_PLAN.md` Phase 3's completion report | pending\* | 2026-09-18 | `extract_document()`'s completer is wrapped with `ai_gateway.gated(...)` (Phase 3 integration, tracked in the plan doc) |

\* Vendor-approval confirmation (no-training terms, retention, DPA — architecture §6 "Vendor
register") is a legal/procurement sign-off, not an engineering default; this row ships with
Tier-3 already hard-blocked at the gateway design level regardless, so the pending item is the
vendor paperwork, not the technical control. Fill in once confirmed.

**Cadence:** reviewed the same quarterly pass as the vendor register (`docs/PRIVACY_IMPLEMENTATION_PLAN.md`
§5) — still needed, still the smallest exception that does the job.

**2026-12-23:** the owner approved Cloudflare Workers AI (Clairic) as an AI vendor for document capture and visiting cards. It is recorded by the `CLAIRIC_VENDOR_APPROVED` setting (default true), not by `APPROVED_AI_VENDORS`. The Clairic call lives in `ai_gateway.py`, so it needs no exception here. Open: card images leaving India, and card-image retention.

**2026-12-23 (later):** the owner also allowed card and document images to leave India for Cloudflare's reading service (Cloudflare chooses the region). Each company can switch Document Capture off in Settings; `CAPTURE_MONTHLY_LIMIT` and `CAPTURE_UNSAVED_RETENTION_DAYS` are the cost and retention controls (both default to off). The retention period is still to be set by the owner.
