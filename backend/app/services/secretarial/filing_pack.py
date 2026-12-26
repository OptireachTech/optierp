"""The filing pack — everything a person needs in front of them on the MCA portal.

The module cannot file (no public interface, and the filer's DSC is a personal device), so the
realistic help is to make the half hour at the portal mechanical: the data in the order the form
asks, what the form wants attached, and what is still missing. Nothing here is submitted anywhere.

A pack is built from the calendar row (or a filing) and the company's own records. It never invents
a value: a field the records do not hold comes back as ``None`` and is listed under ``missing`` so the
person knows what to find before they sit down at the portal.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.secretarial import (
    SecretarialAppointment,
    SecretarialComplianceItem,
    SecretarialEntity,
    SecretarialFiling,
    SecretarialPerson,
)
from app.services.secretarial import filings as filings_service
from app.services.secretarial.common import enforce_entity_access, get_entity

# What each form asks to be attached, as practised. A reviewer edits this table; it is deliberately
# data. Forms not listed get the generic list.
ATTACHMENTS: dict[str, list[str]] = {
    "DIR-12": [
        "Certified true copy of the board / shareholders' resolution appointing or removing the director",
        "Consent in Form DIR-2 (appointment) or the resignation letter (cessation)",
        "Declaration of non-disqualification in Form DIR-8 (appointment)",
        "Proof of address and identity of the director, where details changed",
    ],
    "INC-22": [
        "Certified true copy of the board resolution shifting the office",
        "Proof of the new address (utility bill not older than two months)",
        "Rent agreement / ownership deed with the owner's no-objection, as applicable",
    ],
    "MGT-14": [
        "Certified true copy of the resolution being filed",
        "Explanatory statement annexed to the notice, where one was required",
        "Copy of the notice of the meeting and the draft articles / altered memorandum, if altered",
    ],
    "AOC-4": [
        "Audited financial statements with the auditor's report and the Board's report",
        "XBRL instance document, where AOC-4 XBRL applies",
    ],
    "MGT-7": ["List of shareholders and debenture holders", "Particulars of directors and KMP", "Certificate of a practising CS, where the company's capital or turnover requires it"],
    "MGT-7A": ["List of shareholders", "Particulars of directors and KMP"],
    "ADT-1": ["Auditor's written consent and eligibility certificate (s.139(1))", "Certified true copy of the appointing resolution"],
    "PAS-3": ["List of allottees with the number of shares allotted", "Certified true copy of the resolution authorising the allotment", "Valuation report, where the issue is for consideration other than cash", "Copy of the offer letter / private placement offer"],
    "SH-7": ["Altered memorandum of association", "Certified true copy of the resolution altering capital", "Notice of the general meeting with the explanatory statement"],
    "CHG-1": ["Instrument creating the charge", "Certified true copy of the board resolution authorising the borrowing, where required"],
    "CHG-4": ["Letter of satisfaction from the charge holder", "Charge ID and the SRN of the original CHG-1"],
    "BEN-2": ["Copy of the BEN-1 declaration received", "Proof of the declarant's identity and holding"],
    "DIR-8": ["Signed declaration by each director that they are not disqualified under s.164", "DIN of each director"],
    "MBP-1": ["Signed notice of disclosure of interest from each director, in Form MBP-1"],
    "DPT-3": ["Particulars of deposits and exempted receipts of money", "Auditor's certificate on the return, where required"],
    "MSME-1": ["Details of outstanding payments to micro and small enterprises over 45 days"],
    "DIR-3 KYC": ["Director's PAN, address proof and personal mobile and e-mail (verified by OTP)"],
    "DIR-3 KYC Web": ["Director's personal mobile and e-mail (verified by OTP); DIN and PAN as already on record"],
}
_GENERIC_ATTACHMENTS = ["The resolution or order that authorises this filing", "Any supporting document the form's instruction kit lists"]

def _office_lines(office: dict[str, Any] | None) -> str | None:
    if not office:
        return None
    parts = [office.get(k) for k in ("line1", "line2", "city", "state", "pincode") if office.get(k)]
    return ", ".join(str(p) for p in parts) or None


async def _signatories(db: AsyncSession, entity_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(SecretarialAppointment, SecretarialPerson)
            .join(SecretarialPerson, SecretarialPerson.id == SecretarialAppointment.person_id)
            .where(
                SecretarialAppointment.entity_id == entity_id,
                SecretarialAppointment.ceased_on.is_(None),
            )
            .order_by(SecretarialAppointment.appointed_on)
        )
    ).all()
    return [
        {
            "name": person.full_name,
            "din": person.din,
            "pan": person.pan,
            "designation": appt.designation or appt.role_type.replace("_", " "),
            "appointed_on": appt.appointed_on,
            "email": person.email,
            "is_authorised_signatory": bool(getattr(appt, "is_authorised_signatory", False)),
        }
        for appt, person in rows
    ]


async def build_for_item(
    db: AsyncSession, item_id: uuid.UUID, company_id: uuid.UUID
) -> dict[str, Any]:
    item = await db.get(SecretarialComplianceItem, item_id)
    if item is None or item.company_id != company_id:
        raise NotFoundError("Compliance item not found")
    await enforce_entity_access(db, item.entity_id, company_id, "Compliance item")
    entity = await get_entity(db, item.entity_id, company_id)
    filing = await db.scalar(
        select(SecretarialFiling)
        .where(SecretarialFiling.compliance_item_id == item.id)
        .order_by(SecretarialFiling.creation.desc())
    )
    return await _assemble(db, entity, item=item, filing=filing)


async def build_for_filing(
    db: AsyncSession, filing_id: uuid.UUID, company_id: uuid.UUID
) -> dict[str, Any]:
    """The pack for a filing. A filing prepared from a capital event (PAS-3, SH-7, MGT-14 for a
    preferential issue) has no calendar row; its pack is built from the filing and the event."""
    filing = await db.get(SecretarialFiling, filing_id)
    if filing is None or filing.company_id != company_id:
        raise NotFoundError("Filing not found")
    await enforce_entity_access(db, filing.entity_id, company_id, "Filing")
    if filing.compliance_item_id is not None:
        return await build_for_item(db, filing.compliance_item_id, company_id)
    entity = await get_entity(db, filing.entity_id, company_id)
    return await _assemble(db, entity, item=None, filing=filing)


async def _assemble(
    db: AsyncSession,
    entity: SecretarialEntity,
    *,
    item: SecretarialComplianceItem | None,
    filing: SecretarialFiling | None,
) -> dict[str, Any]:
    assert item is not None or filing is not None
    if item is not None:
        form = item.form_code or (filing.form_code if filing else None) or item.rule_code.split(":")[0]
    else:
        form = filing.form_code
    company = {
        "name": entity.entity_name,
        "cin": entity.cin or entity.llpin,
        "pan": entity.pan,
        "email": entity.email,
        "registered_office": _office_lines(entity.registered_office),
        "financial_year_end": entity.fy_end_mmdd,
        "incorporated_on": entity.incorporated_on,
        "entity_class": entity.entity_class,
    }
    missing: list[str] = []
    for key, label in (("name", "Company name"), ("cin", "CIN"), ("email", "Registered e-mail address"), ("registered_office", "Registered office address")):
        if not company.get(key):
            missing.append(label)

    signatories = await _signatories(db, entity.id)
    if not signatories:
        missing.append("At least one director or authorised signatory on the register")
    elif not any(s["din"] for s in signatories if s["designation"].lower().startswith("director") or "director" in s["designation"].lower()):
        missing.append("DIN of the signing director")

    authority: dict[str, Any] | None = None
    gaps: list[str] = []
    if filing is not None:
        chain = await filings_service.evidence_chain(db, filing.id, entity.company_id)
        authority = {"resolution": chain["resolution"], "document": chain["document"]}
        gaps = chain["gaps"]
    else:
        gaps = ["No filing has been recorded yet, so no meeting, resolution or document is linked."]

    # The values the form asks for, section by section, with their source and a fee estimate
    # (form_data.py, and event_sheets.py for the event forms). None for a form with no sheet.
    from app.services.secretarial import form_data

    data_sheet = await form_data.build(db, entity, item, form, filing=filing)
    if data_sheet:
        missing += [m for m in data_sheet["missing"] if m not in missing]

    return {
        "form": form,
        "title": item.title if item is not None else f"{form}: prepared filing",
        "financial_year": item.fy if item is not None else filing.fy,
        "due_on": item.due_on if item is not None else filing.due_on,
        "status": item.status if item is not None else filing.status,
        "act_section": item.act_section if item is not None else None,
        "note": item.notes if item is not None else filing.notes,
        "company": company,
        # The order the portal asks: who is filing, what for, who signs, then the attachments.
        "signatories": signatories,
        "authority": authority,
        "attachments": ATTACHMENTS.get(form, _GENERIC_ATTACHMENTS),
        "evidence_gaps": gaps,
        "missing": missing,
        "ready": not missing,
        "after_filing": [
            "Record the SRN and filing date on this obligation (Filings → Record a filing).",
            "Attach the payment challan so the evidence chain is complete.",
        ],
        "reminder": _reminder(filing),
        "data_sheet": data_sheet,
    }


def _reminder(filing: SecretarialFiling | None) -> str:
    """Say plainly whether this form has been filed. The old fixed sentence ("Filed on the
    MCA portal with...") read as a statement that the form *had* been filed."""
    if filing is not None and filing.status in ("filed", "approved") and filing.srn:
        when = f" on {filing.filed_on.strftime('%d %b %Y')}" if filing.filed_on else ""
        return (
            f"Recorded as filed{when}, SRN {filing.srn}. The filing itself was made on the MCA "
            "portal; nothing here is submitted for you."
        )
    return (
        "Not filed yet. You file this form yourself on the MCA portal, with your own login and "
        "digital signature; nothing here is submitted for you."
    )
