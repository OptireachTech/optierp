"""Emails for practice access requests (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §8.1).

Each builder returns ``(subject, html, text)``. Every value from a user is escaped. Links
point only to ``PUBLIC_BASE_URL``. No email asks for a password, and each one says where
the same request can be found in the app, so a careful owner never has to click a link to
act on it (plan §3.4).
"""

from __future__ import annotations

from datetime import datetime
from html import escape

from app.core.config import get_settings
from app.services.practice import advisor_text as words

def _product() -> str:
    return get_settings().product_name


def _footer_text() -> str:
    return (f"{_product()} never asks for your password by email. You can also review this request by "
            f"signing in to {_product()} yourself and opening Advisors.")


def consent_link(raw_token: str) -> str:
    # The token rides in the fragment: browsers never send it to a server or in a Referer.
    return f"{get_settings().public_base_url.rstrip('/')}/consent#t={raw_token}"


def _date(at: datetime) -> str:
    return at.strftime("%d %B %Y").lstrip("0")


def _wrap(inner: str) -> str:
    return (
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.55;'
        'color:#1f2937;max-width:620px">' + inner + "</div>"
    )


def _button(url: str, label: str) -> str:
    return (
        f'<p style="margin:22px 0"><a href="{escape(url)}" style="background:#1d4ed8;color:#ffffff;'
        'padding:11px 20px;border-radius:6px;text-decoration:none;font-weight:bold">'
        f"{escape(label)}</a></p>"
    )


def _firm(firm_name: str, firm_kind: str | None) -> str:
    return f"M/s {firm_name}, {words.firm_kind_label(firm_kind)}"


def _service_rows(services: list[str]) -> tuple[str, str]:
    chosen = words.ordered(services)
    html = "".join(
        f"<li><b>{escape(words.SERVICE_LABELS[s])}</b>: {escape(words.SERVICE_ACCESS[s])}</li>" for s in chosen
    )
    text = "\n".join(f"  - {words.SERVICE_LABELS[s]}: {words.SERVICE_ACCESS[s]}" for s in chosen)
    return html, text


def consent_letter(
    *,
    firm_name: str,
    firm_kind: str | None,
    sender_name: str,
    services: list[str],
    include_banking: bool,
    message: str | None,
    link: str,
    link_expires: datetime,
    reference: str,
    reminder: bool = False,
) -> tuple[str, str, str]:
    firm = _firm(firm_name, firm_kind)
    subject = (
        ("Reminder: " if reminder else "Action required: ")
        + f"authorise {firm} to access your business records on {_product()}"
    )
    rows_html, rows_text = _service_rows(services)
    books = bool(set(services) & words.BOOKS_SERVICES)
    banking = (words.BANKING_INCLUDED if include_banking else words.BANKING_EXCLUDED) if books else None
    note = words.SHARED_ACCESS_NOTE if words.shows_shared_access_note(services) else None
    excluded = "; ".join(words.ALWAYS_EXCLUDED)

    html = _wrap(
        "<p>Dear Sir / Madam,</p>"
        f"<p><b>{escape(firm)}</b> request access to your business records on {_product()}, so that they "
        f"can provide the professional services listed below. The request was sent by "
        f"{escape(sender_name)} on behalf of the firm.</p>"
        + (f'<p style="border-left:3px solid #d1d5db;padding-left:10px;color:#4b5563"><i>'
           f"{escape(message)}</i></p>" if message else "")
        + "<p><b>If you authorise this, the firm will be able to:</b></p>"
        f"<ul>{rows_html}</ul>"
        + (f"<p>{escape(note)}</p>" if note else "")
        + (f"<p>{escape(banking)}</p>" if banking else "")
        + f"<p><b>Not included:</b> {escape(excluded)}.</p>"
        f"<p><b>Period:</b> {escape(words.PERIOD)}</p>"
        "<p>You may remove services before consenting. Every action the firm takes is recorded and "
        "visible to you. Professional fees and the scope of professional work are agreed directly "
        f"between you and the firm; {escape(_product())} is not a party to them.</p>"
        + _button(link, "Review and respond")
        + f'<p style="font-size:12px;color:#6b7280">This link is valid until {_date(link_expires)}. '
        "No access is given unless you consent. If you were not expecting this request, you can "
        f"ignore this email. {escape(_footer_text())}</p>"
        f'<p style="font-size:12px;color:#6b7280">Reference {escape(reference)}</p>'
    )
    text = "\n".join(
        [
            "Dear Sir / Madam,",
            "",
            f"{firm} request access to your business records on {_product()}, so that they can provide the "
            f"professional services listed below. The request was sent by {sender_name} on behalf of the firm.",
            *(["", f'Their message: "{message}"'] if message else []),
            "",
            "If you authorise this, the firm will be able to:",
            rows_text,
            *(["", note] if note else []),
            *(["", banking] if banking else []),
            "",
            f"Not included: {excluded}.",
            f"Period: {words.PERIOD}",
            "",
            "You may remove services before consenting. Every action the firm takes is recorded and visible "
            "to you. Professional fees and the scope of professional work are agreed directly between you "
            f"and the firm; {_product()} is not a party to them.",
            "",
            f"Review and respond: {link}",
            f"(valid until {_date(link_expires)})",
            "",
            "No access is given unless you consent. If you were not expecting this request, you can ignore "
            f"this email. {_footer_text()}",
            "",
            f"Reference {reference}",
        ]
    )
    return subject, html, text


def access_live(
    *, firm_name: str, firm_kind: str | None, client_name: str, services: list[str], reference: str,
    consented_by: str, for_firm: bool,
) -> tuple[str, str, str]:
    firm = _firm(firm_name, firm_kind)
    labels = ", ".join(words.SERVICE_LABELS[s] for s in words.ordered(services))
    subject = f"Access is live: {firm_name} for {client_name} on {_product()}"
    if for_firm:
        opening = (f"{consented_by} has authorised your firm's access to the records of {client_name} "
                   f"on {_product()}. {client_name} now appears in your Practice client list.")
    else:
        opening = (f"You have authorised {firm} to access the records of {client_name} on {_product()}. "
                   "You can see who from the firm has access, and end it at any time, from Advisors.")
    body = [opening, f"Services: {labels}.",
            "The certificate of consent is attached when it could be produced, and can be downloaded from "
            + ("the client's page in Practice." if for_firm else "Advisors."),
            f"Consent reference {reference}"]
    html = _wrap("<p>Dear Sir / Madam,</p>" + "".join(f"<p>{escape(p)}</p>" for p in body))
    return subject, html, "Dear Sir / Madam,\n\n" + "\n\n".join(body)


def refused(*, recipient: str, reference: str, reason: str | None) -> tuple[str, str, str]:
    subject = f"Your access request {reference} was declined"
    body = [f"The business owner at {recipient} declined your request for access on {_product()}."]
    if reason:
        body.append(f'Their reason: "{reason}"')
    body.append("No access was given. You can send a new request from Practice if appropriate.")
    html = _wrap("<p>Dear Sir / Madam,</p>" + "".join(f"<p>{escape(p)}</p>" for p in body))
    return subject, html, "Dear Sir / Madam,\n\n" + "\n\n".join(body)


def expired(*, recipient: str, reference: str) -> tuple[str, str, str]:
    subject = f"Your access request {reference} expired"
    body = [f"The business owner at {recipient} did not respond to your request for access on {_product()} "
            "within 14 days, so it has expired. No access was given.",
            "You can send a new request from Practice."]
    html = _wrap("<p>Dear Sir / Madam,</p>" + "".join(f"<p>{escape(p)}</p>" for p in body))
    return subject, html, "Dear Sir / Madam,\n\n" + "\n\n".join(body)
