"""Push delivery to registered phones: not connected yet.

Sending needs a provider decision (Firebase Cloud Messaging for both platforms, or APNs direct)
and its credentials. Until then ``send`` does nothing and the app reads the feed
(``GET /notifications``). When a provider is chosen, implement it here: look up the
``DeviceToken`` rows of each notification's recipient, send, and stamp ``pushed_at``.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.mobile import Notification


async def send(db: AsyncSession, notifications: list[Notification]) -> None:  # noqa: ARG001
    return None
