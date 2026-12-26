"""Handing an entity's records to the tenant that should own them.

Plan §2.2's promotion path, and §2.1's warning about why it needs one: *"re-homing an
entity later means rewriting ``company_id`` across ~46 tables"*. A CS practice
onboards a client who is not an OptiReach customer, so the firm's tenant owns the
entity and everything hanging off it. Later the client signs up, and their records
must move to *their* tenant: if they later change advisers, the records do not move
again.

An earlier version of this module was wrong in four ways, all found by running it
against a database with real row-level security (``tests/rls``), and each shapes what
follows:

1. **It could not work.** It ``UPDATE``d ``company_id`` from one tenant to another. The
   ordinary policy rejects the new row -- and, less obviously, PostgreSQL also checks
   the *new* row against the SELECT side of the policy whenever an UPDATE reads a
   column. Migration ``0115`` adds a narrow pair of policies that allow exactly one
   thing: moving rows *into* the tenant named by the transaction-local setting
   ``app.transfer_to``.
2. **It stranded data.** "Every table with ``company_id`` and ``entity_id``" missed the
   child tables that have no ``entity_id`` (agenda items, attendance, circulation
   recipients, consent responses...), which would have stayed behind in the firm's
   tenant while their parents moved. The set of tables is now the **FK closure** of the
   entity, discovered from the ORM (``closure_plan``).
3. **It orphaned persons.** A person is tenant-scoped (§2.4), so an appointment that
   moved to the client would still point at a director row left in the firm's tenant --
   invisible to the client. Persons are *copied* (reusing a match the client already
   holds), the moved rows re-pointed, and the firm's copy removed if nothing else in
   its tenant still uses it.
4. **It did not ask.** The firm could push an entity, and an active engagement for its
   own users, into any tenant whose id it knew. Now the firm makes an *offer* with a
   one-time code, and nothing moves until the receiving tenant accepts it -- the same
   handshake as engagement invitations, for the same reason: access, and now data,
   only ever changes hands through an act of the side that receives it.

**Why the closure is discovered, not listed.** The set grows with every phase, and a
stale list fails *silently*: the rows it forgot stay readable to the old owner. So
``closure_plan`` reads it off the ORM, ``_assert_no_stranded_references`` refuses a move
whose rows point at a tenant row that would be left behind, and a test compares the
plan against the tables migration ``0115`` granted the move policy to -- so adding a
table to the entity graph without deciding how it moves fails a test rather than a
production transfer.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from typing import Any

from sqlalchemy import Table, case, delete, insert, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import set_company_context
from app.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from app.core.security import CurrentUser
from app.models.base import Base
from app.models.core import Company
from app.models.secretarial import (
    Engagement,
    EntityTransferOffer,
    PracticeClientIndex,
    SecretarialEntity,
)
from app.services import storage as storage_service
from app.services.audit import log_audit, serialize_document
from app.services.pagination import paginate
from app.services.secretarial import approvals
from app.services.secretarial import engagement as engagement_service
from app.services.secretarial import invitations as code_service
from app.services.secretarial.common import get_entity

_DOCTYPE = "Secretarial Entity"
_OFFER_DOCTYPE = "Entity Transfer Offer"

DEFAULT_TTL_DAYS = 14

# Tables that reference an entity but must NOT be re-homed, with why. Each is a
# deliberate decision; naming them is what lets discovery treat everything else it
# finds as something to move rather than something to guess about.
_NEVER_MOVE: dict[str, str] = {
    "engagements": "bilateral — belongs to both parties, keyed on neither",
    "secretarial_practice_clients": "the firm's roster, not the client's records",
    "user_entity_access": "projection of a grant, rebuilt by the new engagement",
    "engagement_invitations": "a proposal owned by whoever made it",
    "entity_transfer_offers": "the offer that is being carried out",
    # The firm's own operational data. A task is the firm's workload about a client; an
    # approval is the firm's own maker-checker record. Neither is the client's statutory
    # record, and handing a client the firm's internal work queue would be a leak, not a
    # handover.
    "secretarial_tasks": "the firm's own work queue",
    "secretarial_approvals": "the firm's own maker–checker record",
    # Practice workspace (CA/CS onboarding POC): the firm's record *about* the client —
    # its onboarding checklist and tie-outs. After hand-over its entity link points at a
    # row the firm can no longer read, which is accurate: the firm no longer holds it.
    "practice_clients": "the firm's onboarding record about the client",
    # Client request lists (workbench plan 2.5): the firm's working papers, like its tasks. What
    # was accepted has already landed in the entity's records (its files and figures) and moves
    # with them.
    "secretarial_client_requests": "the firm's request lists to the client",
    # Secretarial audit (workbench plan 3.1): the auditor's working papers. The signed report is a
    # document of the entity and moves with it.
    "secretarial_audits": "the auditor's working papers",
    # Fees (workbench plan 3.3): what the firm charges the client, invoiced in the firm's own books.
    # Time entries hang off tasks, which already stay.
    "secretarial_fees": "the firm's charges to the client",
}

# Not walked as part of the graph, but handled explicitly below.
_HANDLED_SEPARATELY = ("secretarial_persons", "attachments")

# Columns not copied when a person is copied into another tenant.
_PERSON_SKIP = {"id", "company_id", "creation", "modified", "contact_id", "owner", "modified_by"}


@dataclass(frozen=True)
class Step:
    """One table in the entity's closure and how its rows are found."""

    table: Table
    kind: str  # "root" | "entity" | "child"
    # For a child: (fk column on this table, parent table name). A row belongs to the
    # entity if *any* of its parents does.
    via: tuple[tuple[str, str], ...] = ()
    person_cols: tuple[str, ...] = ()
    attachment_cols: tuple[str, ...] = ()


@lru_cache
def closure_plan() -> tuple[Step, ...]:
    """Every table whose rows belong to an entity.

    Discovered by walking foreign keys outward from ``secretarial_entities``. A table
    joins if it carries a tenant column and either points straight at the entity through
    ``entity_id`` or points at a table already in the set. Persons and attachments are
    tenant-scoped shared things and are handled separately; the firm's own operational
    tables are excluded by name, with a reason.

    Membership is settled *first* and each child's parents computed *afterwards*, against
    the final set. Doing both in one pass froze a table's parent list at the moment its
    first parent joined, so agenda items -- which hang off circulars *and* meetings -- were
    planned with only the circular link and never collected through their meeting. Found by
    the first integration test that counted them.
    """
    tables = Base.metadata.tables
    entities = tables["secretarial_entities"]
    persons = tables["secretarial_persons"]
    attachments = tables["attachments"]
    skip = set(_NEVER_MOVE) | set(_HANDLED_SEPARATELY) | {"secretarial_entities"}

    candidates = {
        name: t
        for name, t in tables.items()
        if t.schema is None and "company_id" in t.c and name not in skip
    }

    def points_at_entity(table: Table) -> bool:
        return "entity_id" in table.c and any(
            fk.column.table is entities for fk in table.c.entity_id.foreign_keys
        )

    kinds: dict[str, str] = {n: "entity" for n, t in candidates.items() if points_at_entity(t)}
    changed = True
    while changed:
        changed = False
        for name, table in candidates.items():
            if name in kinds:
                continue
            if any(
                fk.column.table is not entities and fk.column.table.name in kinds
                for fk in table.foreign_keys
            ):
                kinds[name] = "child"
                changed = True

    def cols_to(table: Table, target: Table) -> tuple[str, ...]:
        return tuple(
            sorted(fk.parent.name for fk in table.foreign_keys if fk.column.table is target)
        )

    def step(table: Table, kind: str) -> Step:
        via: tuple[tuple[str, str], ...] = ()
        if kind == "child":
            via = tuple(
                sorted(
                    (fk.parent.name, fk.column.table.name)
                    for fk in table.foreign_keys
                    if fk.column.table.name in kinds
                )
            )
        return Step(
            table=table,
            kind=kind,
            via=via,
            person_cols=cols_to(table, persons),
            attachment_cols=cols_to(table, attachments),
        )

    steps = [step(entities, "root")]
    for kind in ("entity", "child"):
        steps += [step(candidates[n], kind) for n in sorted(kinds) if kinds[n] == kind]
    return tuple(steps)


def closure_table_names() -> list[str]:
    """Every table a transfer touches, including attachments (moved explicitly)."""
    return sorted({s.table.name for s in closure_plan()} | {"attachments"})


@dataclass
class RehomeResult:
    moved: dict[str, int] = field(default_factory=dict)
    persons_copied: int = 0
    persons_reused: int = 0
    persons_removed: int = 0
    attachments: int = 0
    # Object-store keys to delete once the transaction has committed. Never before:
    # deleting first would lose the bytes if the commit then failed.
    stale_object_keys: list[str] = field(default_factory=list)


# asyncpg allows 32,767 bind parameters per statement; an ``IN (...)`` list spends one per
# element. Statutory records for one entity are nowhere near that today, but a transfer
# that fails at scale -- after a client has waited for it -- is the wrong way to find out.
_CHUNK = 5000


def _chunks(values: list[Any]) -> list[list[Any]]:
    return [values[i : i + _CHUNK] for i in range(0, len(values), _CHUNK)]


async def _ids_in(
    db: AsyncSession, table: Table, column: str, values: list[Any], company_id: uuid.UUID
) -> list[uuid.UUID]:
    found: list[uuid.UUID] = []
    for chunk in _chunks(values):
        rows = await db.execute(
            select(table.c.id).where(table.c[column].in_(chunk), table.c.company_id == company_id)
        )
        found.extend(rows.scalars().all())
    return found


async def _collect_ids(
    db: AsyncSession, entity_id: uuid.UUID, from_company_id: uuid.UUID
) -> dict[str, list[uuid.UUID]]:
    """The id of every row that moves, per table. Run under the SOURCE tenant.

    Rows anchored to the entity are read first; child rows are then found through *any*
    parent already collected, repeatedly, until a pass adds nothing. A fixpoint rather than
    one ordered pass because parents can be discovered late (agenda items via their
    circular before their meeting is known) and because the graph has cycles -- a circular
    is ratified in a meeting, whose agenda items point back at circulars.
    """
    moved: dict[str, list[uuid.UUID]] = {}
    for step in closure_plan():
        t = step.table
        if step.kind == "root":
            moved[t.name] = await _ids_in(db, t, "id", [entity_id], from_company_id)
        elif step.kind == "entity":
            moved[t.name] = await _ids_in(db, t, "entity_id", [entity_id], from_company_id)
        else:
            moved[t.name] = []

    grew = True
    while grew:
        grew = False
        for step in closure_plan():
            if step.kind != "child":
                continue
            have = set(moved[step.table.name])
            for column, parent in step.via:
                parent_ids = moved.get(parent) or []
                if not parent_ids:
                    continue
                for row_id in await _ids_in(db, step.table, column, parent_ids, from_company_id):
                    if row_id not in have:
                        have.add(row_id)
                        moved[step.table.name].append(row_id)
                        grew = True
    return moved


async def _referenced(
    db: AsyncSession, table: Table, column: str, ids: list[uuid.UUID]
) -> set[uuid.UUID]:
    found: set[uuid.UUID] = set()
    for chunk in _chunks(ids):
        rows = await db.execute(
            select(table.c[column])
            .where(table.c.id.in_(chunk), table.c[column].is_not(None))
            .distinct()
        )
        found.update(rows.scalars().all())
    return found


async def _assert_no_stranded_references(
    db: AsyncSession, moved: dict[str, list[uuid.UUID]], from_company_id: uuid.UUID
) -> None:
    """Refuse a move whose rows point at a tenant row that would be left behind.

    The safety net under the discovery: if a future table is linked to the entity by a
    path the walk does not follow, the move must fail loudly here, in a transaction that
    then rolls back, rather than succeed and leave the client with records whose
    references dangle. Persons and attachments are handled explicitly and system
    catalogue rows (no tenant) are shared, so neither counts.
    """
    included = {s.table.name for s in closure_plan()}
    for step in closure_plan():
        ids = moved.get(step.table.name) or []
        if not ids:
            continue
        for fk in step.table.foreign_keys:
            target = fk.column.table
            if (
                target.name in included
                or target.name in _HANDLED_SEPARATELY
                or "company_id" not in target.c
            ):
                continue
            referenced = await _referenced(db, step.table, fk.parent.name, ids)
            if not referenced:
                continue
            stranded = None
            for chunk in _chunks(list(referenced)):
                stranded = await db.scalar(
                    select(target.c.id)
                    .where(target.c.id.in_(chunk), target.c.company_id == from_company_id)
                    .limit(1)
                )
                if stranded is not None:
                    break
            if stranded is not None:
                raise ValidationError(
                    f"This entity cannot be handed over yet: {step.table.name}.{fk.parent.name} "
                    f"points at a record in {target.name} that would be left behind. "
                    "It has to be unlinked first."
                )


async def _registration_clash(
    db: AsyncSession, entity: SecretarialEntity, company_id: uuid.UUID
) -> str | None:
    """The name of an entity in ``company_id`` sharing this one's CIN/LLPIN, if any.

    One registration number is one entity per tenant, and a client who signs up usually
    already has their own entity made for them. Merging two records of the same company
    is a decision for a person, so a handover reports the clash rather than guessing.
    """
    conds = []
    if entity.cin:
        conds.append(SecretarialEntity.cin == entity.cin)
    if entity.llpin:
        conds.append(SecretarialEntity.llpin == entity.llpin)
    if not conds:
        return None
    await set_company_context(db, company_id)
    return await db.scalar(
        select(SecretarialEntity.entity_name)
        .where(SecretarialEntity.company_id == company_id, or_(*conds))
        .limit(1)
    )


async def _copy_persons(
    db: AsyncSession,
    person_ids: set[uuid.UUID],
    from_company_id: uuid.UUID,
    to_company_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    result: RehomeResult,
) -> dict[uuid.UUID, uuid.UUID]:
    """Give the receiving tenant its own copy of every person the moved rows use.

    Copied, not moved: the firm may keep acting for other clients the same director sits
    on, and one person is one record per tenant (§2.4). A match the client already holds
    -- by DIN, else by name and PAN, the two identities the schema treats as unique -- is
    reused rather than duplicated. Returns {old id: new id}.
    """
    if not person_ids:
        return {}
    persons = Base.metadata.tables["secretarial_persons"]

    await set_company_context(db, from_company_id)
    source = []
    for chunk in _chunks(list(person_ids)):
        source += (
            (
                await db.execute(
                    select(persons).where(
                        persons.c.id.in_(chunk), persons.c.company_id == from_company_id
                    )
                )
            )
            .mappings()
            .all()
        )

    await set_company_context(db, to_company_id)
    held = (
        await db.execute(
            select(persons.c.id, persons.c.din, persons.c.full_name, persons.c.pan).where(
                persons.c.company_id == to_company_id
            )
        )
    ).all()
    by_din = {din: pid for pid, din, _n, _p in held if din}
    by_identity = {(name, pan): pid for pid, _d, name, pan in held if pan}

    mapping: dict[uuid.UUID, uuid.UUID] = {}
    for row in source:
        existing = by_din.get(row["din"]) if row["din"] else None
        if existing is None and row["pan"]:
            existing = by_identity.get((row["full_name"], row["pan"]))
        if existing is not None:
            mapping[row["id"]] = existing
            result.persons_reused += 1
            continue
        new_id = uuid.uuid4()
        values = {k: v for k, v in row.items() if k not in _PERSON_SKIP}
        values.update(
            id=new_id, company_id=to_company_id, contact_id=None, owner=actor_id, modified_by=actor_id
        )
        await db.execute(insert(persons).values(**values))
        mapping[row["id"]] = new_id
        result.persons_copied += 1
        if row["din"]:
            by_din[row["din"]] = new_id
        if row["pan"]:
            by_identity[(row["full_name"], row["pan"])] = new_id
    return mapping


async def _person_still_referenced(db: AsyncSession, person_id: uuid.UUID) -> bool:
    persons = Base.metadata.tables["secretarial_persons"]
    for table in Base.metadata.tables.values():
        for fk in table.foreign_keys:
            if fk.column.table is persons and fk.column.name == "id":
                hit = await db.scalar(
                    select(text("1")).select_from(table).where(fk.parent == person_id).limit(1)
                )
                if hit:
                    return True
    return False


async def _move_attachments(
    db: AsyncSession,
    attachment_ids: set[uuid.UUID],
    from_company_id: uuid.UUID,
    to_company_id: uuid.UUID,
    result: RehomeResult,
    storage: Any,
) -> None:
    """Move attachment rows, and their bytes.

    Object keys embed the tenant id (``{company}/{id}/{file}``) as a deliberate isolation
    layer, since object storage has no RLS. So a row cannot simply change owner: its
    bytes are copied to the new tenant's prefix *before* the database update, the row is
    re-pointed at the copy, and the originals are deleted only after the transaction
    commits. A failure at any point leaves the old, working state intact and at worst an
    orphaned copy -- never a row pointing at bytes that are gone.
    """
    if not attachment_ids:
        return
    att = Base.metadata.tables["attachments"]
    rows = []
    for chunk in _chunks(list(attachment_ids)):
        rows += (
            (
                await db.execute(
                    select(att).where(att.c.id.in_(chunk), att.c.company_id == from_company_id)
                )
            )
            .mappings()
            .all()
        )
    for row in rows:
        values: dict[str, Any] = {"company_id": to_company_id}
        if row["storage_backend"] != "db" and row["storage_ref"]:
            new_key = storage.attachment_key(to_company_id, row["id"], row["file_name"])
            await storage.copy_object(row["storage_ref"], new_key)
            values["storage_ref"] = new_key
            result.stale_object_keys.append(row["storage_ref"])
        await db.execute(
            update(att).where(att.c.id == row["id"], att.c.company_id == from_company_id).values(**values)
        )
    result.attachments = len(rows)


async def rehome_entity(
    db: AsyncSession,
    *,
    entity_id: uuid.UUID,
    from_company_id: uuid.UUID,
    to_company_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    storage: Any = storage_service,
) -> RehomeResult:
    """Move one entity and everything hanging off it from one tenant to another.

    One transaction; the caller commits. A half-moved entity is worse than an unmoved
    one -- the client would hold some of their own records and the firm the rest, with
    nothing able to say which -- so any failure here must roll the whole thing back, and
    does: nothing in this function commits.

    The session is moved between the two tenants' contexts inside that one transaction:
    read the source's rows under the source, write the receiver's copies under the
    receiver, then move the rows under the source with ``app.transfer_to`` naming the
    destination -- the only thing the migration ``0115`` policies permit.
    """
    result = RehomeResult()

    await set_company_context(db, from_company_id)
    entity = (
        await db.execute(
            select(SecretarialEntity)
            .where(SecretarialEntity.id == entity_id, SecretarialEntity.company_id == from_company_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if entity is None:
        raise NotFoundError("Secretarial entity not found")

    clash = await _registration_clash(db, entity, to_company_id)
    if clash:
        raise ValidationError(
            f"This account already has an entity with the same registration number ({clash}). "
            "Two records of one company have to be merged by a person; remove or rename the "
            "existing one first."
        )

    await set_company_context(db, from_company_id)
    moved = await _collect_ids(db, entity_id, from_company_id)
    await _assert_no_stranded_references(db, moved, from_company_id)

    plan = closure_plan()
    person_ids: set[uuid.UUID] = set()
    attachment_ids: set[uuid.UUID] = set()
    for step in plan:
        ids = moved.get(step.table.name) or []
        for col in step.person_cols:
            person_ids |= await _referenced(db, step.table, col, ids)
        for col in step.attachment_cols:
            attachment_ids |= await _referenced(db, step.table, col, ids)
    att = Base.metadata.tables["attachments"]
    every_id = [i for ids in moved.values() for i in ids]
    attachment_ids |= set(await _ids_in(db, att, "reference_id", every_id, from_company_id))

    mapping = await _copy_persons(db, person_ids, from_company_id, to_company_id, actor_id, result)

    # --- the move, under the source tenant, with the destination named -----------------
    await set_company_context(db, from_company_id)
    await db.execute(
        text("SELECT set_config('app.transfer_to', :dest, true)"), {"dest": str(to_company_id)}
    )
    try:
        await _move_attachments(db, attachment_ids, from_company_id, to_company_id, result, storage)
        for step in plan:
            ids = moved.get(step.table.name) or []
            if not ids:
                continue
            t = step.table
            values: dict[str, Any] = {"company_id": to_company_id}
            for col in step.person_cols:
                if mapping:
                    values[col] = case(mapping, value=t.c[col], else_=t.c[col])
            affected = 0
            for chunk in _chunks(ids):
                res = await db.execute(
                    update(t).where(t.c.id.in_(chunk), t.c.company_id == from_company_id).values(**values)
                )
                affected += res.rowcount
            if affected != len(ids):
                # Fewer rows moved than were found: something changed underneath us, or a
                # policy silently filtered rows. Either way the transfer is not complete
                # and must not be committed as though it were.
                raise ValidationError(
                    f"Moving {t.name} affected {affected} of {len(ids)} rows; nothing was moved."
                )
            result.moved[t.name] = len(ids)
    except IntegrityError as exc:
        raise ValidationError(
            "A record here conflicts with one the receiving account already holds, so nothing "
            f"was moved. ({str(exc.orig).splitlines()[0][:160]})"
        ) from exc

    # Closed on success only. On failure the transaction is aborted and the setting dies
    # with it; running SQL here would raise "transaction is aborted" and mask the real error.
    await db.execute(text("SELECT set_config('app.transfer_to', '', true)"))

    # The firm keeps a director only while something in its own tenant still uses them;
    # holding a client's people after handing the client over would defeat the point.
    persons = Base.metadata.tables["secretarial_persons"]
    for old_id in mapping:
        if not await _person_still_referenced(db, old_id):
            await db.execute(
                delete(persons).where(persons.c.id == old_id, persons.c.company_id == from_company_id)
            )
            result.persons_removed += 1

    await db.flush()
    return result


# --- The offer ---------------------------------------------------------------------


async def offer_transfer(
    db: AsyncSession,
    user: CurrentUser,
    *,
    entity_id: uuid.UUID,
    keep_access: bool = True,
    financial_access: str = "none",
    grant_to_user_ids: list[uuid.UUID] | None = None,
    message: str | None = None,
    expires_in_days: int | None = None,
) -> tuple[EntityTransferOffer, str]:
    """The firm offers to hand an entity's records to whichever account accepts the code.

    Nothing moves here. The firm cannot name a destination and cannot push: the receiving
    account has to present the code, which is what stops one tenant dropping records --
    and an engagement for its own people -- into another that never asked for them.
    """
    assert user.company_id is not None
    entity = await get_entity(db, entity_id, user.company_id)

    if entity.linked_company_id is not None:
        raise ValidationError(
            "This entity is this account's own company and cannot be handed over. A handover "
            "is for a client whose records you hold on their behalf.",
            field="entity_id",
        )
    live = await db.scalar(
        select(Engagement.id).where(
            Engagement.entity_id == entity_id,
            Engagement.status.in_(("pending", "active", "suspended")),
        )
    )
    if live is not None:
        raise ValidationError(
            "End the existing engagement on this entity first — otherwise the new owner "
            "inherits a grant they never made."
        )
    open_offer = await db.scalar(
        select(EntityTransferOffer.id).where(
            EntityTransferOffer.entity_id == entity_id, EntityTransferOffer.status == "pending"
        )
    )
    if open_offer is not None:
        raise ValidationError(
            "There is already an open handover offer for this entity. Withdraw it to issue a new one."
        )
    if financial_access == "ledger_write":
        raise ValidationError(
            "A handover cannot leave write access to the client's books behind.",
            field="financial_access",
        )

    granted = [user.id]
    if grant_to_user_ids:
        granted = await engagement_service._firm_user_ids(  # noqa: SLF001
            db, user.company_id, grant_to_user_ids
        )

    # The one action in the module with no undo, so the one most worth a second
    # signature -- gated when it is *offered*, because that is the firm's decision;
    # accepting is the client's.
    await approvals.guard(
        db,
        action="entity.transfer_ownership",
        doctype=_DOCTYPE,
        document_id=approvals.target_for(
            entity_id,
            keep_access=keep_access,
            financial_access=financial_access,
            granted=sorted(str(u) for u in granted),
        ),
        entity_id=entity_id,
        user=user,
        summary=f"Offer to hand {entity.entity_name} to its own account",
    )

    firm = await db.get(Company, user.company_id)
    raw, hashed = code_service.generate_code()
    offer = EntityTransferOffer(
        from_company_id=user.company_id,
        from_name=firm.company_name if firm else None,
        entity_id=entity_id,
        entity_name=entity.entity_name,
        keep_access=keep_access,
        financial_access=financial_access,
        grant_to_user_ids=[str(u) for u in granted],
        code_hash=hashed,
        expires_at=datetime.now(UTC) + timedelta(days=expires_in_days or DEFAULT_TTL_DAYS),
        status="pending",
        message=message,
        owner=user.id,
        modified_by=user.id,
    )
    db.add(offer)
    await db.flush()
    await log_audit(
        db,
        doctype=_OFFER_DOCTYPE,
        document_id=offer.id,
        action="INSERT",
        user_id=user.id,
        company_id=user.company_id,
        data_after=serialize_document(offer),
    )
    await db.commit()
    return offer, raw


async def resolve_offer(db: AsyncSession, code: str, *, lock: bool = False) -> EntityTransferOffer:
    """A live offer by its code. Runs before any tenant context is set, and every failure
    reads the same so a guesser learns nothing about why.

    ``lock`` takes the row for update: two people submitting one code at once must not
    both win, and the loser has to see the winner's committed status, not the pending
    row it read a moment earlier.
    """
    if not code or len(code) > 64:
        raise NotFoundError("That handover code is not valid.")
    stmt = select(EntityTransferOffer).where(
        EntityTransferOffer.code_hash == code_service.hash_code(code)
    )
    if lock:
        stmt = stmt.with_for_update()
    offer = await db.scalar(stmt)
    if offer is None or offer.status != "pending" or offer.expires_at <= datetime.now(UTC):
        raise NotFoundError("That handover code is not valid.")
    return offer


# What a preview counts, in the words the receiving account will read.
_PREVIEW_LABELS = {
    "secretarial_appointments": "officers",
    "secretarial_meetings": "meetings",
    "secretarial_documents": "documents",
    "secretarial_filings": "filings",
    "secretarial_compliance_items": "obligations",
    "secretarial_share_certificates": "share certificates",
    "secretarial_ctcs": "certified copies",
    "secretarial_circulars": "circular resolutions",
}


async def preview_offer(
    db: AsyncSession, code: str, user: CurrentUser
) -> tuple[EntityTransferOffer, dict[str, int], str | None]:
    """What accepting would bring in, before anything is committed to.

    Returns (offer, counts of the main record types, a warning if accepting would clash
    with something this account already holds). Read-only: the session is pointed at the
    source tenant for counting and never written to.
    """
    assert user.company_id is not None
    offer = await resolve_offer(db, code)
    if offer.from_company_id == user.company_id:
        raise ValidationError("This is your own offer; it has to be accepted from the other account.")

    await set_company_context(db, offer.from_company_id)
    moved = await _collect_ids(db, offer.entity_id, offer.from_company_id)
    counts = {label: len(moved.get(table) or []) for table, label in _PREVIEW_LABELS.items()}

    entity = await db.get(SecretarialEntity, offer.entity_id)
    warning = None
    if entity is not None:
        clash = await _registration_clash(db, entity, user.company_id)
        if clash:
            warning = (
                f"Your account already has an entity with this registration number ({clash}). "
                "It has to be removed or renamed before these records can be accepted."
            )
    return offer, counts, warning


async def accept_offer(
    db: AsyncSession, code: str, user: CurrentUser, *, storage: Any = storage_service
) -> tuple[EntityTransferOffer, RehomeResult, Engagement | None]:
    """The receiving account accepts: the records move, in one transaction.

    ``db`` must be an isolated session (``get_isolated_db``); see that function for why a
    plain ``get_db`` would silently be scoped to the caller's tenant.
    """
    assert user.company_id is not None
    offer = await resolve_offer(db, code, lock=True)
    to_company_id = user.company_id
    from_company_id = offer.from_company_id
    if from_company_id == to_company_id:
        raise ValidationError("You cannot accept your own offer; it has to come from the other account.")

    # Claim it first, while unscoped -- the same ordering engagement redemption needs, and
    # for the same reason: once the session is scoped to a tenant it can see the offer only
    # through that tenant's side of the policy.
    offer.status = "accepted"
    offer.accepted_at = datetime.now(UTC)
    offer.accepted_by_company_id = to_company_id
    offer.accepted_by = user.id
    offer.modified_by = user.id
    await db.flush()

    result = await rehome_entity(
        db,
        entity_id=offer.entity_id,
        from_company_id=from_company_id,
        to_company_id=to_company_id,
        actor_id=user.id,
        storage=storage,
    )

    # --- the grant the firm keeps, written as the receiving tenant ----------------------
    await set_company_context(db, to_company_id)
    entity = await db.get(SecretarialEntity, offer.entity_id)
    if entity is not None:
        # The Core UPDATEs above bypassed the identity map, so the loaded row still says
        # it belongs to the firm.
        await db.refresh(entity)
    destination = await db.get(Company, to_company_id)
    engagement: Engagement | None = None
    if offer.keep_access:
        granted = [uuid.UUID(u) for u in (offer.grant_to_user_ids or [])]
        firm = await db.get(Company, from_company_id)
        engagement = Engagement(
            client_company_id=to_company_id,
            firm_company_id=from_company_id,
            entity_id=offer.entity_id,
            entity_name=entity.entity_name if entity else offer.entity_name,
            entity_kind=entity.kind if entity else None,
            entity_registration_no=entity.registration_no if entity else None,
            client_name=destination.company_name if destination else None,
            firm_name=firm.company_name if firm else offer.from_name,
            scope="secretarial",
            secretarial_access="write",
            financial_access=offer.financial_access,
            include_banking=False,
            granted_user_ids=[str(u) for u in granted],
            initiated_by="firm",
            status="active",
            accepted_at=datetime.now(UTC),
            owner=user.id,
            modified_by=user.id,
        )
        db.add(engagement)
        await db.flush()
        engagement.projected_roles = await engagement_service.project_for_transfer(db, engagement)
        await db.flush()
        await log_audit(
            db,
            doctype="Engagement",
            document_id=engagement.id,
            action="SUBMIT",
            user_id=user.id,
            company_id=to_company_id,
            data_after=serialize_document(engagement),
        )
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=offer.entity_id,
        action="UPDATE",
        user_id=user.id,
        company_id=to_company_id,
        data_after={
            "received_from": offer.from_name,
            "rows_moved": result.moved,
            "persons_copied": result.persons_copied,
            "persons_reused": result.persons_reused,
            "attachments": result.attachments,
        },
    )

    # --- the firm's side: its audit trail, and its roster row --------------------------
    await set_company_context(db, from_company_id)
    await log_audit(
        db,
        doctype=_DOCTYPE,
        document_id=offer.entity_id,
        action="UPDATE",
        user_id=user.id,
        company_id=from_company_id,
        data_after={
            "handed_over_to": str(to_company_id),
            "accepted_by_user": str(user.id),
            "rows_moved": result.moved,
        },
    )
    roster = await db.scalar(
        select(PracticeClientIndex).where(
            PracticeClientIndex.company_id == from_company_id,
            PracticeClientIndex.entity_id == offer.entity_id,
        )
    )
    if roster is not None:
        roster.owner_company_id = to_company_id
        if engagement is not None:
            roster.relationship_type = "delegated"
            roster.engagement_id = engagement.id
        else:
            roster.onboarding_state = "exited"
            roster.active_to = roster.active_to or date.today()
            roster.billable = False
    offer.result = {
        "rows_moved": result.moved,
        "persons_copied": result.persons_copied,
        "persons_reused": result.persons_reused,
        "persons_removed": result.persons_removed,
        "attachments": result.attachments,
    }
    await db.commit()

    # Only now, with the transaction durable, are the old objects safe to delete. A
    # failure here leaves harmless orphans, never a row pointing at missing bytes.
    for key in result.stale_object_keys:
        try:
            await storage.delete_object(key)
        except Exception:  # noqa: BLE001, S110 — best effort; the move has already succeeded
            pass
    return offer, result, engagement


async def withdraw_offer(
    db: AsyncSession, offer_id: uuid.UUID, user: CurrentUser
) -> EntityTransferOffer:
    assert user.company_id is not None
    offer = await db.get(EntityTransferOffer, offer_id)
    if offer is None:
        raise NotFoundError("Offer not found")
    if offer.from_company_id != user.company_id:
        raise PermissionDeniedError("Only the account that made this offer can withdraw it")
    if offer.status != "pending":
        raise ValidationError(f"This offer is already {offer.status}")
    offer.status = "withdrawn"
    offer.modified_by = user.id
    await db.flush()
    await log_audit(
        db,
        doctype=_OFFER_DOCTYPE,
        document_id=offer.id,
        action="CANCEL",
        user_id=user.id,
        company_id=user.company_id,
        data_after=serialize_document(offer),
    )
    await db.commit()
    return offer


async def list_offers(
    db: AsyncSession, company_id: uuid.UUID, *, page: int = 1, page_size: int = 50
) -> tuple[list[EntityTransferOffer], int]:
    stmt = select(EntityTransferOffer).where(
        or_(
            EntityTransferOffer.from_company_id == company_id,
            EntityTransferOffer.accepted_by_company_id == company_id,
        )
    )
    return await paginate(db, stmt.order_by(EntityTransferOffer.creation.desc()), page, page_size)
