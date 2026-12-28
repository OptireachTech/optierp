"""One-time codes to a mobile number: how they are made, kept and delivered.

Used by sign-in by mobile number (``app.services.otp_login``) and by confirming a number
(``PUT /me/mobile``). Delivery is chosen by ``OTP_DELIVERY``:

* ``simulated``: nothing is sent. The API hands the code back so the app can show it, and the
  person copies it in. For development only, until a real sender is chosen: anyone who knows a
  number could sign in with it, so ``production_guard`` refuses it in production and staging.
* ``whatsapp``: through the WhatsApp channel (needs it switched on and a provider adapter).
* ``off``: no codes.

Left empty, it is ``simulated`` on a development machine and otherwise WhatsApp when that is on.
SMS is not built (it needs DLT registration first); it will be one more branch in ``deliver``.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

SIMULATED = "simulated"
WHATSAPP = "whatsapp"
_DEV_ENVIRONMENTS = frozenset({"development", "dev", "local", "test"})


def channel() -> str | None:
    """How codes go out now: ``simulated``, ``whatsapp`` or None (no codes)."""
    from app.services.reminders.channels import whatsapp  # noqa: PLC0415

    settings = get_settings()
    chosen = (settings.otp_delivery or "").strip().lower()
    if not chosen:
        if settings.environment.strip().lower() in _DEV_ENVIRONMENTS:
            return SIMULATED
        return WHATSAPP if whatsapp.is_on() else None
    if chosen == SIMULATED:
        return SIMULATED
    if chosen == WHATSAPP:
        return WHATSAPP if whatsapp.is_on() else None
    return None


def trusted_number(user) -> str | None:  # noqa: ANN001 -- app.models.core.User
    """The person's confirmed number, if it may be used now. One confirmed in simulation counts only
    while codes are still simulated; real messages and real sign-in need a real confirmation."""
    if not user or not user.mobile or user.mobile_verified_at is None:
        return None
    if user.mobile_verified_via == SIMULATED and channel() != SIMULATED:
        return None
    return user.mobile


def new_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def code_hash(number: str, code: str) -> str:
    """Keyed with the server secret and the number, so a copied table does not give the codes away
    by trying all million of them."""
    key = get_settings().secret_key.encode("utf-8")
    return hmac.new(key, f"{number}:{code.strip()}".encode(), hashlib.sha256).hexdigest()


def same_code(stored_hash: str, number: str, code: str) -> bool:
    return hmac.compare_digest(stored_hash, code_hash(number, code))


@dataclass(frozen=True)
class Delivery:
    channel: str | None
    sent: bool
    # Only in simulation: the code itself, for the app to show.
    simulated_code: str | None = None


async def deliver(number: str, code: str, *, purpose: str) -> Delivery:
    """Send ``code`` to ``number``. ``purpose`` is ``sign_in`` or ``confirm_number``."""
    how = channel()
    if how == SIMULATED:
        logger.info("otp_simulated", purpose=purpose)
        return Delivery(SIMULATED, True, code)
    if how == WHATSAPP:
        from app.services.reminders.channels import whatsapp  # noqa: PLC0415

        result = await whatsapp.send_code(number, code)
        if result.status != "sent":
            logger.warning("otp_not_sent", purpose=purpose, channel=WHATSAPP, reason=result.reason)
        return Delivery(WHATSAPP, result.status == "sent")
    return Delivery(None, False)
