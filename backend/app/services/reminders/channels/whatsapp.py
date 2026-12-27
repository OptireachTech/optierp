"""WhatsApp channel: built ready, switched off (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §8.10).

WhatsApp only allows business-started messages from templates Meta has approved, with numbered
blanks. Each reminder type has its template here, written now, so switching on is: choose the
provider (decision D9), get these templates approved, put the provider's keys in the environment,
set ``WHATSAPP_ENABLED`` and ``WHATSAPP_PROVIDER``, and implement ``_provider_send`` for it.

Until then ``send`` answers "switched off" and nothing leaves the application. Even once on, a
message is sent only to a verified number with an opt-in on record, within the company's monthly
cap (OptiReach pays, decision D10); otherwise the reminder goes by email.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.config import get_settings

# type key -> (template name, category, the template text with numbered blanks)
TEMPLATES: dict[str, tuple[str, str, str]] = {
    "receivable.invoice_overdue": (
        "invoice_overdue_v1", "utility", "Invoice {{1}} for {{2}} ({{3}}) is {{4}} days overdue. Open: {{5}}"),
    "payable.bill_due_soon": (
        "bill_due_soon_v1", "utility", "Bill {{1}} from {{2}} ({{3}}) is due on {{4}}. Open: {{5}}"),
    "payable.bill_overdue": (
        "bill_overdue_v1", "utility", "Bill {{1}} from {{2}} ({{3}}) is {{4}} days overdue. Open: {{5}}"),
    "gst.return_due": ("gst_return_due_v1", "utility", "{{1}} for {{2}} is due on {{3}}. Open: {{4}}"),
    "gst.return_late": (
        "gst_return_late_v1", "utility",
        "{{1}} for {{2}} was due on {{3}} and is not marked filed. Mark it filed if it is done: {{4}}"),
    "tds.deposit_due": ("tds_deposit_due_v1", "utility", "Deposit TDS of {{1}} for {{2}} by {{3}}. Open: {{4}}"),
    "tds.return_due": ("tds_return_due_v1", "utility", "TDS return {{1}} is due on {{2}}. Open: {{3}}"),
    "incometax.advance_tax_due": (
        "advance_tax_due_v1", "utility", "Advance tax instalment due {{1}}: shortfall {{2}}. Open: {{3}}"),
    "cosec.filing_due": ("roc_filing_due_v1", "utility", "{{1}} for {{2}} is due on {{3}}. Open: {{4}}"),
    "cosec.filing_overdue": (
        "roc_filing_overdue_v1", "utility", "{{1}} for {{2}} is {{3}} days overdue. Open: {{4}}"),
    "cosec.task_due": ("task_due_v1", "utility", "Task \"{{1}}\" is due {{2}}. Open: {{3}}"),
    "cosec.approval_waiting": ("approval_waiting_v1", "utility", "{{1}} asks you to approve: {{2}}. Open: {{3}}"),
    "requests.client_silent": (
        "client_silent_v1", "utility", "{{1}} has not answered \"{{2}}\" after {{3}} reminders. Open: {{4}}"),
    "access.consent_waiting": (
        "consent_waiting_v1", "utility", "{{1}} asks to see your company's records. Approve or decline: {{2}}"),
    # Outsiders (company settings): the existing upload or payment link is the last blank.
    "ext.client_documents": (
        "client_documents_v1", "utility",
        "Dear {{1}}, {{2}} still needs {{3}} items for \"{{4}}\", due {{5}}. Send them here: {{6}}"),
    "ext.customer_payment": (
        "payment_reminder_v1", "utility", "Dear {{1}}, invoice {{2}} for {{3}} was due on {{4}}. View or pay: {{5}}"),
    # One message for many (flood control and the quiet-hours summary).
    "summary": ("daily_summary_v1", "utility", "You have {{1}} new notifications in OptiERP: {{2}}"),
}


@dataclass
class SendResult:
    status: str  # sent | skipped | failed
    reason: str | None = None
    provider_message_id: str | None = None


def is_on() -> bool:
    settings = get_settings()
    return bool(settings.whatsapp_enabled and settings.whatsapp_provider)


async def send(*, number: str | None, type_key: str, values: list[str]) -> SendResult:
    """Send one template message. Answers "channel off" while WhatsApp is switched off."""
    if not is_on():
        return SendResult("skipped", "channel off")
    if not number:
        return SendResult("skipped", "no verified number")
    if type_key not in TEMPLATES:
        return SendResult("skipped", "no template for this type")
    return await _provider_send(number, TEMPLATES[type_key][0], values)


async def _provider_send(number: str, template: str, values: list[str]) -> SendResult:  # noqa: ARG001
    """The provider adapter (Meta Cloud API or an Indian partner, decision D9). Not built: no
    provider is chosen, so this never runs while ``is_on()`` is false."""
    return SendResult("skipped", f"provider {get_settings().whatsapp_provider!r} not implemented")


async def send_code(number: str, code: str) -> SendResult:  # noqa: ARG001
    """The confirmation code for a new number (an authentication template)."""
    if not is_on():
        return SendResult("skipped", "channel off")
    return await _provider_send(number, "verify_code_v1", [code])
