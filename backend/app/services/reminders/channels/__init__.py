"""Every send goes through one channel interface (docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §8.10).

``in_app`` (the Notifications list) and ``email`` work. ``whatsapp`` and ``push`` exist and answer
"switched off" until a provider is configured, so the delivery log records ``skipped: channel off``
instead of failing, and switching one on later changes no finder, recipient rule or screen.

``enabled()`` is what the API lists to the apps: they draw one settings row per listed channel.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.config import get_settings


@dataclass(frozen=True)
class Channel:
    key: str
    label: str
    modes: tuple[str, ...]  # what a person may choose for it
    default_mode: str
    locked: bool = False  # in_app: always on while the type is on


IN_APP = Channel("in_app", "In the app", ("on",), "on", locked=True)
EMAIL = Channel("email", "Email", ("instant", "digest", "off"), "digest")
WHATSAPP = Channel("whatsapp", "WhatsApp", ("instant", "digest", "off"), "off")
PUSH = Channel("push", "Phone notification", ("on", "off"), "on")

ALL: tuple[Channel, ...] = (IN_APP, EMAIL, WHATSAPP, PUSH)
BY_KEY = {c.key: c for c in ALL}


def enabled() -> list[Channel]:
    """The channels switched on, in display order."""
    settings = get_settings()
    out = [IN_APP, EMAIL]
    if settings.whatsapp_enabled and settings.whatsapp_provider:
        out.append(WHATSAPP)
    if settings.push_enabled:
        out.append(PUSH)
    return out


def enabled_keys() -> set[str]:
    return {c.key for c in enabled()}
