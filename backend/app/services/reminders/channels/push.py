"""Phone push: left out during development (decision D1), same slot as WhatsApp.

When the app goes to production, ``send`` looks up the person's ``device_tokens``, sends the
Firebase message of docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §9.6 (collapse id = notification id)
and stamps ``notifications.pushed_at``. Until then it answers "switched off".
"""

from __future__ import annotations

from app.core.config import get_settings
from app.services.reminders.channels.whatsapp import SendResult


def is_on() -> bool:
    return bool(get_settings().push_enabled)


async def send(*, user_id, notification) -> SendResult:  # noqa: ARG001
    if not is_on():
        return SendResult("skipped", "channel off")
    return SendResult("skipped", "push provider not implemented")
