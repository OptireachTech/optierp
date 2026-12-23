"""One list of every serving director and where their DIR-3 KYC stands.

A practice that looks after forty companies has the same director on several boards. This
lists each person once, with the companies they sit on, and says what is recorded: the KYC
status, when it was last verified, and the date the calendar says it is due. It states no
due date of its own; the date comes from the DIR-3 KYC row each company's calendar already
holds, so it is whatever the reviewed rule says.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.secretarial import (
    SecretarialAppointment,
    SecretarialComplianceItem,
    SecretarialEntity,
    SecretarialPerson,
)
from app.services.secretarial.common import scope_entities

_OPEN = ("upcoming", "due", "in_progress", "overdue")


async def tracker(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    status: str | None = None,
    search: str | None = None,
) -> list[dict[str, Any]]:
    stmt = (
        select(SecretarialPerson, SecretarialEntity.entity_name, SecretarialEntity.id)
        .join(SecretarialAppointment, SecretarialAppointment.person_id == SecretarialPerson.id)
        .join(SecretarialEntity, SecretarialEntity.id == SecretarialAppointment.entity_id)
        .where(
            SecretarialPerson.company_id == company_id,
            SecretarialAppointment.ceased_on.is_(None),
            SecretarialAppointment.role_type.in_(("director", "designated_partner")),
        )
    )
    stmt = await scope_entities(db, stmt, SecretarialAppointment.entity_id, company_id)
    rows = (await db.execute(stmt)).all()

    people: dict[uuid.UUID, dict[str, Any]] = {}
    entity_ids: set[uuid.UUID] = set()
    for person, entity_name, entity_id in rows:
        entry = people.setdefault(
            person.id,
            {
                "person_id": person.id,
                "name": person.full_name,
                "din": person.din,
                "email": person.email,
                "kyc_status": person.kyc_status,
                "kyc_verified_on": person.kyc_verified_on,
                "companies": [],
                "next_due": None,
            },
        )
        entry["companies"].append(entity_name)
        entity_ids.add(entity_id)

    if entity_ids:
        due_rows = (
            await db.execute(
                select(
                    SecretarialComplianceItem.entity_id,
                    SecretarialComplianceItem.due_on,
                    SecretarialEntity.entity_name,
                )
                .join(SecretarialEntity, SecretarialEntity.id == SecretarialComplianceItem.entity_id)
                .where(
                    SecretarialComplianceItem.entity_id.in_(entity_ids),
                    SecretarialComplianceItem.rule_code.like("DIR-3-KYC%"),
                    SecretarialComplianceItem.status.in_(_OPEN),
                )
            )
        ).all()
        by_name: dict[str, date] = {}
        for _eid, due_on, name in due_rows:
            if name not in by_name or due_on < by_name[name]:
                by_name[name] = due_on
        for entry in people.values():
            dues = [by_name[c] for c in entry["companies"] if c in by_name]
            entry["next_due"] = min(dues) if dues else None

    today = date.today()
    out = []
    for entry in people.values():
        entry["companies"] = sorted(set(entry["companies"]))
        entry["days_since_verified"] = (
            (today - entry["kyc_verified_on"]).days if entry["kyc_verified_on"] else None
        )
        entry["overdue"] = bool(entry["next_due"] and entry["next_due"] < today and entry["kyc_status"] != "verified")
        out.append(entry)

    if status:
        out = [e for e in out if e["kyc_status"] == status]
    if search:
        needle = search.strip().lower()
        out = [
            e
            for e in out
            if needle in (e["name"] or "").lower()
            or needle in (e["din"] or "").lower()
            or needle in (e["email"] or "").lower()
            or any(needle in c.lower() for c in e["companies"])
        ]
    out.sort(key=lambda e: (e["kyc_status"] == "verified", e["next_due"] or date.max, e["name"]))
    return out
