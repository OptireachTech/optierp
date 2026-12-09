"""Practice clients: firm setup, adding a client, listing them.

POC (docs/CA_CS_CLIENT_ONBOARDING_PLAN.md §11). Adding a client creates, in one call, what
the firm needs to start work:

* **books company** (a new tenant) when any of books / GST / TDS / ITR is in scope — the
  ordinary ``company.create_company``, so the client gets the India chart of accounts, a
  cost centre and the current fiscal year, and the firm user becomes its System Manager;
* **managed secretarial entity** (in the firm's tenant) when secretarial is in scope —
  the ordinary ``secretarial.entity.create_entity``.

``create_company`` switches the session's tenant to the new company (so its seeded rows
pass RLS) and commits; the firm's context is restored straight after, before anything is
written to the firm's own tables.
"""

from __future__ import annotations

import re
import secrets
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import set_company_context
from app.core.exceptions import DuplicateError, NotFoundError, PermissionDeniedError, ValidationError
from app.core.security import CurrentUser
from app.models.core import Company, SystemSetting
from app.models.practice import PracticeClient
from app.schemas.core import CompanyCreate, SystemSettingUpsert
from app.schemas.practice import FirmProfile, FirmProfileIn, PracticeClientCreate, PracticeClientUpdate
from app.schemas.secretarial import EntityCreate, SettingsUpdate
from app.services import company as company_service
from app.services import module_flags as module_flags_service
from app.services import settings as settings_service
from app.services.audit import log_audit, serialize_document
from app.services.secretarial import entity as entity_service

FIRM_KEY = "practice_profile"
BOOKS_SERVICES = frozenset({"books", "gst", "tds", "itr"})
SECRETARIAL_CONSTITUTIONS = frozenset({"company", "llp"})


def _firm_id(user: CurrentUser) -> uuid.UUID:
    if user.company_id is None:
        raise ValidationError("Open your firm's company first")
    return user.company_id


# --- firm ------------------------------------------------------------------------


async def get_firm(db: AsyncSession, user: CurrentUser) -> FirmProfile:
    firm_id = _firm_id(user)
    row = await db.scalar(
        select(SystemSetting).where(SystemSetting.key == FIRM_KEY, SystemSetting.company_id == firm_id)
    )
    company = await db.get(Company, firm_id)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    return FirmProfile(
        firm_type=value.get("firm_type"),
        firm_name=value.get("firm_name") or (company.company_name if company else None),
        configured=bool(value.get("firm_type")),
    )


async def set_firm(db: AsyncSession, payload: FirmProfileIn, user: CurrentUser) -> FirmProfile:
    """Record the firm type; a CS (or combined) firm gets the secretarial module in
    practice mode, which is where its clients' statutory records live."""
    firm_id = _firm_id(user)
    company = await db.get(Company, firm_id)
    firm_name = payload.firm_name or (company.company_name if company else None)
    await settings_service.upsert_setting(
        db,
        SystemSettingUpsert(
            key=FIRM_KEY, company_id=firm_id, value={"firm_type": payload.firm_type, "firm_name": firm_name}
        ),
        user,
    )
    if payload.firm_type in ("cs", "both"):
        await _enable_secretarial_practice(db, firm_id, firm_name, user)
    return await get_firm(db, user)


async def _enable_secretarial_practice(
    db: AsyncSession, firm_id: uuid.UUID, firm_name: str | None, user: CurrentUser
) -> None:
    await module_flags_service.update_module_flags(db, firm_id, {"secretarial": True})
    await db.commit()
    settings = await entity_service.get_settings(db, firm_id)
    if settings.profile != "practice":
        await entity_service.update_settings(
            db, firm_id, SettingsUpdate(profile="practice", practice_name=firm_name), user
        )


# --- clients ---------------------------------------------------------------------


async def unique_abbr(db: AsyncSession, name: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", name.upper())
    stem = "".join(w[0] for w in words)[:4] or "CL"
    for _ in range(20):
        abbr = f"{stem}{secrets.token_hex(2).upper()}"[:10]
        if not await db.scalar(select(Company.id).where(Company.abbr == abbr)):
            return abbr
    raise ValidationError("Could not pick a unique company abbreviation; try a different name")


async def create_client(db: AsyncSession, payload: PracticeClientCreate, user: CurrentUser) -> PracticeClient:
    from app.services.practice import assignments  # noqa: PLC0415

    firm_id = _firm_id(user)
    if not await assignments.is_partner(db, user, firm_id):
        raise PermissionDeniedError("Only a partner can add clients")
    services = set(payload.services)

    if await db.scalar(
        select(PracticeClient.id).where(
            PracticeClient.company_id == firm_id, PracticeClient.client_name == payload.client_name
        )
    ):
        raise DuplicateError("You already have a client with this name", field="client_name")
    if "secretarial" in services and payload.constitution not in SECRETARIAL_CONSTITUTIONS:
        raise ValidationError(
            "Secretarial compliance applies to companies and LLPs only", field="services"
        )
    if "itr" in services and payload.constitution != "company":
        # Pilot decision D1: income tax is ITR-6 (companies) only for now.
        raise ValidationError(
            "Income tax in this version covers companies (ITR-6) only; ITR-3/ITR-5 come next",
            field="services",
        )

    books_company_id: uuid.UUID | None = None
    if services & BOOKS_SERVICES:
        books = await company_service.create_company(
            db,
            CompanyCreate(
                company_name=payload.client_name,
                abbr=await unique_abbr(db, payload.client_name),
                default_currency="INR",
                country_code="IN",
                tax_id=payload.gstin,
                pan=payload.pan,
            ),
            user,
        )
        books_company_id = books.id
        await set_company_context(db, firm_id)  # create_company left the session in the client's tenant

    entity_id: uuid.UUID | None = None
    if "secretarial" in services:
        firm = await get_firm(db, user)
        await _enable_secretarial_practice(db, firm_id, firm.firm_name, user)
        is_llp = payload.constitution == "llp"
        entity = await entity_service.create_entity(
            db,
            EntityCreate(
                entity_name=payload.client_name,
                kind="llp" if is_llp else "company",
                entity_class="llp" if is_llp else "private",
                cin=None if is_llp else payload.cin,
                llpin=payload.cin if is_llp else None,
                pan=payload.pan,
                gstin=payload.gstin,
            ),
            user,
        )
        entity_id = entity.id

    client = PracticeClient(
        company_id=firm_id,
        relationship="managed",
        client_name=payload.client_name,
        constitution=payload.constitution,
        pan=payload.pan,
        gstin=payload.gstin,
        cin=payload.cin,
        services=list(payload.services),
        books_company_id=books_company_id,
        secretarial_entity_id=entity_id,
        source_system=payload.source_system,
        cut_off_date=payload.cut_off_date,
        notes=payload.notes,
        owner=user.id,
        modified_by=user.id,
    )
    db.add(client)
    await db.flush()
    await log_audit(
        db,
        doctype="Practice Client",
        document_id=client.id,
        action="INSERT",
        user_id=user.id,
        company_id=firm_id,
        data_after=serialize_document(client),
    )
    await db.commit()
    await db.refresh(client)
    return client


async def get_client(db: AsyncSession, client_id: uuid.UUID, user: CurrentUser) -> PracticeClient:
    from app.services.practice import assignments  # noqa: PLC0415

    client = await db.get(PracticeClient, client_id)
    if client is None or client.company_id != _firm_id(user) or not await assignments.can_see(db, user, client):
        raise NotFoundError("Client not found")
    return client


async def list_clients(
    db: AsyncSession, user: CurrentUser, *, search: str | None = None, status: str | None = None
) -> list[PracticeClient]:
    """Partners and practice managers see every client; staff and articles see the clients
    assigned to them. Accepted connections appear here on their own
    (``connections.sync_connected``)."""
    from app.services.practice import assignments, connections  # noqa: PLC0415

    firm_id = _firm_id(user)
    await connections.sync_connected(db, firm_id, user)
    stmt = select(PracticeClient).where(PracticeClient.company_id == firm_id, PracticeClient.relationship != "self")
    if not await assignments.can_see_all(db, user, firm_id):
        stmt = stmt.where(PracticeClient.id.in_(await assignments.assigned_client_ids(db, firm_id, user.id)))
    if search:
        stmt = stmt.where(func.lower(PracticeClient.client_name).contains(search.lower()))
    if status:
        stmt = stmt.where(PracticeClient.status == status)
    return list((await db.scalars(stmt.order_by(PracticeClient.client_name))).all())


_IDENTITY_FIELDS = frozenset({"pan", "gstin", "cin", "constitution"})


async def update_client(
    db: AsyncSession, client_id: uuid.UUID, payload: PracticeClientUpdate, user: CurrentUser
) -> PracticeClient:
    """Change a client's details. Identity fields (PAN, GSTIN, CIN, constitution) are for a
    partner or a business's owner, and for a managed client or a business's own row they
    are copied onto the books company, which is what GST and income-tax returns read. A
    connected business's company record is its own: only the practice's row changes."""
    from app.core.permissions import has_permission  # noqa: PLC0415

    client = await get_client(db, client_id, user)
    changes = payload.model_dump(exclude_unset=True)
    if _IDENTITY_FIELDS & changes.keys() and not await has_permission(db, user, "Company", "write"):
        raise PermissionDeniedError("Only a partner or the owner can change PAN, GSTIN or CIN")
    before = serialize_document(client)
    for field, value in changes.items():
        setattr(client, field, value)
    client.modified_by = user.id
    if (
        client.relationship in ("managed", "self")
        and client.books_company_id is not None
        and {"pan", "gstin"} & changes.keys()
    ):
        company = await db.get(Company, client.books_company_id)  # companies carry no RLS
        if company is not None:
            if "gstin" in changes:
                company.tax_id = client.gstin
            if "pan" in changes:
                company.pan = client.pan
            company.modified_by = user.id
    await db.flush()
    await log_audit(
        db,
        doctype="Practice Client",
        document_id=client.id,
        action="UPDATE",
        user_id=user.id,
        company_id=client.company_id,
        data_before=before,
        data_after=serialize_document(client),
    )
    await db.commit()
    await db.refresh(client)
    return client


async def open_targets(db: AsyncSession, client: PracticeClient, user: CurrentUser) -> dict:
    """Where this client's records live, so "Open books" / "Open secretarial" can switch
    to the right tenant. A partner opening a managed client's books for the first time is
    given access there (``assignments.ensure_partner_books_access``)."""
    from app.models.secretarial import Engagement  # noqa: PLC0415
    from app.services.practice import assignments  # noqa: PLC0415

    await assignments.ensure_partner_books_access(db, client, user)
    if (client.relationship != "self" and not await assignments.is_partner(db, user, client.company_id)
            and client.id not in await assignments.assigned_client_ids(db, client.company_id, user.id)):
        # A practice manager sees every client but works on the ones they are on.
        raise ValidationError("Add yourself to this client's team to open its records")
    secretarial_company_id = None
    if client.secretarial_entity_id is not None:
        if client.relationship == "connected" and client.engagement_id is not None:
            engagement = await db.get(Engagement, client.engagement_id)
            secretarial_company_id = engagement.client_company_id if engagement else None
        else:
            secretarial_company_id = client.company_id
    return {
        "books_company_id": client.books_company_id,
        "secretarial_company_id": secretarial_company_id,
        "secretarial_entity_id": client.secretarial_entity_id,
        "relationship": client.relationship,
    }
