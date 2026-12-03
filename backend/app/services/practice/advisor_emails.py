"""Emails for practice access requests (docs/CA_CS_ADVISOR_CONSENT_PLAN.md §8.1).

Each builder returns ``(subject, html, text)``. Every value from a user is escaped. Links
point only to ``PUBLIC_BASE_URL``. No email asks for a password, and each one says where
the same request can be found in the app, so a careful owner never has to click a link to
act on it (plan §3.4).
"""

from __future__ import annotations

from datetime import date, datetime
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


def report_link(consent_url: str) -> str:
    """The same consent link, opening straight on "I was not expecting this" (Phase 4)."""
    return f"{consent_url}&r=1"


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
    books = "books" in services
    banking = (words.BANKING_INCLUDED if include_banking else words.BANKING_EXCLUDED) if books else None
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
        + (f"<p>{escape(banking)}</p>" if banking else "")
        + f"<p><b>Not included:</b> {escape(excluded)}.</p>"
        f"<p><b>Period:</b> {escape(words.PERIOD)}</p>"
        "<p>You may remove services before consenting. Every action the firm takes is recorded and "
        "visible to you. Professional fees and the scope of professional work are agreed directly "
        f"between you and the firm; {escape(_product())} is not a party to them.</p>"
        + _button(link, "Review and respond")
        + f'<p style="font-size:12px;color:#6b7280">This link is valid until {_date(link_expires)}. '
        "No access is given unless you consent. If you were not expecting this request, you can "
        f'ignore this email, or <a href="{escape(report_link(link))}" style="color:#6b7280">report it</a>. '
        f"{escape(_footer_text())}</p>"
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
            f"this email, or report it: {report_link(link)}",
            _footer_text(),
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


# --- Phase 2: the business chooses (plan §6.2-6.6) -------------------------------------


def app_link(path: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}{path}"


def practice_invite_link(raw_token: str) -> str:
    return app_link(f"/practice-invite#t={raw_token}")


def _plain(paragraphs: list[str]) -> tuple[str, str]:
    html = _wrap("<p>Dear Sir / Madam,</p>" + "".join(f"<p>{escape(p)}</p>" for p in paragraphs))
    return html, "Dear Sir / Madam,\n\n" + "\n\n".join(paragraphs)


def appointment_letter(
    *,
    business_name: str,
    firm_name: str,
    firm_kind: str | None,
    firm_invited: bool,
    requested_by: str,
    services: list[str],
    include_banking: bool,
    message: str | None,
    link: str,
    link_expires: datetime,
    reference: str,
    reminder: bool = False,
    amending: bool = False,
) -> tuple[str, str, str]:
    """To the business's owner(s): confirm the appointment their business set up, or (with
    ``amending``) the services it is adding for a practice it already has."""
    firm = _firm(firm_name, firm_kind)
    subject = (("Reminder: " if reminder else "Action required: ")
               + (f"confirm new services for {firm}, advisor to {business_name}" if amending
                  else f"confirm the appointment of {firm}, as advisor to {business_name}"))
    rows_html, rows_text = _service_rows(services)
    books = "books" in services
    banking = (words.BANKING_INCLUDED if include_banking else words.BANKING_EXCLUDED) if books else None
    invited = (f"{firm_name} is not on {_product()} yet. After you consent, we invite them to join; access "
               "starts only if they accept.") if firm_invited else (
               f"After you consent, {firm_name} is asked to accept. Access starts only when they do.")
    lead = (f"{requested_by} has asked for {firm}, already an advisor to {business_name} on {_product()}, to "
            "take on more work. The list below is everything they would do; as an owner, your consent is needed "
            "before anything changes.") if amending else (
            f"{requested_by} has set up the appointment of {firm} as an advisor to {business_name} on "
            f"{_product()}. As an owner of {business_name}, your consent is needed before anything is shared.")
    excluded = "; ".join(words.ALWAYS_EXCLUDED)
    html = _wrap(
        "<p>Dear Sir / Madam,</p>"
        f"<p>{escape(lead)}</p>"
        + (f'<p style="border-left:3px solid #d1d5db;padding-left:10px;color:#4b5563"><i>{escape(message)}</i></p>'
           if message else "")
        + "<p><b>If you consent, the firm will be able to:</b></p>"
        f"<ul>{rows_html}</ul>"
        + (f"<p>{escape(banking)}</p>" if banking else "")
        + f"<p><b>Not included:</b> {escape(excluded)}.</p>"
        f"<p><b>Period:</b> {escape(words.PERIOD_ON_ACCEPT)}</p>"
        f"<p>{escape(invited)}</p>"
        + _button(link, "Review and respond")
        + f'<p style="font-size:12px;color:#6b7280">This link is valid until {_date(link_expires)}. '
        f"{escape(_footer_text())}</p>"
        f'<p style="font-size:12px;color:#6b7280">Reference {escape(reference)}</p>'
    )
    text = "\n".join([
        "Dear Sir / Madam,", "", lead,
        *(["", f'Message for the firm: "{message}"'] if message else []),
        "", "If you consent, the firm will be able to:", rows_text,
        *(["", banking] if banking else []),
        "", f"Not included: {excluded}.", f"Period: {words.PERIOD_ON_ACCEPT}", "", invited, "",
        f"Review and respond: {link}", f"(valid until {_date(link_expires)})", "", _footer_text(), "",
        f"Reference {reference}",
    ])
    return subject, html, text


def new_client_request(
    *, business_name: str, services: list[str], consented_by: str, reference: str, reminder: bool = False
) -> tuple[str, str, str]:
    """To the chosen practice's partners, once the owner has consented."""
    labels = ", ".join(words.SERVICE_LABELS[s] for s in words.ordered(services))
    subject = ("Reminder: " if reminder else "") + f"New client request on {_product()}: {business_name}"
    paragraphs = [
        f"{business_name} would like your firm to act as their advisor on {_product()} for: {labels}.",
        f"{consented_by}, an owner of the business, has already given consent. Access starts when a partner "
        "of your firm accepts, and the business appears in your client list.",
        f"Open Practice in {_product()} to accept or decline: {app_link('/practice')}",
        "The request lapses if it is not answered within 14 days.",
        f"Reference {reference}",
    ]
    html, text = _plain(paragraphs)
    return subject, html, text


def practice_invitation(
    *, invited_name: str, business_name: str, services: list[str], consented_by: str, link: str,
    link_expires: datetime, reference: str, reminder: bool = False,
) -> tuple[str, str, str]:
    """To a practice that is not on OptiERP, invited by a business it already serves."""
    labels = ", ".join(words.SERVICE_LABELS[s] for s in words.ordered(services))
    subject = ("Reminder: " if reminder else "") + f"{business_name} would like you as their advisor on {_product()}"
    paragraphs = [
        f"{business_name} has asked for {invited_name} to act as their advisor on {_product()}, the software they "
        f"use for their accounts and compliance, for: {labels}.",
        f"{consented_by}, an owner of the business, has already given consent. To accept, open the link below and "
        f"sign in, or create your practice's account (there is no charge for this step). You can also decline.",
        f"Accept or decline: {link}  (valid until {_date(link_expires)})",
        f"{_product()} is the software the business uses; it is not a party to your professional engagement and "
        "takes no fee or commission for it.",
        f"Reference {reference}",
    ]
    html, text = _plain(paragraphs)
    return subject, html, text


def appointment_declined(*, firm_name: str, business_name: str, reason: str | None,
                         reference: str) -> tuple[str, str, str]:
    """To the business: the practice said no."""
    subject = f"{firm_name} declined the request from {business_name}"
    paragraphs = [f"{firm_name} declined the request to act as an advisor to {business_name} on {_product()}."]
    if reason:
        paragraphs.append(f'Their reason: "{reason}"')
    paragraphs += ["No access was given. You can choose another practice under Advisors.", f"Reference {reference}"]
    html, text = _plain(paragraphs)
    return subject, html, text


def owner_refused(*, firm_name: str, business_name: str, owner: str, reason: str | None,
                  reference: str) -> tuple[str, str, str]:
    """To whoever in the business set the request up: an owner did not consent."""
    subject = f"Appointment of {firm_name} not approved"
    paragraphs = [f"{owner}, an owner of {business_name}, did not give consent for {firm_name} to access the "
                  "business's records, so the request was not sent to the firm."]
    if reason:
        paragraphs.append(f'Their reason: "{reason}"')
    paragraphs.append(f"Reference {reference}")
    html, text = _plain(paragraphs)
    return subject, html, text


def appointment_expired(*, firm_name: str, business_name: str, reference: str,
                        waiting_for: str) -> tuple[str, str, str]:
    subject = f"Request to appoint {firm_name} expired"
    paragraphs = [f"The request for {firm_name} to act as an advisor to {business_name} was not answered by "
                  f"{waiting_for} within 14 days, so it has expired. No access was given.",
                  "You can send a new request under Advisors.", f"Reference {reference}"]
    html, text = _plain(paragraphs)
    return subject, html, text


# --- Phase 3: changing a live engagement (plan §6.7) ------------------------------------


def _labels(services: list[str]) -> str:
    return ", ".join(words.SERVICE_LABELS[s] for s in words.ordered(services))


def access_changed(*, firm_name: str, client_name: str, services: list[str], include_banking: bool,
                   ends_on: date | None) -> tuple[str, str, str]:
    """To the practice: the business narrowed its access, or set an end date."""
    subject = f"{client_name} changed your access on {_product()}"
    paragraphs = [f"{client_name} has changed what {firm_name} can do in its records on {_product()}. "
                  "The change applies at once.",
                  f"Services now: {_labels(services)}."]
    if "books" in services:
        paragraphs.append(words.BANKING_INCLUDED if include_banking else words.BANKING_EXCLUDED)
    paragraphs.append(f"Access ends on {_day(ends_on)}." if ends_on else "Access continues until the business ends it.")
    html, text = _plain(paragraphs)
    return subject, html, text


def practice_resigned(*, firm_name: str, client_name: str, reason: str) -> tuple[str, str, str]:
    subject = f"{firm_name} has stopped acting as your advisor"
    paragraphs = [f"{firm_name} has resigned as an advisor to {client_name} on {_product()}. Their access to "
                  "your records has ended.", f'Their reason: "{reason}"',
                  "You can appoint another advisor under Advisors."]
    html, text = _plain(paragraphs)
    return subject, html, text


def access_period_ended(*, firm_name: str, client_name: str) -> tuple[str, str, str]:
    subject = f"Access ended: {firm_name} for {client_name}"
    paragraphs = [f"The access period {client_name} set for {firm_name} on {_product()} has ended, so the firm's "
                  "access has been removed.", "To give access again, appoint the practice again under Advisors."]
    html, text = _plain(paragraphs)
    return subject, html, text


def renewal_notice(*, firm_name: str, client_name: str, ends_on: date) -> tuple[str, str, str]:
    subject = f"{firm_name}'s access to {client_name} ends on {_day(ends_on)}"
    paragraphs = [f"The access you gave {firm_name} on {_product()} ends on {_day(ends_on)}, as you set it.",
                  "To keep it going, change or remove the end date under Advisors. To let it end, do nothing."]
    html, text = _plain(paragraphs)
    return subject, html, text


def new_firm_people(*, firm_name: str, client_name: str, people: list[str]) -> tuple[str, str, str]:
    """To the business: the practice gave more of its people access (plan D5)."""
    subject = f"{firm_name} added people to your records on {_product()}"
    paragraphs = [f"{firm_name} has given these people from the firm access to {client_name}'s records, with the "
                  f"access you approved: {', '.join(people)}.",
                  "You can see everyone with access, and end it, under Advisors."]
    html, text = _plain(paragraphs)
    return subject, html, text


def _day(at: date | None) -> str:
    return at.strftime("%d %B %Y").lstrip("0") if at else ""
