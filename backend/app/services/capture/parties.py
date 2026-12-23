"""Finding the customer or supplier a capture belongs to."""

from __future__ import annotations

import re
import uuid
from difflib import SequenceMatcher
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.buying import Supplier
from app.models.selling import Customer
from app.schemas.capture import DuplicateHint

PartyType = Literal["customer", "supplier"]
FUZZY_MIN = 0.86
_LIMIT = 5000
_NOISE = re.compile(r"\b(pvt|private|ltd|limited|llp|inc|co|company|corp|the|and|&)\b")


def norm_name(value: str | None) -> str:
    text = re.sub(r"[^\w\s]+", " ", (value or "").casefold())
    return re.sub(r"\s+", " ", _NOISE.sub(" ", text)).strip()


def _model(party_type: PartyType):
    return (Customer, Customer.customer_name) if party_type == "customer" else (Supplier, Supplier.supplier_name)


async def candidates(
    db: AsyncSession, company_id: uuid.UUID, party_type: PartyType, *, name: str | None, gstin: str | None = None,
    limit: int = 5,
) -> list[DuplicateHint]:
    """Parties matching by GSTIN first (certain), then by name: exact, then similar."""
    model, name_col = _model(party_type)
    rows = (await db.execute(
        select(model.id, name_col, model.tax_id).where(model.company_id == company_id, model.disabled.is_(False))
        .order_by(name_col).limit(_LIMIT)
    )).all()
    g = (gstin or "").strip().upper()
    needle = norm_name(name)
    scored: list[tuple[float, DuplicateHint]] = []
    for pid, pname, tax_id in rows:
        score, on = 0.0, ""
        if g and (tax_id or "").strip().upper() == g:
            score, on = 3.0, "gstin"
        elif needle and norm_name(pname) == needle:
            score, on = 2.0, "company"
        elif needle:
            ratio = SequenceMatcher(None, needle, norm_name(pname)).ratio()
            if ratio >= FUZZY_MIN:
                score, on = ratio, "company"
        if score:
            scored.append((score, DuplicateHint(
                kind=party_type, id=pid, name=pname, matched_on=[on],  # type: ignore[list-item]
                party_id=pid, party_name=pname, party_type=party_type,
                suggested_save_as=f"{party_type}_contact",  # type: ignore[arg-type]
            )))
    scored.sort(key=lambda t: -t[0])
    return [h for _, h in scored[:limit]]


def is_certain(hints: list[DuplicateHint], *, by: str) -> bool:
    return len(hints) == 1 or (len(hints) > 1 and by in hints[0].matched_on and by not in hints[1].matched_on)
