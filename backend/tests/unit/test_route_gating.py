"""Every API route checks a permission, or is listed here with the reason it need not.

docs/USER_AND_ACCESS_MANAGEMENT_PLAN.md Phase 0. Once owners give people narrow roles, a
route with no permission check is reachable by *every* role in the company (a Sales User,
a visiting CA's article). This test keeps that set explicit: a new route must either depend
on ``require_permission`` / ``require_any_permission``, call ``has_permission`` in its body,
or be added below with a reason. An entry that is no longer needed fails too, so the list
cannot rot.
"""

from __future__ import annotations

import inspect

from fastapi.routing import APIRoute

from app.main import app

PUBLIC = "public: no signed-in user (sign-in flows, or a link/token that is itself the authority)"
SELF = "about the signed-in user or their own organisation; returns nothing role-specific"
OWNER = "owner / partner only, checked in the service (organisation.is_admin, appointments.require_requester)"
PLATFORM = "platform admin only (permissions.is_platform_admin)"
HELPER = "checks the doctype's own permission through a helper (registry descriptor / report registry)"
DRAFT_EDIT = (
    "checks Write in the service, per document (draft_documents.load_editable_draft), so an if_owner "
    "grant covers the person's own drafts; a route-level check would refuse those grants"
)

ALLOWLIST: dict[tuple[str, str], str] = {
    ("GET", "/health"): PUBLIC,
    # --- auth --------------------------------------------------------------------------
    **{("POST", f"/auth/{p}"): PUBLIC for p in (
        "login", "refresh", "signup", "forgot-password", "reset-password", "reset-password/resolve",
        "invite/accept", "invite/resolve", "otp/request", "otp/verify",
    )},
    ("GET", "/auth/signup-options"): PUBLIC,
    ("GET", "/auth/me"): SELF,
    ("GET", "/auth/me/access"): SELF,
    # --- mobile: the signed-in person's own queues (each draft's doctype is checked for Submit inside)
    ("GET", "/me/pending"): "the caller's own queue; each document type is filtered by their Submit permission",
    ("GET", "/dashboard"): "the caller's own Home cards; each card is filtered by read on the document types behind it (services/dashboard.CARDS)",
    ("GET", "/me/pending/count"): "the caller's own queue; each document type is filtered by their Submit permission",
    ("POST", "/devices"): SELF,
    ("DELETE", "/devices"): SELF,
    ("GET", "/notifications"): SELF,
    ("GET", "/notifications/unread-count"): SELF,
    ("POST", "/notifications/read-all"): SELF,
    ("POST", "/notifications/{notification_id}/read"): SELF,
    # Reminders (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §9.2, §9.4): the caller's own notifications
    # and settings; which types they see is worked out from the roles they hold now.
    ("GET", "/notifications/companies"): SELF,
    ("POST", "/notifications/{notification_id}/unread"): SELF,
    ("POST", "/notifications/{notification_id}/snooze"): SELF,
    ("POST", "/notifications/{notification_id}/mute"): SELF,
    ("GET", "/notifications/{notification_id}/group"): SELF,
    ("GET", "/notifications/{notification_id}/why"): SELF,
    ("GET", "/me/reminders"): SELF,
    ("PUT", "/me/reminders/types/{key}"): SELF,
    ("DELETE", "/me/reminders/types/{key}"): SELF,
    ("PUT", "/me/reminders/general"): SELF,
    ("GET", "/me/reminders/mutes"): SELF,
    ("DELETE", "/me/reminders/mutes/{mute_id}"): SELF,
    ("PUT", "/me/mobile"): SELF,
    ("POST", "/me/mobile/verify"): SELF,
    **{("POST", f"/auth/{p}"): SELF for p in (
        "change-password", "logout", "switch-company", "verify-email", "verify-email/resend",
    )},
    # --- consent links, portals, practice invitations -----------------------------------
    **{("POST", f"/consent/{p}"): PUBLIC for p in ("decide", "details", "report", "resolve")},
    ("GET", "/consent/app/{request_id}"): OWNER,
    ("POST", "/consent/app/{request_id}/code"): OWNER,
    ("POST", "/consent/app/{request_id}/decide"): OWNER,
    ("GET", "/portal/c/{token}"): PUBLIC,
    ("POST", "/portal/c/{token}/acknowledge"): PUBLIC,
    ("POST", "/portal/c/{token}/comments"): PUBLIC,
    ("GET", "/portal/c/{token}/documents/{document_id}"): PUBLIC,
    ("GET", "/portal/r/{token}"): PUBLIC,
    ("POST", "/portal/r/{token}/respond"): PUBLIC,
    ("GET", "/portal/v/{token}"): PUBLIC,
    # Client request lists (workbench plan 2.5): the client_upload token is the authority, and it
    # answers one list only; what it sends waits for the firm to accept it.
    ("GET", "/portal/u/{token}"): PUBLIC,
    **{("POST", f"/portal/u/{{token}}/items/{{item_id}}/{p}"): PUBLIC for p in ("file", "figure", "note")},
    ("GET", "/portal/v/{token}/documents"): PUBLIC,
    ("GET", "/portal/v/{token}/documents/{document_id}"): PUBLIC,
    ("POST", "/practice-invites/claim"): PUBLIC,
    ("POST", "/practice-invites/resolve"): PUBLIC,
    # --- the organisation: team and advisors --------------------------------------------
    ("GET", "/organisation"): SELF,
    ("GET", "/organisation/getting-started"): SELF,
    ("GET", "/organisation/team"): OWNER,
    ("POST", "/organisation/team"): OWNER,
    ("PATCH", "/organisation/team/{member_id}"): OWNER,
    ("DELETE", "/organisation/team/{member_id}"): OWNER,
    ("GET", "/organisation/access-options"): OWNER,
    ("GET", "/organisation/access-review"): OWNER,
    ("POST", "/organisation/access-preview"): OWNER,
    ("PUT", "/organisation/team/{member_id}/document-scope"): OWNER,
    ("GET", "/organisation/roles"): OWNER,
    ("GET", "/organisation/roles/{role}"): OWNER,
    ("PUT", "/organisation/roles/{role}"): OWNER,
    ("DELETE", "/organisation/roles/{role}"): OWNER,
    ("GET", "/organisation/team/{member_id}/access"): OWNER,  # or the member themselves
    ("POST", "/organisation/team/{member_id}/resend-invite"): OWNER,
    ("POST", "/organisation/team/{member_id}/reset-password"): OWNER,
    ("POST", "/organisation/team/{member_id}/send-reset-link"): OWNER,
    ("GET", "/organisation/advisors"): OWNER,
    ("POST", "/organisation/advisors/accept"): OWNER,
    ("POST", "/organisation/advisors/preview"): OWNER,
    ("GET", "/organisation/advisors/appointments"): OWNER,
    ("POST", "/organisation/advisors/appointments"): OWNER,
    ("POST", "/organisation/advisors/appointments/{request_id}/resend"): OWNER,
    ("POST", "/organisation/advisors/appointments/{request_id}/withdraw"): OWNER,
    ("GET", "/organisation/advisors/directory"): OWNER,
    ("POST", "/organisation/advisors/lookup"): OWNER,
    ("GET", "/organisation/advisors/pending"): OWNER,
    ("POST", "/organisation/advisors/pending/{request_id}/resend"): OWNER,
    ("PATCH", "/organisation/advisors/{engagement_id}"): OWNER,
    ("GET", "/organisation/advisors/{engagement_id}/consent.pdf"): OWNER,
    ("POST", "/organisation/advisors/{engagement_id}/end"): OWNER,
    # --- platform administration --------------------------------------------------------
    ("GET", "/platform/practices"): PLATFORM,
    ("GET", "/platform/practices/reports"): PLATFORM,
    ("POST", "/platform/practices/reports/{report_id}/resolve"): PLATFORM,
    ("POST", "/platform/practices/{company_id}/suspend"): PLATFORM,
    ("POST", "/platform/practices/{company_id}/verify"): PLATFORM,
    # --- generic engines ----------------------------------------------------------------
    ("GET", "/registry/{doctype}"): HELPER,
    ("POST", "/registry/{doctype}"): HELPER,
    ("GET", "/registry/{doctype}/tree"): HELPER,
    ("GET", "/registry/{doctype}/{doc_id}"): HELPER,
    ("PATCH", "/registry/{doctype}/{doc_id}"): HELPER,
    ("DELETE", "/registry/{doctype}/{doc_id}"): HELPER,
    ("GET", "/meta/{doctype}"): HELPER,
    # Edit a draft: the same body as create, rewritten in place (mobile item 7).
    **{("PUT", path): DRAFT_EDIT for path in (
        "/quotations/{doc_id}", "/sales-orders/{doc_id}", "/sales-invoices/{invoice_id}",
        "/delivery-notes/{doc_id}", "/purchase-orders/{doc_id}", "/purchase-invoices/{invoice_id}",
        "/purchase-receipts/{doc_id}", "/payment-entries/{doc_id}", "/journal-entries/{doc_id}",
        "/stock-entries/{doc_id}", "/material-requests/{doc_id}", "/stock-reconciliations/{doc_id}",
    )},
    ("GET", "/analytics/reports/{report_id}"): HELPER,
    ("GET", "/analytics/reports/{report_id}/export"): HELPER,
    # --- small reads every signed-in user needs to draw the app -------------------------
    ("GET", "/settings/module-flags"): SELF,
    ("GET", "/ocr/status"): SELF,
}

_MARKERS = ("require_permission", "require_any_permission", "has_permission")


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


def _gated(route: APIRoute) -> bool:
    for dep in _dependencies(route.dependant):
        if any(m in getattr(dep.call, "__qualname__", "") for m in _MARKERS):
            return True
    try:
        source = inspect.getsource(route.endpoint)
    except OSError:  # pragma: no cover
        return False
    return any(m in source for m in _MARKERS)


def _routes() -> list[tuple[str, str, bool]]:
    out = []
    for route in _walk(app.routes):
        if isinstance(route, APIRoute):
            gated = _gated(route)
            out.extend((method, route.path, gated) for method in route.methods)
    return out


def test_every_route_checks_a_permission_or_is_allowlisted():
    unexplained = sorted(f"{m} {p}" for m, p, gated in _routes() if not gated and (m, p) not in ALLOWLIST)
    assert not unexplained, (
        "Routes with no permission check (add require_permission, or add them to ALLOWLIST "
        "in tests/unit/test_route_gating.py with a reason):\n" + "\n".join(unexplained)
    )


def test_allowlist_has_no_stale_entries():
    routes = {(m, p): gated for m, p, gated in _routes()}
    stale = sorted(f"{m} {p}" for (m, p) in ALLOWLIST if (m, p) not in routes or routes[(m, p)])
    assert not stale, f"Allowlisted routes that no longer exist or now check a permission (remove them): {stale}"
