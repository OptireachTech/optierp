"""Business contacts: people who are not (yet) under a customer or supplier, and duplicate finding.

``contacts`` only exist beneath a party, so a lead or a new acquaintance has nowhere to live; this
is that place. The same phone / email matching serves the visiting-card review, which asks "is this
person already on file?" across both tables.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import String, cast, func, literal, null, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, NotFoundError, ValidationError
from app.core.permissions import has_permission
from app.core.security import CurrentUser
from app.models.buying import Supplier
from app.models.capture import BusinessContact
from app.models.selling import Contact, Customer
from app.schemas.capture import (
    BusinessContactCreate, BusinessContactResponse, BusinessContactUpdate, ContactListItem, DuplicateHint,
)
from app.services.audit import log_audit
from app.services.pagination import paginate

DOCTYPE = "Business Contact"


class DuplicateContactError(AppError):
    status_code = 409
    code = "ERR_DUPLICATE_CONTACT"

    def __init__(self, duplicates: list[DuplicateHint]) -> None:
        super().__init__("A contact with the same phone or email already exists.")
        self.duplicates = duplicates

    def envelope(self) -> dict[str, Any]:
        return {**super().envelope(), "duplicates": [d.model_dump(mode="json") for d in self.duplicates]}


def phone_key(value: str | None) -> str | None:
    """Digits only, last ten: '+91 98765-43210', '098765 43210' and '9876543210' are one number."""
    digits = re.sub(r"\D", "", value or "")
    return digits[-10:] if len(digits) >= 7 else None


def email_key(value: str | None) -> str | None:
    return (value or "").strip().lower() or None


def _sql_phone_key(column):
    return func.right(func.regexp_replace(column, r"\D", "", "g"), 10)


async def find_duplicates(
    db: AsyncSession, company_id: uuid.UUID, *, mobile: str | None = None, phone: str | None = None,
    email: str | None = None, exclude_business_id: uuid.UUID | None = None, include_party_contacts: bool = True,
) -> list[DuplicateHint]:
    """Contacts, on a party or not, sharing a phone number or email with these."""
    numbers = {k for k in (phone_key(mobile), phone_key(phone)) if k}
    mail = email_key(email)
    hints: list[DuplicateHint] = []
    if not numbers and not mail:
        return hints

    b = BusinessContact
    conds = []
    if numbers:
        conds += [b.mobile_key.in_(numbers), b.phone_key.in_(numbers)]
    if mail:
        conds.append(b.email_key == mail)
    stmt = select(b).where(b.company_id == company_id, or_(*conds)).limit(20)
    if exclude_business_id:
        stmt = stmt.where(b.id != exclude_business_id)
    for row in (await db.scalars(stmt)).all():
        hints.append(DuplicateHint(
            kind="business_contact", id=row.id, name=row.name,
            matched_on=_matched(row.mobile_key, row.phone_key, row.email_key, mobile, phone, mail),
            suggested_save_as="lead" if row.kind == "lead" else "business_contact",
        ))

    if include_party_contacts:
        c = Contact
        pconds = []
        if numbers:
            pconds += [_sql_phone_key(c.mobile_no).in_(numbers), _sql_phone_key(c.phone).in_(numbers)]
        if mail:
            pconds.append(func.lower(func.trim(c.email_id)) == mail)
        pstmt = (
            select(c, Customer.customer_name, Supplier.supplier_name)
            .outerjoin(Customer, Customer.id == c.customer_id)
            .outerjoin(Supplier, Supplier.id == c.supplier_id)
            .where(c.company_id == company_id, c.disabled.is_(False), or_(*pconds)).limit(20)
        )
        for row, cust_name, sup_name in (await db.execute(pstmt)).all():
            party_type = "customer" if row.customer_id else "supplier" if row.supplier_id else None
            hints.append(DuplicateHint(
                kind="contact", id=row.id, name=" ".join(p for p in (row.first_name, row.last_name) if p),
                matched_on=_matched(phone_key(row.mobile_no), phone_key(row.phone), email_key(row.email_id), mobile, phone, mail),
                party_id=row.customer_id or row.supplier_id, party_name=cust_name or sup_name, party_type=party_type,
                suggested_save_as=(f"{party_type}_contact" if party_type else None),  # type: ignore[arg-type]
            ))
    return [h for h in hints if h.matched_on]


def _matched(c_mobile: str | None, c_phone: str | None, c_email: str | None,
             mobile: str | None, phone: str | None, mail: str | None) -> list[str]:
    """Which of the card's own mobile / phone / email matches this stored contact."""
    stored = {k for k in (c_mobile, c_phone) if k}
    out = []
    if phone_key(mobile) and phone_key(mobile) in stored:
        out.append("mobile")
    if phone_key(phone) and phone_key(phone) in stored:
        out.append("phone")
    if mail and c_email == mail:
        out.append("email")
    return out


def _apply(row: BusinessContact, data: dict[str, Any]) -> None:
    for key, value in data.items():
        setattr(row, key, value)
    row.mobile_key, row.phone_key, row.email_key = phone_key(row.mobile), phone_key(row.phone), email_key(row.email)


async def create_business_contact(
    db: AsyncSession, payload: BusinessContactCreate, user: CurrentUser, *, source: str = "manual",
    capture_id: uuid.UUID | None = None, commit: bool = True,
) -> BusinessContact:
    assert user.company_id is not None
    if not payload.allow_duplicate:
        dups = await find_duplicates(db, user.company_id, mobile=payload.mobile, phone=payload.phone,
                                     email=payload.email, include_party_contacts=False)
        if dups:
            raise DuplicateContactError(dups)
    row = BusinessContact(company_id=user.company_id, owner=user.id, modified_by=user.id, source=source,
                          capture_id=capture_id, name="")
    _apply(row, payload.model_dump(exclude={"allow_duplicate"}))
    db.add(row)
    await db.flush()
    await log_audit(db, doctype=DOCTYPE, document_id=row.id, action="INSERT", user_id=user.id,
                    company_id=user.company_id, data_after={"kind": row.kind, "source": source})
    if commit:
        await db.commit()
    return row


async def get_business_contact(db: AsyncSession, contact_id: uuid.UUID, company_id: uuid.UUID) -> BusinessContact:
    row = await db.get(BusinessContact, contact_id)
    if row is None or row.company_id != company_id:
        raise NotFoundError("Contact not found")
    return row


async def update_business_contact(
    db: AsyncSession, contact_id: uuid.UUID, payload: BusinessContactUpdate, user: CurrentUser
) -> BusinessContact:
    assert user.company_id is not None
    row = await get_business_contact(db, contact_id, user.company_id)
    data = payload.model_dump(exclude_unset=True, exclude={"allow_duplicate"})
    if "name" in data and data["name"] is None:
        raise ValidationError("A contact needs a name", field="name")
    if "kind" in data and data["kind"] is None:
        data.pop("kind")
    changed_keys = {"mobile", "phone", "email"} & data.keys()
    if changed_keys and not payload.allow_duplicate:
        merged = {"mobile": row.mobile, "phone": row.phone, "email": row.email, **{k: data[k] for k in changed_keys}}
        dups = await find_duplicates(db, user.company_id, **merged, exclude_business_id=row.id,
                                     include_party_contacts=False)
        if dups:
            raise DuplicateContactError(dups)
    _apply(row, data)
    row.modified_by = user.id
    await log_audit(db, doctype=DOCTYPE, document_id=row.id, action="UPDATE", user_id=user.id,
                    company_id=user.company_id, data_after={"fields": sorted(data)})
    await db.commit()
    return row


async def delete_business_contact(db: AsyncSession, contact_id: uuid.UUID, user: CurrentUser) -> None:
    assert user.company_id is not None
    row = await get_business_contact(db, contact_id, user.company_id)
    await log_audit(db, doctype=DOCTYPE, document_id=row.id, action="DELETE", user_id=user.id,
                    company_id=user.company_id, data_before={"kind": row.kind})
    await db.delete(row)
    await db.commit()


async def list_business_contacts(
    db: AsyncSession, company_id: uuid.UUID, *, q: str | None = None, kind: str | None = None,
    page: int = 1, page_size: int = 50,
) -> tuple[list[BusinessContact], int]:
    b = BusinessContact
    stmt = select(b).where(b.company_id == company_id)
    if kind:
        stmt = stmt.where(b.kind == kind)
    if q and q.strip():
        digits = phone_key(q) if re.fullmatch(r"[\d\s+()\-]{7,}", q.strip()) else None
        cond = or_(b.name.ilike(f"%{q.strip()}%"), b.company_name.ilike(f"%{q.strip()}%"),
                   b.email.ilike(f"%{q.strip()}%"), b.mobile.ilike(f"%{q.strip()}%"), b.phone.ilike(f"%{q.strip()}%"))
        if digits:
            cond = or_(cond, b.mobile_key == digits, b.phone_key == digits)
        stmt = stmt.where(cond)
    return await paginate(db, stmt.order_by(b.name, b.creation.desc()), page, page_size)


async def list_all_contacts(
    db: AsyncSession, user: CurrentUser, *, q: str | None = None, kind: str | None = None,
    page: int = 1, page_size: int = 50,
) -> tuple[list[ContactListItem], int]:
    """The app's contacts list: business contacts, plus the people under customers and suppliers when
    the caller may read ``Contact``. One page across both, ordered by name."""
    assert user.company_id is not None
    company_id = user.company_id
    b = BusinessContact
    like = f"%{q.strip()}%" if q and q.strip() else None
    digits = phone_key(q) if q and re.fullmatch(r"[\d\s+()\-]{7,}", q.strip()) else None

    biz = select(
        b.id, literal("business").label("source"), b.kind.label("kind"), b.name.label("name"),
        b.designation.label("designation"), b.company_name.label("company_name"), b.mobile.label("mobile"),
        b.phone.label("phone"), b.email.label("email"), cast(null(), type_=b.id.type).label("party_id"),
    ).where(b.company_id == company_id)
    if kind:
        biz = biz.where(b.kind == kind)
    if like:
        cond = or_(b.name.ilike(like), b.company_name.ilike(like), b.email.ilike(like), b.mobile.ilike(like), b.phone.ilike(like))
        biz = biz.where(or_(cond, b.mobile_key == digits, b.phone_key == digits) if digits else cond)
    parts = [biz]

    if not kind and await has_permission(db, user, "Contact", "read"):
        c = Contact
        full = func.trim(func.concat(c.first_name, literal(" "), func.coalesce(c.last_name, "")))
        pc = select(
            c.id, case_source(c).label("source"), cast(null(), type_=String).label("kind"), full.label("name"),
            c.designation.label("designation"), func.coalesce(Customer.customer_name, Supplier.supplier_name).label("company_name"),
            c.mobile_no.label("mobile"), c.phone.label("phone"), c.email_id.label("email"),
            func.coalesce(c.customer_id, c.supplier_id).label("party_id"),
        ).outerjoin(Customer, Customer.id == c.customer_id).outerjoin(Supplier, Supplier.id == c.supplier_id
        ).where(c.company_id == company_id, c.disabled.is_(False))
        if like:
            cond = or_(full.ilike(like), c.email_id.ilike(like), c.mobile_no.ilike(like), c.phone.ilike(like),
                       Customer.customer_name.ilike(like), Supplier.supplier_name.ilike(like))
            pc = pc.where(or_(cond, _sql_phone_key(c.mobile_no) == digits, _sql_phone_key(c.phone) == digits) if digits else cond)
        parts.append(pc)

    union = union_all(*parts).subquery()
    stmt = select(union).order_by(func.lower(union.c.name), union.c.id)
    total = (await db.execute(select(func.count()).select_from(union))).scalar_one()
    page, page_size = max(page, 1), min(max(page_size, 1), 200)
    rows = (await db.execute(stmt.limit(page_size).offset((page - 1) * page_size))).mappings().all()
    return [ContactListItem(**dict(r)) for r in rows], total


def case_source(c):
    from sqlalchemy import case  # noqa: PLC0415

    return case((c.customer_id.is_not(None), literal("customer")), else_=literal("supplier"))


def to_response(row: BusinessContact) -> BusinessContactResponse:
    return BusinessContactResponse.model_validate(row)

