"""AI gateway — Privacy Phase 3/4 scaffolding (docs/PRIVACY_IMPLEMENTATION_PLAN.md,
docs/DATA_PRIVACY_ARCHITECTURE.md §6 "AI data governance").

**Status: interface only.** The OCR feature this is meant to gate
(``app/services/ocr.py``) is owned and actively developed by another engineer,
outside this privacy work's scope — integrating it here is deliberately
deferred rather than reimplemented or refactored in place. What ships now is
the extension point the architecture doc calls for, so that integration is a
call-site change in ``ocr.py`` later (wrap its completer with :func:`gated`
before passing it to ``extract_document()``), not a redesign of either module.
Tracked in ``docs/AI_EXCEPTIONS_REGISTER.md`` and enforced by
``tests/unit/test_ai_call_sites.py``: until that integration lands, ``ocr.py``
remains a named, dated exception to "every outbound AI call goes through this
module", not a silent gap.

Scope of what's actually implemented here — the **document/image call** path
only (architecture §6): a scanned page can't be aliased the way a structured
field can (the pixels are the extraction target itself), so the governance
that applies is a hard Tier-3 block plus an approved-vendor gate, not the
allow-list/aliasing scheme. The **structured-call** path (future: matching,
categorization, a copilot — real fields aliased via a per-tenant key before
they leave) has no consumer yet and isn't built here; it's a separate
extension point for whenever one exists, not implied by this module's current
shape.
"""

from __future__ import annotations

import uuid
from typing import Any, Protocol

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sensitivity import Sensitivity
from app.services.audit import log_read


class AIGatewayRefusedError(Exception):
    """The gateway refused the call outright — a Tier-3 hard block or an
    unapproved vendor. Callers should surface this as a definitive rejection,
    not retry: the refusal doesn't depend on transient state."""


class ChatComplete(Protocol):
    """Structurally identical to ``app/services/ocr.py``'s own ``ChatComplete``
    — duplicated on purpose rather than imported, so this module has no
    dependency on ``ocr.py`` (the integration direction is the other way:
    ``ocr.py`` will depend on this module, once wired up, not vice versa)."""

    async def __call__(self, messages: list[dict[str, Any]], settings: Any) -> str: ...


# Vendor approval is a business/legal decision — confirmed no-training terms,
# strictest available retention, a DPA where offered (architecture §6 "Vendor
# register") — not something this code can certify on its own. Grow this set
# only once that approval is actually confirmed and recorded in
# docs/AI_EXCEPTIONS_REGISTER.md; treat it the same as adding a tracked
# exception, not a routine code change. Named after this codebase's existing
# `ocr_provider` vocabulary ("openai" | "azure"), not a new one.
APPROVED_AI_VENDORS = frozenset({"openai"})


def vendor_approved(vendor: str, settings: Any | None = None) -> bool:
    """On the register in code, or Cloudflare once ops record the sign-off in the environment.

    ``cloudflare`` (Workers AI / Clairic) is deliberately not in :data:`APPROVED_AI_VENDORS`: the
    DPA and cross-border wording are a legal decision (plan section 5.1). ``CLAIRIC_VENDOR_APPROVED``
    is that decision recorded by whoever deploys, so enabling it needs no code change but is still an
    explicit, per-environment act that defaults to off."""
    if vendor in APPROVED_AI_VENDORS:
        return True
    return vendor == "cloudflare" and bool(getattr(settings, "clairic_vendor_approved", False))


async def check_call(
    *,
    vendor: str,
    sensitivity: Sensitivity,
    doctype: str | None = None,
    document_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    company_id: uuid.UUID | None = None,
    db: AsyncSession | None = None,
    settings: Any | None = None,
) -> None:
    """The gateway's checks for a call that is not chat-shaped (e.g. Clairic's typed fields):
    raises :class:`AIGatewayRefusedError` for an unapproved vendor or a Tier-3 document."""
    if not vendor_approved(vendor, settings):
        raise AIGatewayRefusedError(f"vendor '{vendor}' is not on the approved register")
    if sensitivity == "restricted":
        if db is not None:
            await log_read(db, doctype=doctype or "AI Gateway", document_id=document_id,
                           user_id=user_id, company_id=company_id)
        raise AIGatewayRefusedError("Tier-3 (restricted) document — cannot be sent to an external AI vendor")


def gated(
    complete: ChatComplete,
    *,
    vendor: str,
    sensitivity: Sensitivity,
    doctype: str | None = None,
    document_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    company_id: uuid.UUID | None = None,
    db: AsyncSession | None = None,
) -> ChatComplete:
    """Wrap a document/image ``ChatComplete``-shaped completer with the
    gateway's checks, returning something the same shape — a future caller
    swaps ``complete=openai_complete`` for
    ``complete=ai_gateway.gated(openai_complete, vendor="openai", sensitivity=...)``
    and nothing else about the call site changes.

    - Unapproved vendor: refused outright, no call attempted.
    - Tier-3 (``"restricted"``) — KYC, DIN, DOB, identity documents: hard-blocked
      at the gateway, not merely defaulted off (architecture §6). If a caller
      supplies ``db``/identifiers, the refusal itself is still logged as a
      Tier-3 access attempt via ``log_read()`` — the mandatory read-audit
      applies to the attempt, not only to a successful read.
    - Tier-1/2 document calls are the architecture's own named-exception
      carve-out (a scanned page can't be aliased) and pass through once the
      vendor check clears.
    """

    async def _call(messages: list[dict[str, Any]], settings: Any) -> str:
        if vendor not in APPROVED_AI_VENDORS:
            raise AIGatewayRefusedError(f"vendor '{vendor}' is not on the approved register")
        if sensitivity == "restricted":
            if db is not None:
                await log_read(
                    db,
                    doctype=doctype or "AI Gateway",
                    document_id=document_id,
                    user_id=user_id,
                    company_id=company_id,
                )
            raise AIGatewayRefusedError(
                "Tier-3 (restricted) document — cannot be sent to an external AI vendor"
            )
        return await complete(messages, settings)

    return _call


class ClairicError(Exception):
    """Clairic could not answer (not configured, rejected, timed out, unreadable reply).
    The capture falls back to the next extractor; the text is safe to show to a user."""


CLAIRIC_MODEL = "@cf/cloudflare/clairic"


async def clairic_run(body: dict[str, Any], settings: Any) -> dict[str, Any]:
    """POST one typed-extraction request to Workers AI and return the answer object.

    The only place that talks to Cloudflare (``tests/unit/test_ai_call_sites.py``). The call goes
    straight to ``api.cloudflare.com``: routing through AI Gateway with logging on would switch the
    zero-retention guarantee off. Neither the request nor the reply is logged, they hold the page.
    Callers must have passed :func:`check_call` first.
    """
    account, token = (settings.clairic_account_id or "").strip(), (settings.clairic_api_token or "").strip()
    if not account or not token:
        raise ClairicError("Clairic is not configured (CLAIRIC_ACCOUNT_ID / CLAIRIC_API_TOKEN).")
    url = f"{settings.clairic_api_base.rstrip('/')}/accounts/{account}/ai/run/{CLAIRIC_MODEL}"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(settings.clairic_timeout_seconds)) as client:
            response = await client.post(
                url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"model": CLAIRIC_MODEL, **body},
            )
    except httpx.TimeoutException as exc:
        raise ClairicError("Clairic timed out.") from exc
    except httpx.HTTPError as exc:
        raise ClairicError("Could not reach Clairic.") from exc
    if response.status_code in {401, 403}:
        raise ClairicError("The Clairic API token was rejected.")
    if response.status_code == 429:
        raise ClairicError("Clairic rate-limited this request.")
    if response.status_code >= 400:
        raise ClairicError(f"Clairic returned HTTP {response.status_code}.")
    try:
        data = response.json()
    except ValueError as exc:
        raise ClairicError("Clairic returned a non-JSON reply.") from exc
    # The REST API may wrap the answer in Cloudflare's {"result": ..., "success": ...} envelope;
    # the model page does not show which. Accept both.
    if isinstance(data, dict) and isinstance(data.get("result"), dict):
        if data.get("success") is False:
            raise ClairicError("Clairic reported a failure.")
        data = data["result"]
    if not isinstance(data, dict) or not isinstance(data.get("answers"), dict):
        raise ClairicError("Clairic returned an answer we could not read.")
    return data
