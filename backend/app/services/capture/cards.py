"""Visiting cards: what the person chooses from, and saving the card where they chose.

Nothing is saved until ``save-contact``. Before that the card sits in the capture inbox with the
choices and duplicate hints below, so the person can pick a customer or supplier (existing or created
from the card), a lead, or a plain business contact, or add the details to a contact already on file.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.core.permissions import has_permission
from app.core.security import CurrentUser
from app.models.attachments import Attachment
from app.models.buying import Supplier
from app.models.capture import DocumentCapture
from app.models.selling import Contact, Customer
from app.schemas.capture import (
    BusinessContactCreate, CardReview, ContactSave, ContactSaveResult, DuplicateHint, SaveChoice, ValidationOut, CheckOut,
)
from app.services import business_contacts as bc
from app.services.accounts_common import get_customer, get_supplier
from app.services.audit import log_audit
from app.services.capture import parties

OPTIONS = [
    SaveChoice(save_as="customer_contact", label="Contact at a customer", needs_party="customer"),
    SaveChoice(save_as="supplier_contact", label="Contact at a supplier", needs_party="supplier"),
    SaveChoice(save_as="lead", label="Lead"),
    SaveChoice(save_as="business_contact", label="Business contact"),
]
# Fields a party contact (``contacts``) has no column for.
_PARTY_CONTACT_LACKS = ("website", "address")


def card_values(cap: DocumentCapture) -> dict[str, str | None]:
    fields = (cap.extracted or {}).get("fields") or {}
    return {n: ((fields.get(n) or {}).get("value") or None) for n in
            ("name", "designation", "company", "mobile", "phone", "email", "website", "address")}


async def review(db: AsyncSession, cap: DocumentCapture) -> CardReview:
    v = card_values(cap)
    dups = await bc.find_duplicates(db, cap.company_id, mobile=v["mobile"], phone=v["phone"], email=v["email"])
    candidates: list[DuplicateHint] = []
    if v["company"]:
        for ptype in ("customer", "supplier"):
            candidates += await parties.candidates(db, cap.company_id, ptype, name=v["company"], limit=3)  # type: ignore[arg-type]
    # A person already under a customer or supplier is the stronger signal than a lead on file.
    default = next((d.suggested_save_as for d in sorted(dups, key=lambda d: d.kind != "contact") if d.suggested_save_as), None)
    if default is None and candidates:
        default = candidates[0].suggested_save_as
    return CardReview(
        save_options=OPTIONS, default_save_as=default or "lead", duplicates=dups,
        party_candidates=candidates, create_party_name=v["company"],
    )


def validate(cap: DocumentCapture) -> ValidationOut:
    v = card_values(cap)
    checks = [CheckOut(key="name", status="pass" if v["name"] else "fail",
                       message="Name present." if v["name"] else "A card needs a name.", field="name")]
    if not (v["mobile"] or v["phone"] or v["email"]):
        checks.append(CheckOut(key="reachable", status="warn", message="No phone or email on this card.", field="mobile"))
    if v["email"] and ("@" not in v["email"] or "." not in v["email"].split("@")[-1]):
        checks.append(CheckOut(key="email_format", status="warn", message="That email address looks incomplete.", field="email"))
    for key in ("mobile", "phone"):
        if v[key] and not bc.phone_key(v[key]):
            checks.append(CheckOut(key=f"{key}_format", status="warn", message=f"The {key} number looks too short.", field=key))
    return ValidationOut(ok=not any(c.status == "fail" for c in checks), checks=checks, checked_at=datetime.now(timezone.utc))


def _split(name: str) -> tuple[str, str | None]:
    first, _, last = name.strip().rpartition(" ")
    return (first, last) if first else (last, None)


async def _need(db: AsyncSession, user: CurrentUser, doctype: str, action: str = "create") -> None:
    if not await has_permission(db, user, doctype, action):
        raise PermissionDeniedError(f"Insufficient permissions: requires '{action}' on {doctype}")


async def _party(db: AsyncSession, cap: DocumentCapture, body: ContactSave, user: CurrentUser, party_type: str) -> tuple[uuid.UUID, bool]:
    given = body.customer_id if party_type == "customer" else body.supplier_id
    if given:
        await (get_customer if party_type == "customer" else get_supplier)(db, given, cap.company_id)
        return given, False
    if not body.create_party:
        raise ValidationError(f"Choose a {party_type}, or ask to create one from the card.",
                              field=f"{party_type}_id", code="ERR_PARTY_REQUIRED")
    name = (body.party_name or card_values(cap)["company"] or "").strip()
    if not name:
        raise ValidationError("The card has no company name. Enter a name for the new party.", field="party_name")
    await _need(db, user, party_type.title())
    model, col = (Customer, Customer.customer_name) if party_type == "customer" else (Supplier, Supplier.supplier_name)
    if await db.scalar(select(model.id).where(model.company_id == cap.company_id, func.lower(col) == name.lower())):
        raise ValidationError(f"A {party_type} named '{name}' already exists. Pick it instead.", field="party_name",
                              code="ERR_PARTY_EXISTS")
    row = model(company_id=cap.company_id, owner=user.id, modified_by=user.id,
                **({"customer_name": name} if party_type == "customer" else {"supplier_name": name}))
    db.add(row)
    await db.flush()
    await log_audit(db, doctype=party_type.title(), document_id=row.id, action="INSERT", user_id=user.id,
                    company_id=cap.company_id, data_after={"source": "visiting card"})
    return row.id, True


def _fill_blanks(row: Any, updates: dict[str, str | None]) -> bool:
    """Set only attributes that are empty: adding to an existing contact never overwrites what is there."""
    changed = False
    for attr, value in updates.items():
        if value and not getattr(row, attr, None):
            setattr(row, attr, value)
            changed = True
    return changed


async def save_contact(db: AsyncSession, cap: DocumentCapture, body: ContactSave, user: CurrentUser) -> ContactSaveResult:
    from app.services.capture import service  # noqa: PLC0415

    assert user.company_id is not None
    if cap.kind != "card":
        raise ValidationError("Only a visiting card can be saved as a contact.", code="ERR_CAPTURE_KIND")
    if cap.status == "approved":
        raise ConflictError(f"Already saved as {cap.target_doctype}.", code="ERR_CAPTURE_APPROVED")
    service._require_editable(cap)  # noqa: SLF001
    v = card_values(cap)
    if not v["name"]:
        raise ValidationError("A card needs a name before it can be saved.", field="name")

    party_id: uuid.UUID | None = None
    party_created = updated = False
    not_saved: list[str] = []
    if body.save_as in ("customer_contact", "supplier_contact"):
        ptype = "customer" if body.save_as == "customer_contact" else "supplier"
        await _need(db, user, "Contact", "create" if not body.existing_contact_id else "write")
        party_id, party_created = await _party(db, cap, body, user, ptype)
        not_saved = [f for f in _PARTY_CONTACT_LACKS if v[f]]
        link = {f"{ptype}_id": party_id}
        if body.existing_contact_id:
            row = await db.get(Contact, body.existing_contact_id)
            if row is None or row.company_id != cap.company_id:
                raise NotFoundError("Contact not found")
            _fill_blanks(row, {"designation": v["designation"], "mobile_no": v["mobile"], "phone": v["phone"], "email_id": v["email"]})
            updated = True
            row.modified_by = user.id
        else:
            if not body.allow_duplicate:
                dups = await bc.find_duplicates(db, cap.company_id, mobile=v["mobile"], phone=v["phone"], email=v["email"])
                if dups:
                    await db.rollback()
                    raise bc.DuplicateContactError(dups)
            first, last = _split(v["name"])
            row = Contact(company_id=cap.company_id, owner=user.id, modified_by=user.id, first_name=first[:140],
                          last_name=(last or None), designation=v["designation"], mobile_no=v["mobile"],
                          phone=v["phone"], email_id=v["email"], **link)
            db.add(row)
        await db.flush()
        doctype = "Contact"
    else:
        await _need(db, user, bc.DOCTYPE, "write" if body.existing_contact_id else "create")
        if body.existing_contact_id:
            row = await bc.get_business_contact(db, body.existing_contact_id, cap.company_id)
            changed = _fill_blanks(row, {"designation": v["designation"], "company_name": v["company"], "mobile": v["mobile"],
                                         "phone": v["phone"], "email": v["email"], "website": v["website"], "address": v["address"]})
            row.mobile_key, row.phone_key, row.email_key = bc.phone_key(row.mobile), bc.phone_key(row.phone), bc.email_key(row.email)
            if body.save_as == "lead" and row.kind != "lead":
                row.kind, changed = "lead", True
            updated, row.modified_by = True, user.id
            await log_audit(db, doctype=bc.DOCTYPE, document_id=row.id, action="UPDATE", user_id=user.id,
                            company_id=cap.company_id, data_after={"from": "visiting card", "changed": changed})
        else:
            row = await bc.create_business_contact(
                db, BusinessContactCreate(
                    name=v["name"], kind="lead" if body.save_as == "lead" else "other", designation=v["designation"],
                    company_name=v["company"], mobile=v["mobile"], phone=v["phone"], email=v["email"], website=v["website"],
                    address=v["address"], allow_duplicate=body.allow_duplicate),
                user, source="card", capture_id=cap.id, commit=False)
        doctype = bc.DOCTYPE

    cap.status, cap.target_doctype, cap.target_id = "approved", doctype, row.id
    cap.party_id, cap.approved_at, cap.modified_by = party_id, datetime.now(timezone.utc), user.id
    if cap.attachment_id and (att := await db.get(Attachment, cap.attachment_id)) is not None:
        att.reference_doctype, att.reference_id = doctype, row.id  # the card image opens from the contact
    for extra_id in cap.extra_attachment_ids or []:
        if (extra_att := await db.get(Attachment, uuid.UUID(extra_id))) is not None:
            extra_att.reference_doctype, extra_att.reference_id = doctype, row.id
    await log_audit(db, doctype=service.DOCTYPE, document_id=cap.id, action="UPDATE", user_id=user.id, company_id=user.company_id,
                    data_after={"status": "approved", "saved_as": body.save_as, "target_id": str(row.id)})
    await db.commit()
    return ContactSaveResult(
        saved_as=body.save_as, contact_doctype=doctype, contact_id=row.id, party_id=party_id,  # type: ignore[arg-type]
        party_created=party_created, updated_existing=updated, not_saved=not_saved,
        capture=await service.to_response(db, cap),
    )
