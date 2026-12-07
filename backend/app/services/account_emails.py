"""Emails about a person's own account: confirm the address, reset the password, join a
team, and the one-time code that confirms consent in the app (Phase 4).

Each builder returns ``(subject, html, text)``. The same rules as the advisor letters
(``practice/advisor_emails.py``): every value from a user is escaped, links point only to
``PUBLIC_BASE_URL``, and no email asks for a password.
"""

from __future__ import annotations

from datetime import datetime
from html import escape

from app.core.config import get_settings
from app.services.practice.advisor_emails import _button, _date, _wrap


def _product() -> str:
    return get_settings().product_name


def link(path: str, raw_token: str) -> str:
    # The token rides in the fragment, as on the consent link: never sent to a server or in a Referer.
    return f"{get_settings().public_base_url.rstrip('/')}/{path}#t={raw_token}"


def _small(text: str) -> str:
    return f'<p style="font-size:12px;color:#6b7280">{escape(text)}</p>'


def _never_password() -> str:
    return f"{_product()} never asks for your password by email."


def verify_email(*, first_name: str, url: str, expires: datetime) -> tuple[str, str, str]:
    subject = f"Confirm your email address for {_product()}"
    note = (f"This link is valid until {_date(expires)}. If you did not create an account on {_product()}, "
            f"ignore this email and nothing will happen. {_never_password()}")
    html = _wrap(
        f"<p>Dear {escape(first_name)},</p>"
        f"<p>Please confirm that this is your email address. We use it for your sign-in, for password "
        f"resets and for requests that need your consent.</p>"
        + _button(url, "Confirm my email address")
        + _small(note)
    )
    text = "\n".join([f"Dear {first_name},", "",
                      "Please confirm that this is your email address. We use it for your sign-in, for password "
                      "resets and for requests that need your consent.", "", f"Confirm: {url}", "", note])
    return subject, html, text


def reset_password(*, first_name: str, url: str, expires: datetime) -> tuple[str, str, str]:
    subject = f"Reset your {_product()} password"
    note = (f"This link works once, until {expires.strftime('%H:%M UTC on %d %B %Y').lstrip('0')}. If you did "
            f"not ask to reset your password, ignore this email: your password stays as it is. "
            f"{_never_password()}")
    html = _wrap(
        f"<p>Dear {escape(first_name)},</p>"
        "<p>We received a request to reset the password for your account. Choose a new one here:</p>"
        + _button(url, "Choose a new password")
        + "<p>Resetting signs you out on every device.</p>"
        + _small(note)
    )
    text = "\n".join([f"Dear {first_name},", "",
                      "We received a request to reset the password for your account. Choose a new one here:",
                      url, "", "Resetting signs you out on every device.", "", note])
    return subject, html, text


def team_invite(
    *, first_name: str, inviter: str, org_name: str, profile: str, profile_note: str, url: str, expires: datetime
) -> tuple[str, str, str]:
    subject = f"{inviter} invited you to join {org_name} on {_product()}"
    note = (f"This invitation is valid until {_date(expires)}. If you were not expecting it, ignore this "
            f"email. {_never_password()}")
    html = _wrap(
        f"<p>Dear {escape(first_name)},</p>"
        f"<p><b>{escape(inviter)}</b> has added you to <b>{escape(org_name)}</b> on {escape(_product())} "
        f"as <b>{escape(profile)}</b>: {escape(profile_note)}</p>"
        "<p>Choose your password to start. Nobody else knows it, and you sign in with this email "
        "address.</p>"
        + _button(url, "Accept and choose a password")
        + _small(note)
    )
    text = "\n".join([f"Dear {first_name},", "",
                      f"{inviter} has added you to {org_name} on {_product()} as {profile}: {profile_note}", "",
                      "Choose your password to start. Nobody else knows it, and you sign in with this email address.",
                      "", f"Accept: {url}", "", note])
    return subject, html, text


def consent_code(*, first_name: str, code: str, firm_name: str, business_name: str) -> tuple[str, str, str]:
    # Not in the subject: email_logs keeps subjects, and the code must exist only in the mailbox.
    subject = f"Your code to authorise {firm_name}"
    note = ("The code is valid for 10 minutes. If you did not just ask for it, do not share it with anyone, "
            f"and do not enter it. {_never_password()}")
    html = _wrap(
        f"<p>Dear {escape(first_name)},</p>"
        f"<p>Enter this code in {escape(_product())} to confirm that you authorise <b>{escape(firm_name)}</b> "
        f"to access the records of <b>{escape(business_name)}</b>:</p>"
        f'<p style="font-size:28px;font-weight:bold;letter-spacing:6px;margin:18px 0">{escape(code)}</p>'
        + _small(note)
    )
    text = "\n".join([f"Dear {first_name},", "",
                      f"Enter this code in {_product()} to confirm that you authorise {firm_name} to access the "
                      f"records of {business_name}:", "", f"    {code}", "", note])
    return subject, html, text
