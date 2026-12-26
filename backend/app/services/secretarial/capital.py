"""Share transfers, certificates and capital events — Phase 5.

The rule this whole file is arranged around: **there is one cap table, and it is the
accounts one.** ``app/services/share_transfer.py`` already derives every holder's balance
from an append-only ledger. Nothing here keeps a second copy of who owns what. What it
keeps is the legal overlay — the SH-4 instrument, the board approval behind it, the
distinctive numbers, and the certificate that gets cancelled and reissued when shares move.

Three things are done in one transaction when a transfer is posted, because doing any one
of them without the others leaves the register lying:

1. the accounts-side movement is created and submitted (skipped for a managed client,
   which has no books here),
2. the transferor's certificate is cancelled,
3. the transferee's certificate is issued over the transferred distinctive range.

A revert undoes exactly those three and records why. It does not delete anything: the
instrument, both certificates and the reversal all stay readable, because "this transfer
was reversed on 12 June because the consideration never cleared" is the answer an
inspection wants, and a deleted row cannot give it.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.security import CurrentUser
from app.models.accounts import ShareTransfer
from app.models.secretarial import (
    SecretarialAgendaItem,
    SecretarialCapitalEvent,
    SecretarialCircular,
    SecretarialComplianceItem,
    SecretarialDistinctiveSequence,
    SecretarialEntity,
    SecretarialFiling,
    SecretarialMeeting,
    SecretarialMember,
    SecretarialShareCertificate,
    SecretarialShareTransferDetail,
)
from app.services.audit import log_audit
from app.services.pagination import paginate
from app.services.secretarial import approvals
from app.services.secretarial.common import (
    current_fy,
    enforce_entity_access,
    get_entity,
    india_time,
    scope_entities,
)

TRANSFER_DOCTYPE = "Secretarial Share Transfer"
CERTIFICATE_DOCTYPE = "Secretarial Share Certificate"
EVENT_DOCTYPE = "Secretarial Capital Event"

# Which transitions the state machine permits. Everything else is a 422 that names both
# states, so the message is useful rather than "invalid transition".
_TRANSFER_NEXT: dict[str, tuple[str, ...]] = {
    "draft": ("board_approved",),
    "board_approved": ("issued_posted", "draft"),
    "issued_posted": ("reverted",),
    "reverted": (),
}

_EVENT_NEXT: dict[str, tuple[str, ...]] = {
    "draft": ("approved", "cancelled"),
    "approved": ("allotted", "cancelled"),
    "allotted": (),
    "cancelled": (),
}


# --- Distinctive numbers ----------------------------------------------------------


async def allocate_distinctive_range(
    db: AsyncSession,
    *,
    company_id: uuid.UUID,
    entity_id: uuid.UUID,
    share_class: str,
    count: int,
) -> tuple[int, int]:
    """Take the next ``count`` distinctive numbers. Gap-free, serialised.

    ``SELECT … FOR UPDATE`` on the counter row inside the caller's transaction — the same
    mechanism as the minutes book, for the same reason. Two allotments reading the same
    maximum would issue overlapping ranges, and overlapping distinctive numbers mean two
    certificates claim the same shares. The exclusion constraint in `0100` would catch
    it, but catching it as a 500 in front of whoever pressed the button is not the plan.
    """
    if count < 1:
        raise ValidationError("A certificate has to cover at least one share")

    row = (
        await db.execute(
            select(SecretarialDistinctiveSequence)
            .where(
                SecretarialDistinctiveSequence.entity_id == entity_id,
                SecretarialDistinctiveSequence.share_class == share_class,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()

    if row is None:
        row = SecretarialDistinctiveSequence(
            company_id=company_id, entity_id=entity_id, share_class=share_class, next_number=1
        )
        db.add(row)
        await db.flush()

    start = row.next_number
    end = start + count - 1
    row.next_number = end + 1
    await db.flush()
    return start, end


async def peek_distinctive(
    db: AsyncSession, *, entity_id: uuid.UUID, share_class: str
) -> int:
    """The next unallocated number, for display. Consumes nothing."""
    row = await db.scalar(
        select(SecretarialDistinctiveSequence.next_number).where(
            SecretarialDistinctiveSequence.entity_id == entity_id,
            SecretarialDistinctiveSequence.share_class == share_class,
        )
    )
    return int(row) if row else 1


async def _reserve_up_to(
    db: AsyncSession, *, company_id: uuid.UUID, entity_id: uuid.UUID, share_class: str, upto: int
) -> None:
    """Push the counter past ``upto`` after an out-of-band range was recorded.

    Only the seeder and a data import take this path: they place certificates at known
    historical ranges, and the counter has to end up ahead of them or the next allotment
    collides.
    """
    row = (
        await db.execute(
            select(SecretarialDistinctiveSequence)
            .where(
                SecretarialDistinctiveSequence.entity_id == entity_id,
                SecretarialDistinctiveSequence.share_class == share_class,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        row = SecretarialDistinctiveSequence(
            company_id=company_id, entity_id=entity_id, share_class=share_class, next_number=upto + 1
        )
        db.add(row)
    elif row.next_number <= upto:
        row.next_number = upto + 1
    await db.flush()


# --- Certificates -----------------------------------------------------------------


async def get_certificate(
    db: AsyncSession, certificate_id: uuid.UUID, company_id: uuid.UUID
) -> SecretarialShareCertificate:
    row = await db.get(SecretarialShareCertificate, certificate_id)
    if row is None or row.company_id != company_id:
        raise NotFoundError("Share certificate not found")
    await enforce_entity_access(db, row.entity_id, company_id, "Share certificate")
    return row


async def _next_certificate_no(db: AsyncSession, entity_id: uuid.UUID) -> int:
    # Serialised on the parent entity, exactly as CTC issuance is: `unique(entity_id,
    # certificate_no)` would otherwise turn a race into an IntegrityError on screen.
    await db.execute(
        select(SecretarialEntity.id).where(SecretarialEntity.id == entity_id).with_for_update()
    )
    current = (
        await db.execute(
            select(func.coalesce(func.max(SecretarialShareCertificate.certificate_no), 0)).where(
                SecretarialShareCertificate.entity_id == entity_id
            )
        )
    ).scalar_one()
    return int(current) + 1


async def issue_certificate(
    db: AsyncSession,
    user: CurrentUser,
    *,
    entity_id: uuid.UUID,
    no_of_shares: Decimal,
    share_class: str = "Equity",
    member_id: uuid.UUID | None = None,
    holder_name: str | None = None,
    folio_no: str | None = None,
    face_value: Decimal | None = None,
    amount_paid_up: Decimal | None = None,
    issue_type: str = "original",
    issued_on: date | None = None,
    deferred: bool = False,
    capital_event_id: uuid.UUID | None = None,
    supersedes_id: uuid.UUID | None = None,
    distinctive: tuple[int, int] | None = None,
    notes: str | None = None,
) -> SecretarialShareCertificate:
    """Issue one certificate, allocating its distinctive range unless one is given.

    ``distinctive`` is passed only when the range already belongs to these shares — a
    transfer or a replacement carries the original numbers forward, because the range
    identifies the shares themselves and not the piece of paper.
    """
    assert user.company_id is not None
    await get_entity(db, entity_id, user.company_id)

    member = None
    if member_id:
        member = await db.get(SecretarialMember, member_id)
        if member is None or member.entity_id != entity_id:
            raise NotFoundError("Member not found on this entity")
        holder_name = holder_name or member.member_name
        folio_no = folio_no or member.folio_no

    if not holder_name:
        raise ValidationError("A certificate needs a holder", field="holder_name")

    shares = int(Decimal(no_of_shares))
    if Decimal(shares) != Decimal(no_of_shares):
        raise ValidationError("Distinctive numbers only exist for whole shares", field="no_of_shares")

    if distinctive is None:
        distinctive = await allocate_distinctive_range(
            db,
            company_id=user.company_id,
            entity_id=entity_id,
            share_class=share_class,
            count=shares,
        )
    else:
        span = distinctive[1] - distinctive[0] + 1
        if span != shares:
            raise ValidationError(
                f"Distinctive range {distinctive[0]}–{distinctive[1]} covers {span} shares, "
                f"but the certificate is for {shares}"
            )
        await _reserve_up_to(
            db,
            company_id=user.company_id,
            entity_id=entity_id,
            share_class=share_class,
            upto=distinctive[1],
        )

    certificate = SecretarialShareCertificate(
        company_id=user.company_id,
        entity_id=entity_id,
        certificate_no=await _next_certificate_no(db, entity_id),
        member_id=member_id,
        holder_name=holder_name,
        folio_no=folio_no,
        share_class=share_class,
        no_of_shares=Decimal(shares),
        face_value=face_value if face_value is not None else (member.nominal_value if member else None),
        amount_paid_up=amount_paid_up,
        distinctive_from=distinctive[0],
        distinctive_to=distinctive[1],
        issue_type=issue_type,
        issued_on=issued_on or (None if deferred else date.today()),
        deferred=deferred,
        status="issued",
        supersedes_id=supersedes_id,
        capital_event_id=capital_event_id,
        notes=notes,
        owner=user.id,
        modified_by=user.id,
    )
    db.add(certificate)
    await db.flush()

    await log_audit(
        db,
        doctype=CERTIFICATE_DOCTYPE,
        document_id=certificate.id,
        action="issue",
        user_id=user.id,
        company_id=user.company_id,
        data_after={
            "certificate_no": certificate.certificate_no,
            "holder": holder_name,
            "shares": str(certificate.no_of_shares),
            "distinctive": f"{distinctive[0]}-{distinctive[1]}",
            "issue_type": issue_type,
        },
    )
    return certificate


async def issue_manual_certificate(
    db: AsyncSession, user: CurrentUser, *, entity_id: uuid.UUID, **fields: Any
) -> SecretarialShareCertificate:
    """A certificate issued by hand, not by an allotment, transfer, split or replacement.

    Refused while Rule 9A or 9B is in force on its issue date (``demat.assert_certificate_allowed``):
    the company then issues shares only in demat. ``issue_certificate`` itself is not checked, because
    the flows that call it either cut no paper in demat already or replace paper that exists.
    """
    from app.services.secretarial import demat as demat_service

    assert user.company_id is not None
    entity = await get_entity(db, entity_id, user.company_id)
    await demat_service.assert_certificate_allowed(db, entity, on=fields.get("issued_on") or date.today())
    return await issue_certificate(db, user, entity_id=entity_id, **fields)


async def cancel_certificate(
    db: AsyncSession,
    user: CurrentUser,
    certificate_id: uuid.UUID,
    *,
    reason: str,
    cancelled_on: date | None = None,
    reissue: bool = True,
    reissue_to_member_id: uuid.UUID | None = None,
    reissue_issue_type: str = "duplicate",
) -> tuple[SecretarialShareCertificate, SecretarialShareCertificate | None]:
    """Cancel a certificate, optionally reissuing over the same distinctive range.

    Cancelling is a state change with a date and a stated reason, never a delete — the
    cancelled certificate is what proves the outstanding one is legitimate.

    ``reissue=False`` is the surrender case: shares bought back or consolidated away, where
    no replacement paper is due and the distinctive range simply stops being live.
    """
    assert user.company_id is not None
    certificate = await get_certificate(db, certificate_id, user.company_id)
    if certificate.status != "issued":
        raise ValidationError(
            f"Certificate {certificate.certificate_no} is already {certificate.status}"
        )
    if not reason or not reason.strip():
        raise ValidationError("Say why the certificate is being cancelled", field="reason")

    certificate.status = "cancelled"
    certificate.cancelled_on = cancelled_on or date.today()
    certificate.cancelled_reason = reason.strip()
    certificate.modified_by = user.id
    # Flush the cancellation before the replacement is inserted: the exclusion constraint
    # is `WHERE status = 'issued'`, so the old row has to leave that predicate first or
    # the reissue collides with the certificate it replaces.
    await db.flush()

    replacement = None
    if reissue:
        holder = reissue_to_member_id or certificate.member_id
        replacement = await issue_certificate(
            db,
            user,
            entity_id=certificate.entity_id,
            no_of_shares=certificate.no_of_shares,
            share_class=certificate.share_class,
            member_id=holder,
            holder_name=None if holder else certificate.holder_name,
            folio_no=certificate.folio_no,
            face_value=certificate.face_value,
            amount_paid_up=certificate.amount_paid_up,
            issue_type=reissue_issue_type,
            issued_on=cancelled_on or date.today(),
            capital_event_id=certificate.capital_event_id,
            supersedes_id=certificate.id,
            distinctive=(certificate.distinctive_from, certificate.distinctive_to),
            notes=f"Replaces certificate {certificate.certificate_no}: {reason.strip()}",
        )

    await log_audit(
        db,
        doctype=CERTIFICATE_DOCTYPE,
        document_id=certificate.id,
        action="cancel",
        user_id=user.id,
        company_id=user.company_id,
        data_after={
            "reason": reason.strip(),
            "replacement_no": replacement.certificate_no if replacement else None,
        },
    )
    return certificate, replacement


async def dematerialise_certificate(
    db: AsyncSession,
    user: CurrentUser,
    certificate_id: uuid.UUID,
    *,
    dematerialised_on: date | None = None,
    reference: str | None = None,
) -> tuple[SecretarialShareCertificate, SecretarialMember]:
    """The depository has confirmed a demat request: the certificate is cancelled and its shares
    are credited to the holder's demat holding on the register of members, in one step.

    Dematerialisation is how a physical holding ends: the holder surrenders the certificate through
    their depository participant, the company (or its RTA) confirms and cancels it, and from then on
    the shares exist only in the demat account. Recording the demat holding without cancelling the
    certificate leaves the same shares on paper and in demat at once.
    """
    assert user.company_id is not None
    certificate = await get_certificate(db, certificate_id, user.company_id)
    if certificate.status != "issued":
        raise ValidationError(f"Certificate {certificate.certificate_no} is already {certificate.status}")
    member = await db.get(SecretarialMember, certificate.member_id) if certificate.member_id else None
    if member is None or member.entity_id != certificate.entity_id:
        raise ValidationError(
            f"Certificate {certificate.certificate_no} is held by {certificate.holder_name}, who is not on "
            "the register of members. Add them under Members first: the demat holding is recorded there.",
            field="member_id",
        )
    entity = await get_entity(db, certificate.entity_id, user.company_id)
    depositories = (entity.demat or {}).get("depositories") or []
    depository = member.depository or (depositories[0] if depositories else None)
    when = dematerialised_on or date.today()

    certificate.status = "cancelled"
    certificate.cancelled_on = when
    certificate.cancelled_reason = (
        "Dematerialised"
        + (f" ({reference.strip()})" if reference and reference.strip() else "")
        + (f": the shares are credited to the holder's demat account with {depository}" if depository else "")
    )
    certificate.modified_by = user.id

    held = Decimal(member.shares_held or 0)
    member.demat_shares = min(Decimal(member.demat_shares or 0) + Decimal(certificate.no_of_shares), held)
    if depository and not member.depository:
        member.depository = depository
    member.modified_by = user.id
    await db.flush()

    await log_audit(
        db,
        doctype=CERTIFICATE_DOCTYPE,
        document_id=certificate.id,
        action="dematerialise",
        user_id=user.id,
        company_id=user.company_id,
        data_after={
            "certificate_no": certificate.certificate_no,
            "shares": str(certificate.no_of_shares),
            "member": member.member_name,
            "demat_shares": str(member.demat_shares),
            "reference": reference,
        },
    )
    return certificate, member


async def split_certificate(
    db: AsyncSession,
    user: CurrentUser,
    certificate_id: uuid.UUID,
    *,
    no_of_shares: Decimal,
    reason: str | None = None,
    on_date: date | None = None,
) -> tuple[SecretarialShareCertificate, SecretarialShareCertificate, SecretarialShareCertificate]:
    """Split one certificate into two, so part of a holding can move.

    ``post_transfer`` has always refused a partial surrender with *"Split the
    certificate first"* — and until now there was no such function, so the error
    told the user to do something the product could not do. This is that function.

    What a split is, in register terms: the paper is replaced, the shares are not.
    The original is cancelled and two replacements are cut over **contiguous halves
    of its own distinctive range**, to the same holder, on the same day. No numbers
    are allocated from the pool and none are returned to it, because a distinctive
    number identifies a share and the shares have not changed hands or ceased to
    exist — only the certificates they are evidenced by.

    Returns (cancelled original, the part being moved, the remainder).
    """
    assert user.company_id is not None
    certificate = await get_certificate(db, certificate_id, user.company_id)
    if certificate.status != "issued":
        raise ValidationError(
            f"Certificate {certificate.certificate_no} is {certificate.status} and cannot be split"
        )

    shares = Decimal(no_of_shares)
    if shares <= 0:
        raise ValidationError("Say how many shares to split off", field="no_of_shares")
    if shares >= certificate.no_of_shares:
        raise ValidationError(
            f"Certificate {certificate.certificate_no} covers {certificate.no_of_shares} shares; "
            f"splitting off {shares} would leave nothing behind. Use the whole certificate instead.",
            field="no_of_shares",
        )
    if certificate.distinctive_from is None or certificate.distinctive_to is None:
        raise ValidationError(
            f"Certificate {certificate.certificate_no} has no distinctive range recorded, so it "
            "cannot be split — the split is a division of that range."
        )

    # The first `shares` numbers go to the part being moved; the rest stay. Splitting
    # from the low end is arbitrary but has to be *consistent*, because the register
    # of transfers will be read back against these numbers years later.
    first_from = certificate.distinctive_from
    first_to = first_from + int(shares) - 1
    rest_from = first_to + 1
    rest_to = certificate.distinctive_to

    why = (reason or "").strip() or (
        f"Split to transfer {shares} of {certificate.no_of_shares} shares"
    )
    when = on_date or date.today()

    certificate.status = "cancelled"
    certificate.cancelled_on = when
    certificate.cancelled_reason = why
    certificate.modified_by = user.id
    # Same ordering reason as cancel_certificate: the exclusion constraint is
    # `WHERE status = 'issued'`, so the original has to leave that predicate before
    # either replacement claims part of its range.
    await db.flush()

    common = {
        "entity_id": certificate.entity_id,
        "share_class": certificate.share_class,
        "member_id": certificate.member_id,
        "holder_name": None if certificate.member_id else certificate.holder_name,
        "folio_no": certificate.folio_no,
        "face_value": certificate.face_value,
        "amount_paid_up": certificate.amount_paid_up,
        "issue_type": "split",
        "issued_on": when,
        "capital_event_id": certificate.capital_event_id,
        "supersedes_id": certificate.id,
    }
    moving = await issue_certificate(
        db,
        user,
        no_of_shares=shares,
        distinctive=(first_from, first_to),
        notes=f"Split from certificate {certificate.certificate_no}: {why}",
        **common,
    )
    remainder = await issue_certificate(
        db,
        user,
        no_of_shares=certificate.no_of_shares - shares,
        distinctive=(rest_from, rest_to),
        notes=f"Balance of certificate {certificate.certificate_no} after split",
        **common,
    )

    await log_audit(
        db,
        doctype=CERTIFICATE_DOCTYPE,
        document_id=certificate.id,
        action="cancel",
        user_id=user.id,
        company_id=user.company_id,
        data_after={
            "reason": why,
            "split_into": [moving.certificate_no, remainder.certificate_no],
            "distinctive": [
                [first_from, first_to],
                [rest_from, rest_to],
            ],
        },
    )
    return certificate, moving, remainder


async def list_certificates(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    entity_id: uuid.UUID | None = None,
    member_id: uuid.UUID | None = None,
    status: str | None = None,
    share_class: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[SecretarialShareCertificate], int]:
    stmt = select(SecretarialShareCertificate).where(
        SecretarialShareCertificate.company_id == company_id
    )
    if entity_id:
        stmt = stmt.where(SecretarialShareCertificate.entity_id == entity_id)
    # Plan §8.1: a delegated user sees only the entities their grant named.
    stmt = await scope_entities(db, stmt, SecretarialShareCertificate.entity_id, company_id)
    if member_id:
        stmt = stmt.where(SecretarialShareCertificate.member_id == member_id)
    if status:
        stmt = stmt.where(SecretarialShareCertificate.status == status)
    if share_class:
        stmt = stmt.where(SecretarialShareCertificate.share_class == share_class)
    stmt = stmt.order_by(SecretarialShareCertificate.certificate_no.desc())
    return await paginate(db, stmt, page, page_size)


# --- SH-4 transfers ---------------------------------------------------------------


async def get_transfer(
    db: AsyncSession, transfer_id: uuid.UUID, company_id: uuid.UUID
) -> SecretarialShareTransferDetail:
    row = await db.get(SecretarialShareTransferDetail, transfer_id)
    if row is None or row.company_id != company_id:
        raise NotFoundError("Share transfer not found")
    await enforce_entity_access(db, row.entity_id, company_id, "Share transfer")
    return row


def _check_transition(current: str, target: str) -> None:
    if target not in _TRANSFER_NEXT.get(current, ()):
        raise ValidationError(
            f"A transfer that is {current} cannot become {target}. "
            f"From {current} the next step is: "
            + (", ".join(_TRANSFER_NEXT.get(current, ())) or "nothing — it is final")
        )


async def _resolve_party(
    db: AsyncSession, entity_id: uuid.UUID, member_id: uuid.UUID | None, name: str | None
) -> tuple[SecretarialMember | None, str, str | None]:
    if member_id:
        member = await db.get(SecretarialMember, member_id)
        if member is None or member.entity_id != entity_id:
            raise NotFoundError("Member not found on this entity")
        return member, member.member_name, member.folio_no
    if not name:
        raise ValidationError("Name a member or give a name")
    return None, name, None


async def create_transfer(
    db: AsyncSession,
    user: CurrentUser,
    *,
    entity_id: uuid.UUID,
    no_of_shares: Decimal,
    executed_on: date,
    share_class: str = "Equity",
    transferor_member_id: uuid.UUID | None = None,
    transferee_member_id: uuid.UUID | None = None,
    transferor_name: str | None = None,
    transferee_name: str | None = None,
    face_value: Decimal | None = None,
    consideration: Decimal = Decimal("0"),
    stamp_duty: Decimal | None = None,
    lodged_on: date | None = None,
    depository_ref: str | None = None,
    notes: str | None = None,
) -> SecretarialShareTransferDetail:
    """Record the SH-4 as lodged, or a transfer in demat. Nothing moves yet — the board has not
    approved it.

    While Rule 9A or 9B is in force on the date of transfer the shares can only move between demat
    accounts (the holder dematerialises first), so the row is a transfer in demat: no instrument is
    lodged with the company (s.56(1) excepts a transfer between beneficial owners in a depository's
    records) and the stamp duty, if any, is collected by the depository. The mode is settled again
    when the board approves it, on the date of approval.
    """
    assert user.company_id is not None
    await get_entity(db, entity_id, user.company_id)
    mode = "demat" if await _demat_in_force(db, user, entity_id, executed_on) else "physical"

    _, from_name, from_folio = await _resolve_party(
        db, entity_id, transferor_member_id, transferor_name
    )
    _, to_name, to_folio = await _resolve_party(db, entity_id, transferee_member_id, transferee_name)

    if transferor_member_id and transferor_member_id == transferee_member_id:
        raise ValidationError("A member cannot transfer shares to themselves")

    await db.execute(
        select(SecretarialEntity.id).where(SecretarialEntity.id == entity_id).with_for_update()
    )
    next_no = (
        await db.execute(
            select(
                func.coalesce(func.max(SecretarialShareTransferDetail.instrument_no), 0)
            ).where(SecretarialShareTransferDetail.entity_id == entity_id)
        )
    ).scalar_one() + 1

    transfer = SecretarialShareTransferDetail(
        company_id=user.company_id,
        entity_id=entity_id,
        instrument_no=next_no,
        transferor_member_id=transferor_member_id,
        transferee_member_id=transferee_member_id,
        transferor_name=from_name,
        transferee_name=to_name,
        transferor_folio=from_folio,
        transferee_folio=to_folio,
        share_class=share_class,
        no_of_shares=no_of_shares,
        face_value=face_value,
        consideration=consideration,
        stamp_duty=stamp_duty,
        executed_on=executed_on,
        lodged_on=lodged_on if mode == "physical" else None,
        mode=mode,
        depository_ref=depository_ref,
        status="draft",
        notes=notes,
        owner=user.id,
        modified_by=user.id,
    )
    db.add(transfer)
    await db.flush()

    await log_audit(
        db,
        doctype=TRANSFER_DOCTYPE,
        document_id=transfer.id,
        action="create",
        user_id=user.id,
        company_id=user.company_id,
        data_after={
            "instrument_no": next_no,
            "mode": mode,
            "from": from_name,
            "to": to_name,
            "shares": str(no_of_shares),
        },
    )
    return transfer


async def update_transfer(
    db: AsyncSession, user: CurrentUser, transfer_id: uuid.UUID, changes: dict[str, Any]
) -> SecretarialShareTransferDetail:
    assert user.company_id is not None
    transfer = await get_transfer(db, transfer_id, user.company_id)
    if transfer.status != "draft":
        raise ValidationError(
            "Only a draft instrument can be edited. Approve, post or revert it instead."
        )
    for field, value in changes.items():
        if value is not None and hasattr(transfer, field) and field != "mode":
            setattr(transfer, field, value)
    if changes.get("executed_on"):
        in_demat = await _demat_in_force(db, user, transfer.entity_id, transfer.executed_on)
        transfer.mode = "demat" if in_demat else "physical"
    transfer.modified_by = user.id
    await db.flush()
    return transfer


async def approve_transfer(
    db: AsyncSession,
    user: CurrentUser,
    transfer_id: uuid.UUID,
    *,
    board_meeting_id: uuid.UUID | None = None,
    board_agenda_item_id: uuid.UUID | None = None,
    circular_id: uuid.UUID | None = None,
    approved_on: date | None = None,
) -> SecretarialShareTransferDetail:
    """Attach the board decision that registers the transfer under s.56.

    The authority is checked to exist and to be a *decision*, not merely a scheduled
    meeting: a transfer approved by a meeting that has not been held yet is a
    back-dated approval, which is the thing the register exists to make visible.
    """
    assert user.company_id is not None
    transfer = await get_transfer(db, transfer_id, user.company_id)
    _check_transition(transfer.status, "board_approved")

    if board_meeting_id:
        meeting = await db.get(SecretarialMeeting, board_meeting_id)
        if meeting is None or meeting.company_id != user.company_id:
            raise NotFoundError("Meeting not found")
        if meeting.status in ("draft", "scheduled", "circulated", "cancelled"):
            raise ValidationError(
                f"That meeting has not been held yet (it is {meeting.status}). A transfer "
                "cannot be approved by a meeting that has not happened."
            )
        transfer.board_meeting_id = board_meeting_id
        transfer.board_agenda_item_id = board_agenda_item_id
        approved_on = approved_on or (india_time(meeting.held_at).date() if meeting.held_at else None)
    elif circular_id:
        circular = await db.get(SecretarialCircular, circular_id)
        if circular is None or circular.company_id != user.company_id:
            raise NotFoundError("Circular resolution not found")
        if circular.status not in ("passed", "ratified"):
            raise ValidationError(
                f"That circular resolution is {circular.status}, not passed."
            )
        transfer.circular_id = circular_id
        approved_on = approved_on or (circular.decided_at.date() if circular.decided_at else None)
    else:
        raise ValidationError(
            "A transfer is approved by a board meeting or a passed circular resolution"
        )

    # Rule 9A / 9B: once in force, a holder must dematerialise before transferring, so the company
    # may not register a transfer of shares still in physical form.
    from app.services.secretarial import demat as demat_service

    await demat_service.assert_transfer_allowed(
        db,
        await get_entity(db, transfer.entity_id, user.company_id),
        transferor_member_id=transfer.transferor_member_id,
        no_of_shares=transfer.no_of_shares,
        on=approved_on or date.today(),
    )
    # Approval is where the mode is settled: the check above has just refused physical shares if
    # the rule is in force, so what the board approves then is a transfer in demat.
    in_demat = await _demat_in_force(db, user, transfer.entity_id, approved_on or date.today())
    transfer.mode = "demat" if in_demat else "physical"
    if in_demat:
        transfer.lodged_on = None

    transfer.status = "board_approved"
    transfer.approved_on = approved_on or date.today()
    transfer.modified_by = user.id
    await db.flush()

    await log_audit(
        db,
        doctype=TRANSFER_DOCTYPE,
        document_id=transfer.id,
        action="approve",
        user_id=user.id,
        company_id=user.company_id,
        data_after={"approved_on": str(transfer.approved_on), "mode": transfer.mode},
    )
    return transfer


async def post_transfer(
    db: AsyncSession,
    user: CurrentUser,
    transfer_id: uuid.UUID,
    *,
    posted_on: date | None = None,
    surrender_certificate_id: uuid.UUID | None = None,
    issue_certificate_to_transferee: bool = True,
) -> SecretarialShareTransferDetail:
    """Move the shares: cap table, old certificate, new certificate — one transaction.

    Where the entity's books are in this account the accounts-side ``ShareTransfer`` is
    created and submitted, so the derived balances change there and nowhere else. Where
    they are not, the certificates alone carry the register, and ``share_transfer_id``
    stays null to say which mode this row is in.

    A transfer in demat (``mode == "demat"``) moves no certificate: the shares went from one
    demat account to the other through the depository, and a share held in a depository has
    no distinctive number (s.45 proviso). Only the register of members and the ledger move.
    """
    assert user.company_id is not None
    transfer = await get_transfer(db, transfer_id, user.company_id)
    _check_transition(transfer.status, "issued_posted")

    entity = await get_entity(db, transfer.entity_id, user.company_id)
    shares = int(Decimal(transfer.no_of_shares))
    if Decimal(shares) != Decimal(transfer.no_of_shares):
        raise ValidationError("Shares are transferred in whole numbers")
    in_demat = transfer.mode == "demat"
    if in_demat and surrender_certificate_id:
        raise ValidationError(
            f"{transfer.instrument_label} is a transfer in demat: the shares moved between demat accounts, "
            "so there is no certificate to surrender. If a certificate is still live for shares that "
            "were dematerialised, mark it Dematerialised under Certificates.",
            field="surrender_certificate_id",
        )

    # 1. The certificate being given up decides the distinctive range that travels.
    surrendered = None
    if surrender_certificate_id:
        surrendered = await get_certificate(db, surrender_certificate_id, user.company_id)
        if surrendered.entity_id != transfer.entity_id:
            raise NotFoundError("That certificate belongs to another entity")
        if surrendered.status != "issued":
            raise ValidationError(
                f"Certificate {surrendered.certificate_no} is {surrendered.status} and cannot be surrendered"
            )
        if Decimal(surrendered.no_of_shares) != Decimal(transfer.no_of_shares):
            # Whole shares, as the check above guarantees for the transfer -- "300.0000" is
            # noise in a sentence telling someone what to do next.
            covers = Decimal(surrendered.no_of_shares)
            raise ValidationError(
                f"Certificate {surrendered.certificate_no} covers {covers:,.0f} shares but the "
                f"transfer is for {shares:,}. Split it into {shares:,} and "
                f"{covers - shares:,.0f} first (Certificates → Split), then surrender the "
                f"smaller one."
            )
        surrendered.status = "cancelled"
        surrendered.cancelled_on = posted_on or date.today()
        surrendered.cancelled_reason = (
            f"Transferred to {transfer.transferee_name} under instrument "
            f"{transfer.instrument_label}"
        )
        surrendered.modified_by = user.id
        await db.flush()  # leave the exclusion predicate before the replacement lands
        transfer.distinctive_from = surrendered.distinctive_from
        transfer.distinctive_to = surrendered.distinctive_to
        transfer.surrendered_certificate_id = surrendered.id

    # 2. The cap-table movement, where there is a cap table.
    if entity.linked_company_id:
        transfer.share_transfer_id = await _post_accounts_transfer(db, user, transfer, entity)

    # 3. The transferee's certificate, over the same numbers where they travelled. None in demat.
    if issue_certificate_to_transferee and not in_demat:
        issued = await issue_certificate(
            db,
            user,
            entity_id=transfer.entity_id,
            no_of_shares=transfer.no_of_shares,
            share_class=transfer.share_class,
            member_id=transfer.transferee_member_id,
            holder_name=transfer.transferee_name if not transfer.transferee_member_id else None,
            folio_no=transfer.transferee_folio,
            face_value=transfer.face_value,
            issue_type="renewed" if surrendered else "original",
            issued_on=posted_on or date.today(),
            supersedes_id=surrendered.id if surrendered else None,
            distinctive=(
                (surrendered.distinctive_from, surrendered.distinctive_to) if surrendered else None
            ),
            notes=f"Issued on transfer under instrument {transfer.instrument_label}",
        )
        transfer.issued_certificate_id = issued.id
        if not surrendered:
            transfer.distinctive_from = issued.distinctive_from
            transfer.distinctive_to = issued.distinctive_to

    # 4. Realign the Phase-1 declared holdings so the members register does not contradict
    #    the certificates sitting next to it on screen.
    await _shift_declared_holdings(
        db, transfer, sign=1, in_demat=in_demat or await _moved_in_demat(db, user, transfer)
    )

    transfer.status = "issued_posted"
    transfer.posted_on = posted_on or date.today()
    transfer.modified_by = user.id
    await db.flush()

    await log_audit(
        db,
        doctype=TRANSFER_DOCTYPE,
        document_id=transfer.id,
        action="post",
        user_id=user.id,
        company_id=user.company_id,
        data_after={
            "posted_on": str(transfer.posted_on),
            "mode": transfer.mode,
            "surrendered_certificate": surrendered.certificate_no if surrendered else None,
            "issued_certificate": transfer.issued_certificate_id and str(transfer.issued_certificate_id),
            "cap_table_row": transfer.share_transfer_id and str(transfer.share_transfer_id),
        },
    )
    return transfer


async def _post_accounts_transfer(
    db: AsyncSession,
    user: CurrentUser,
    transfer: SecretarialShareTransferDetail,
    entity: SecretarialEntity,
) -> uuid.UUID | None:
    """Create and submit the accounts-side movement, if both members are mapped.

    Deliberately quiet about a partial mapping: a member with no ``shareholder_id`` is
    the normal state for an entity whose secretarial register was set up before its
    books, and refusing the whole transfer over it would be the wrong trade. The row
    records that no cap-table movement was made, and the register still balances.
    """
    from app.models.accounts import ShareType  # local: avoids a module-level accounts import

    if not (transfer.transferor_member_id and transfer.transferee_member_id):
        return None

    from_member = await db.get(SecretarialMember, transfer.transferor_member_id)
    to_member = await db.get(SecretarialMember, transfer.transferee_member_id)
    if not (from_member and to_member and from_member.shareholder_id and to_member.shareholder_id):
        return None

    share_type_id = await db.scalar(
        select(ShareType.id).where(
            ShareType.company_id == entity.linked_company_id,
            ShareType.share_type_name == transfer.share_class,
        )
    )
    if share_type_id is None:
        return None

    shares = int(Decimal(transfer.no_of_shares))
    rate = (
        (Decimal(transfer.consideration) / Decimal(shares))
        if shares and transfer.consideration
        else Decimal("0")
    )
    row = ShareTransfer(
        company_id=entity.linked_company_id,
        name=transfer.instrument_label,
        transfer_type="Transfer",
        from_shareholder_id=from_member.shareholder_id,
        to_shareholder_id=to_member.shareholder_id,
        share_type_id=share_type_id,
        no_of_shares=shares,
        rate=rate,
        amount=Decimal(transfer.consideration or 0),
        transfer_date=transfer.posted_on or transfer.executed_on,
        status="Submitted",
        docstatus=1,
        remarks=(
            f"Transfer in demat {transfer.instrument_label}"
            + (f" ({transfer.depository_ref})" if transfer.depository_ref else "")
            if transfer.mode == "demat"
            else f"Registered under instrument {transfer.instrument_label}"
        ),
        owner=user.id,
        modified_by=user.id,
    )
    db.add(row)
    await db.flush()
    return row.id


async def _demat_in_force(db: AsyncSession, user: CurrentUser, entity_id: uuid.UUID, on: date) -> bool:
    """Is Rule 9A or 9B in force for the entity on ``on``? Then its securities move and are issued
    only in dematerialised form."""
    from app.services.secretarial import demat as demat_service

    entity = await get_entity(db, entity_id, user.company_id)
    result = await demat_service.scope(db, entity, on=on)
    return result["status"] == "in_force" and result["regime"] in ("rule_9a", "rule_9b")


async def _moved_in_demat(db: AsyncSession, user: CurrentUser, transfer: SecretarialShareTransferDetail) -> bool:
    """Was Rule 9A or 9B in force when the transfer was approved? Then the approval refused anything
    but dematerialised shares (``demat.assert_transfer_allowed``), so what moved was in demat."""
    return await _demat_in_force(db, user, transfer.entity_id, transfer.approved_on or date.today())


async def _shift_allotted_holdings(
    db: AsyncSession, event: SecretarialCapitalEvent, *, in_demat: bool
) -> list[str]:
    """Bring the register of members in line with an allotment, or with a completed buy-back.

    The certificates were cut, but each member's ``shares_held`` stayed where it was: after a
    rights issue the register of members showed the holdings from before it, while the
    certificates showed the shares as allotted. A buy-back takes the shares off instead.

    Under Rule 9A or 9B in force on the allotment date the company issues securities only in
    demat (r.9A(1)(a), r.9B(1)(a)), so the shares are credited to the holder's demat holding by
    the same rule as a transfer: a holder with no shares before starts at the shares allotted,
    one whose earlier holding was never recorded stays "not recorded".

    Returns the names of allottees with no member on the register: their shares are on a
    certificate but someone has to enter them as a member (s.88)."""
    sign = -1 if event.event_type == "buyback" else 1
    not_on_register: list[str] = []
    for allottee in event.allottees or []:
        shares = Decimal(str(allottee.get("shares") or 0))
        if shares <= 0:
            continue
        member = (
            await db.get(SecretarialMember, uuid.UUID(str(allottee["member_id"])))
            if allottee.get("member_id")
            else None
        )
        if member is None or member.entity_id != event.entity_id:
            not_on_register.append(str(allottee.get("name") or "an allottee with no name"))
            continue
        before = member.shares_held or Decimal(0)
        member.shares_held = max(before + shares * sign, Decimal(0))
        if in_demat:
            if member.demat_shares is not None or before == 0:
                member.demat_shares = max((member.demat_shares or Decimal(0)) + shares * sign, Decimal(0))
        elif member.demat_shares is not None and member.demat_shares > member.shares_held:
            member.demat_shares = member.shares_held
        if member.share_class is None:
            member.share_class = event.share_class
    await db.flush()
    return not_on_register


async def _shift_declared_holdings(
    db: AsyncSession, transfer: SecretarialShareTransferDetail, *, sign: int, in_demat: bool = False
) -> None:
    """Move the Phase-1 ``shares_held`` snapshot by the transferred amount.

    ``sign=1`` on posting, ``sign=-1`` on revert. These columns are the *opening*
    position for an entity that has a transfer ledger — keeping them aligned is a
    display concern, not a source of truth, which is why nothing is validated against
    them here.

    ``in_demat``: the shares moved were dematerialised (Rule 9A/9B in force at approval), so the demat
    holdings move with them; a transferee with no shares before starts at the shares received, one whose
    earlier holding was never recorded stays "not recorded". Otherwise the shares moved were physical and
    a holder's demat figure is only kept from ending above what they hold.
    """
    delta = Decimal(transfer.no_of_shares) * sign
    for member_id, direction in (
        (transfer.transferor_member_id, -1),
        (transfer.transferee_member_id, 1),
    ):
        if not member_id:
            continue
        member = await db.get(SecretarialMember, member_id)
        if member is None:
            continue
        before = member.shares_held or Decimal(0)
        member.shares_held = before + delta * direction
        if in_demat:
            if member.demat_shares is not None or before == 0:
                member.demat_shares = max((member.demat_shares or Decimal(0)) + delta * direction, Decimal(0))
        elif member.demat_shares is not None and member.demat_shares > member.shares_held:
            member.demat_shares = max(member.shares_held, Decimal(0))
        if member.share_class is None:
            member.share_class = transfer.share_class
    await db.flush()


async def revert_transfer(
    db: AsyncSession,
    user: CurrentUser,
    transfer_id: uuid.UUID,
    *,
    reason: str,
    reverted_on: date | None = None,
) -> SecretarialShareTransferDetail:
    """Undo a posted transfer, leaving the whole trail in place.

    The cap-table row is cancelled (the accounts service already recomputes balances from
    the submitted rows, so there is nothing to reverse by hand), the issued certificate is
    cancelled, and the surrendered one is reissued to its original holder over the same
    distinctive range. Every row involved stays readable, and the reason is stored where
    an inspection will find it.
    """
    assert user.company_id is not None
    transfer = await get_transfer(db, transfer_id, user.company_id)
    _check_transition(transfer.status, "reverted")
    if not reason or not reason.strip():
        raise ValidationError("A reversal has to say why", field="reason")

    # Maker-checker, if this firm has switched it on. A reversal realigns the register
    # of members after the fact, so it is one of the actions worth a second pair of
    # eyes. After validation and before any write, so a checker reviews a request that
    # would actually have succeeded.
    await approvals.guard(
        db,
        action="transfer.revert",
        doctype=TRANSFER_DOCTYPE,
        document_id=transfer.id,
        entity_id=transfer.entity_id,
        user=user,
        summary=f"Revert {transfer.instrument_label}: {reason.strip()[:120]}",
    )

    when = reverted_on or date.today()

    if transfer.issued_certificate_id:
        issued = await get_certificate(db, transfer.issued_certificate_id, user.company_id)
        if issued.status == "issued":
            issued.status = "cancelled"
            issued.cancelled_on = when
            issued.cancelled_reason = f"Transfer {transfer.instrument_label} reverted: {reason.strip()}"
            issued.modified_by = user.id
            await db.flush()

    if transfer.surrendered_certificate_id:
        original = await get_certificate(db, transfer.surrendered_certificate_id, user.company_id)
        await issue_certificate(
            db,
            user,
            entity_id=transfer.entity_id,
            no_of_shares=original.no_of_shares,
            share_class=original.share_class,
            member_id=original.member_id,
            holder_name=original.holder_name if not original.member_id else None,
            folio_no=original.folio_no,
            face_value=original.face_value,
            amount_paid_up=original.amount_paid_up,
            issue_type="renewed",
            issued_on=when,
            supersedes_id=original.id,
            distinctive=(original.distinctive_from, original.distinctive_to),
            notes=(
                f"Reissued to {original.holder_name} on reversal of "
                f"{transfer.instrument_label}: {reason.strip()}"
            ),
        )

    if transfer.share_transfer_id:
        row = await db.get(ShareTransfer, transfer.share_transfer_id)
        if row is not None and row.status == "Submitted":
            # Balances are derived from submitted rows, so cancelling is the reversal.
            row.status = "Cancelled"
            row.docstatus = 2
            row.modified_by = user.id
            await db.flush()

    await _shift_declared_holdings(
        db, transfer, sign=-1,
        in_demat=transfer.mode == "demat" or await _moved_in_demat(db, user, transfer),
    )

    transfer.status = "reverted"
    transfer.reverted_on = when
    transfer.reverted_reason = reason.strip()
    transfer.modified_by = user.id
    await db.flush()

    await log_audit(
        db,
        doctype=TRANSFER_DOCTYPE,
        document_id=transfer.id,
        action="revert",
        user_id=user.id,
        company_id=user.company_id,
        data_after={"reason": reason.strip(), "reverted_on": str(when)},
    )
    return transfer


async def list_transfers(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    entity_id: uuid.UUID | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[SecretarialShareTransferDetail], int]:
    stmt = select(SecretarialShareTransferDetail).where(
        SecretarialShareTransferDetail.company_id == company_id
    )
    if entity_id:
        stmt = stmt.where(SecretarialShareTransferDetail.entity_id == entity_id)
    # Plan §8.1: a delegated user sees only the entities their grant named.
    stmt = await scope_entities(db, stmt, SecretarialShareTransferDetail.entity_id, company_id)
    if status:
        stmt = stmt.where(SecretarialShareTransferDetail.status == status)
    stmt = stmt.order_by(SecretarialShareTransferDetail.instrument_no.desc())
    return await paginate(db, stmt, page, page_size)


# --- Capital events ---------------------------------------------------------------


async def get_event(
    db: AsyncSession, event_id: uuid.UUID, company_id: uuid.UUID
) -> SecretarialCapitalEvent:
    row = await db.get(SecretarialCapitalEvent, event_id)
    if row is None or row.company_id != company_id:
        raise NotFoundError("Capital event not found")
    await enforce_entity_access(db, row.entity_id, company_id, "Capital event")
    return row


async def _assert_event_authority(db: AsyncSession, entity_id: uuid.UUID, links: dict[str, Any]) -> None:
    """The meetings and circular an event rests on are this entity's, and each is the kind it is filed
    as: the general meeting's date is what MGT-14 for a special resolution counts from (s.117(1))."""
    # A committee of the board (an allotment committee, say) acts for the board.
    kinds = {"board_meeting_id": ("board", "committee"), "general_meeting_id": ("agm", "egm")}
    for field, allowed in kinds.items():
        if not links.get(field):
            continue
        meeting = await db.get(SecretarialMeeting, links[field])
        if meeting is None or meeting.entity_id != entity_id:
            raise ValidationError("That meeting is not one of this company's", field=field)
        if meeting.meeting_type not in allowed:
            what = "a board or committee meeting" if field == "board_meeting_id" else "an AGM or EGM"
            raise ValidationError(
                f"The {meeting.meeting_type.upper()} cannot be linked here: this needs {what}", field=field
            )
    if links.get("circular_id"):
        circular = await db.get(SecretarialCircular, links["circular_id"])
        if circular is None or circular.entity_id != entity_id:
            raise ValidationError("That circular resolution is not one of this company's", field="circular_id")


async def create_event(
    db: AsyncSession, user: CurrentUser, payload: dict[str, Any]
) -> SecretarialCapitalEvent:
    assert user.company_id is not None
    entity_id = payload["entity_id"]
    await get_entity(db, entity_id, user.company_id)
    await _assert_event_authority(db, entity_id, payload)

    if payload.get("event_type") == "esop_exercise":
        # An exercise only exists in relation to the grant it is taken up under: it
        # inherits that grant's price and authority and is checked against how many
        # options were granted. Opening one by hand would allot shares with none of
        # that behind them, so the only door is `exercise_options`.
        raise ValidationError(
            "An ESOP exercise is recorded from the grant it arises under — open the "
            "grant and use Exercise.",
            field="event_type",
        )

    event = SecretarialCapitalEvent(
        company_id=user.company_id, status="draft", owner=user.id, modified_by=user.id, **payload
    )
    if event.total_amount is None and event.shares_offered and event.price_per_share:
        event.total_amount = Decimal(event.shares_offered) * Decimal(event.price_per_share)
    db.add(event)
    await db.flush()

    await log_audit(
        db,
        doctype=EVENT_DOCTYPE,
        document_id=event.id,
        action="create",
        user_id=user.id,
        company_id=user.company_id,
        data_after={"event_type": event.event_type, "title": event.title},
    )
    return event


async def update_event(
    db: AsyncSession, user: CurrentUser, event_id: uuid.UUID, changes: dict[str, Any]
) -> SecretarialCapitalEvent:
    assert user.company_id is not None
    event = await get_event(db, event_id, user.company_id)
    if event.status in ("allotted", "cancelled"):
        raise ValidationError(f"An event that is {event.status} is closed to editing")
    await _assert_event_authority(db, event.entity_id, changes)
    for field, value in changes.items():
        if hasattr(event, field):
            setattr(event, field, value)
    event.modified_by = user.id
    await db.flush()
    return event


async def approve_event(
    db: AsyncSession, user: CurrentUser, event_id: uuid.UUID
) -> SecretarialCapitalEvent:
    """Mark the offer as authorised — and, for a dividend, check s.123 first.

    The verdict is frozen onto the row. A dividend approved when the figures said it was
    covered stays approved on that basis even if the accounts are later restated; what an
    inspection asks is what the board knew, not what today's ledger says.
    """
    assert user.company_id is not None
    event = await get_event(db, event_id, user.company_id)
    if "approved" not in _EVENT_NEXT.get(event.status, ()):
        raise ValidationError(f"An event that is {event.status} cannot be approved")

    if not (event.board_meeting_id or event.general_meeting_id or event.circular_id):
        raise ValidationError(
            "Name the meeting or circular resolution that authorised this — an offer "
            "with no resolution behind it is not an offer"
        )

    # Rule 9A / 9B: before an offer, buy-back, bonus or rights issue the promoters, directors and
    # KMP must hold everything in demat, and the company must not be in default of the depository
    # fees or deposit. Checked before the maker-checker step for the same reason as the resolution.
    from app.services.secretarial import demat as demat_service

    await demat_service.assert_offer_allowed(
        db, await get_entity(db, event.entity_id, user.company_id), event.event_type, on=date.today()
    )

    # Allotments and dividends follow from this, so it is gated like the other actions
    # whose consequences are hard to walk back. Placed after the resolution check so a
    # checker is never asked to approve something that could not have been approved.
    await approvals.guard(
        db,
        action="capital.approve",
        doctype=EVENT_DOCTYPE,
        document_id=event.id,
        entity_id=event.entity_id,
        user=user,
        summary=f"Approve {event.title}",
    )

    if event.event_type == "dividend":
        from app.services.secretarial import s186 as s186_service

        entity = await get_entity(db, event.entity_id, user.company_id)
        check = await s186_service.dividend_check(
            db, entity, event.fy or "", proposed=event.total_amount
        )
        if check["verdict"] == "exceeded":
            raise ValidationError(
                "s.123: the proposed dividend exceeds distributable profit — "
                + "; ".join(check["reasons"])
            )
        event.solvency_check = s186_service.as_jsonb(check)

    event.status = "approved"
    event.modified_by = user.id
    await db.flush()
    prepared = await _prepare_approval_filings(db, user, event)

    await log_audit(
        db,
        doctype=EVENT_DOCTYPE,
        document_id=event.id,
        action="approve",
        user_id=user.id,
        company_id=user.company_id,
        data_after={"solvency_check": event.solvency_check, "filings_prepared": prepared},
    )
    return event


# Filings that follow from the *authorisation*, not from an allotment. Raised when the event is approved.
#   capital_increase -> SH-7, thirty days from the resolution altering the capital (s.64(1))
#   buyback          -> SH-9 (declaration of solvency) and SH-8 (letter of offer), both to be filed
#                       with the Registrar *before* the letter of offer is sent (s.68(6); Rule 17),
#                       so they fall due on the offer date, not a number of days after anything.
# MGT-14 for the special resolution behind an event is not in this table: see _SPECIAL_RESOLUTION_EVENTS.
_APPROVAL_FILINGS: dict[str, tuple[str, ...]] = {
    "capital_increase": ("SH-7",),
    "buyback": ("SH-9", "SH-8"),
}

# --- MGT-14 for the special resolution behind a capital event ---------------------------------------
# Every special resolution is filed in MGT-14 (s.117(3)(a)) "within thirty days of the passing" of it
# (s.117(1)). These events rest on one, passed by the general meeting before the shares move:
#   preferential_allotment -> s.62(1)(c).
#   private_placement      -> rule 14(1) of the Prospectus and Allotment Rules: a special resolution for
#                             each offer.
#   esop_grant             -> s.62(1)(b) and rule 12(1) of the Share Capital Rules, for the scheme. A
#                             private company may pass it as an ordinary resolution (G.S.R. 464(E), 5 June
#                             2015), which is not filed, so there MGT-14 follows only an item recorded as
#                             special. One resolution covers every grant under the scheme, so one MGT-14
#                             per meeting. A grant with no general meeting linked raises none: it is often
#                             a later grant under a scheme approved long ago.
#   buyback                -> s.68(2)(b), above ten per cent of paid-up equity capital and free reserves.
#                             Up to that the board authorises it (the proviso), so only a buy-back with a
#                             general meeting linked raises it.
# An exercise of options rests on the scheme's resolution and raises nothing of its own.
#
# Signing the general meeting's minutes also puts each special resolution on the calendar as an MGT-14
# row (``events.on_minutes_signed``). The filing prepared here is linked to that row, so filing it closes
# the row; whichever comes first, the other finds it (``link_mgt14_to_minutes``).
_SPECIAL_RESOLUTION_EVENTS: dict[str, str] = {
    "preferential_allotment": "s.62(1)(c)",
    "private_placement": "rule 14(1) of the Prospectus and Allotment Rules",
    "esop_grant": "s.62(1)(b) and rule 12(1) of the Share Capital Rules",
    "buyback": "s.68(2)(b)",
}
# The words that tie an agenda item to the event, when its meeting passed more than one resolution.
_RESOLUTION_WORDS: dict[str, tuple[str, ...]] = {
    "preferential_allotment": ("preferential",),
    "private_placement": ("private placement",),
    "esop_grant": ("stock option", "esop", "option scheme", "option plan"),
    "buyback": ("buy-back", "buyback", "buy back"),
}
_MGT14_DAYS = 30
_NOT_HELD = ("draft", "scheduled", "circulated", "cancelled")
# A calendar row in one of these needs nothing more filed.
_ROW_SETTLED = ("filed", "completed", "waived", "not_applicable")


async def _special_resolution_on(db: AsyncSession, event: SecretarialCapitalEvent) -> date | None:
    """The day the event's general meeting was held (India time), if one is linked and has been held."""
    if not event.general_meeting_id:
        return None
    meeting = await db.get(SecretarialMeeting, event.general_meeting_id)
    if meeting is None or meeting.held_at is None or meeting.status in _NOT_HELD:
        return None
    return india_time(meeting.held_at).date()


async def _resolution_item(
    db: AsyncSession, event: SecretarialCapitalEvent, *, only_special_will_do: bool
) -> tuple[SecretarialAgendaItem | None, int]:
    """The agenda item of the event's general meeting that passed its resolution, and how many special
    resolutions that meeting passed. An item whose words name the event is the one, preferring a special
    one if several do; failing that, the meeting's only special resolution, when the event must rest on
    one (``only_special_will_do``). None when it cannot be told."""
    if not event.general_meeting_id:
        return None, 0
    rows = (
        await db.execute(
            select(SecretarialAgendaItem)
            .where(
                SecretarialAgendaItem.meeting_id == event.general_meeting_id,
                SecretarialAgendaItem.resolution_kind.in_(("ordinary", "special")),
            )
            .order_by(SecretarialAgendaItem.seq)
        )
    ).scalars().all()
    # A resolution that failed, or was never moved, passed nothing (as in events.on_minutes_signed).
    moved = [r for r in rows if r.is_passed is not False and r.outcome not in ("noted", "deferred", "withdrawn")]
    specials = [r for r in moved if r.resolution_kind == "special"]
    words = _RESOLUTION_WORDS.get(event.event_type or "", ())
    named = [
        r for r in moved
        if any(w in " ".join(filter(None, (r.title, r.resolution_text))).lower() for w in words)
    ]
    if len(named) > 1:
        named = [r for r in named if r.resolution_kind == "special"]
    if len(named) == 1:
        return named[0], len(specials)
    if not named and only_special_will_do and len(specials) == 1:
        return specials[0], 1
    return None, len(specials)


async def _mgt14_row(
    db: AsyncSession, event: SecretarialCapitalEvent, item: SecretarialAgendaItem
) -> SecretarialComplianceItem | None:
    """The MGT-14 calendar row signed minutes raised for the item: its rule code ends in the item's id
    (``events.event_code``)."""
    return await db.scalar(
        select(SecretarialComplianceItem)
        .where(
            SecretarialComplianceItem.entity_id == event.entity_id,
            SecretarialComplianceItem.rule_code.like(f"MGT-14:%-{item.id.hex[:8]}"),
        )
        .limit(1)
    )


def _mgt14_note(
    event: SecretarialCapitalEvent,
    resolved_on: date | None,
    *,
    item: SecretarialAgendaItem | None,
    row: SecretarialComplianceItem | None,
    specials: int,
) -> tuple[date | None, str]:
    """MGT-14's due date and note. With no held general meeting there is no date to count from, and a
    date counted from the allotment instead would be later than the real deadline, so none is given."""
    basis = _SPECIAL_RESOLUTION_EVENTS.get(event.event_type or "", "")
    if resolved_on is None:
        due = None
        note = (
            f"Prepared from {event.title}. Due within {_MGT14_DAYS} days of the special resolution "
            f"({basis}; s.117(1)), but "
            + (
                "the linked general meeting is not marked held yet: the due date is set when its "
                "minutes are signed."
                if event.general_meeting_id
                else "no held general meeting is linked to this event: link the meeting that passed "
                "the resolution, and enter the due date here."
            )
        )
    else:
        due = resolved_on + timedelta(days=_MGT14_DAYS)
        note = (
            f"Prepared from {event.title}. Due within {_MGT14_DAYS} days of the special resolution "
            f"({basis}) passed on {resolved_on.isoformat()} (s.117(1))."
        )
    if item is not None:
        what = f"item {item.seq} ({item.title[:80]})"
        note += (
            f" Linked to the calendar row the signed minutes raised for {what}: filing this closes it."
            if row is not None
            else f" The resolution is {what}; signing the minutes links this to the calendar row they raise for it."
        )
    elif specials > 1:
        note += (
            f" The meeting passed {specials} special resolutions and none reads as this event's, so this "
            "is not linked to a calendar row: when it is filed, mark the row for its resolution filed too."
        )
    return due, note


async def _prepare_mgt14(
    db: AsyncSession, user: CurrentUser, event: SecretarialCapitalEvent, *, at_allotment: bool
) -> bool:
    """Prepare MGT-14 for the special resolution the event rests on, or bring the one already prepared up
    to date: link it to the calendar row the signed minutes raised, and give it the due date it lacked.

    Until the resolution has been passed (its general meeting held) nothing is prepared, except at
    allotment (``at_allotment``), the last chance for an issue: there it is prepared without a due date.
    Never a second MGT-14 for one resolution: not when another filing is already linked to its calendar
    row or the row is settled, and not when another event of the same kind on the same meeting prepared
    one. Returns whether one was prepared."""
    from app.services.secretarial import filings as filings_service
    from app.services.secretarial.resolution_library import PRIVATE_CLASSES

    if event.event_type not in _SPECIAL_RESOLUTION_EVENTS:
        return False
    if event.event_type in ("esop_grant", "buyback") and not event.general_meeting_id:
        return False
    entity = await db.get(SecretarialEntity, event.entity_id)
    private_scheme = (
        event.event_type == "esop_grant" and entity is not None and entity.entity_class in PRIVATE_CLASSES
    )
    item, specials = await _resolution_item(db, event, only_special_will_do=not private_scheme)
    if private_scheme and (item is None or item.resolution_kind != "special"):
        return False
    row = await _mgt14_row(db, event, item) if item is not None else None
    resolved_on = await _special_resolution_on(db, event)

    async def linked_elsewhere(exclude: uuid.UUID | None) -> bool:
        stmt = select(SecretarialFiling.id).where(
            SecretarialFiling.compliance_item_id == row.id, SecretarialFiling.form_code == "MGT-14"
        )
        if exclude is not None:
            stmt = stmt.where(SecretarialFiling.id != exclude)
        return await db.scalar(stmt.limit(1)) is not None

    filing = await db.scalar(
        select(SecretarialFiling).where(
            SecretarialFiling.entity_id == event.entity_id,
            SecretarialFiling.form_code == "MGT-14",
            SecretarialFiling.capital_event_id == event.id,
        )
    )
    if filing is not None:
        link = row is not None and filing.compliance_item_id is None and not await linked_elsewhere(filing.id)
        dated = filing.due_on is None and resolved_on is not None
        if link or dated:
            if link:
                filing.compliance_item_id = row.id
            due, filing.notes = _mgt14_note(event, resolved_on, item=item, row=row, specials=specials)
            if dated:
                filing.due_on = due
                filing.fy = current_fy(resolved_on)
            filing.modified_by = user.id
            await db.flush()
        return False

    if resolved_on is None and not at_allotment:
        return False  # not passed yet: signing the minutes, or the allotment, prepares it
    if row is not None:
        if row.status in _ROW_SETTLED or await linked_elsewhere(None):
            return False
    elif event.general_meeting_id:
        sibling = await db.scalar(
            select(SecretarialFiling.id)
            .join(SecretarialCapitalEvent, SecretarialCapitalEvent.id == SecretarialFiling.capital_event_id)
            .where(
                SecretarialFiling.entity_id == event.entity_id,
                SecretarialFiling.form_code == "MGT-14",
                SecretarialCapitalEvent.general_meeting_id == event.general_meeting_id,
                SecretarialCapitalEvent.event_type == event.event_type,
                SecretarialCapitalEvent.id != event.id,
            )
            .limit(1)
        )
        if sibling is not None:
            return False

    due, note = _mgt14_note(event, resolved_on, item=item, row=row, specials=specials)
    await filings_service.record(
        db,
        user,
        entity_id=event.entity_id,
        form_code="MGT-14",
        compliance_item_id=row.id if row is not None else None,
        fy=current_fy(resolved_on or date.today()),
        status="prepared",
        due_on=due,
        capital_event_id=event.id,
        meeting_id=event.general_meeting_id or event.board_meeting_id,
        circular_id=event.circular_id,
        notes=note,
        commit=False,
    )
    return True


async def link_mgt14_to_minutes(db: AsyncSession, user: CurrentUser, meeting: SecretarialMeeting) -> int:
    """Signing a general meeting's minutes: prepare MGT-14 for each approved capital event that rests on a
    special resolution it passed, or link the one already prepared to the calendar row the minutes have
    just raised. Called by ``events.on_minutes_signed`` once it has raised them. Returns how many were
    prepared."""
    events = (
        await db.execute(
            select(SecretarialCapitalEvent).where(
                SecretarialCapitalEvent.general_meeting_id == meeting.id,
                SecretarialCapitalEvent.status.in_(("approved", "allotted")),
                SecretarialCapitalEvent.event_type.in_(tuple(_SPECIAL_RESOLUTION_EVENTS)),
            ).order_by(SecretarialCapitalEvent.creation)
        )
    ).scalars().all()
    prepared = 0
    for event in events:
        prepared += await _prepare_mgt14(db, user, event, at_allotment=False)
    return prepared


async def _prepare_approval_filings(
    db: AsyncSession, user: CurrentUser, event: SecretarialCapitalEvent
) -> list[str]:
    """Draft the returns an approved capital event makes due. Same rules as the allotment path:
    prepared, never filed, never duplicated. MGT-14 for the special resolution behind the event comes
    from ``_prepare_mgt14``, once its general meeting has been held."""
    from app.services.secretarial import filings as filings_service

    forms = _APPROVAL_FILINGS.get(event.event_type or "", ())
    prepared: list[str] = []
    if await _prepare_mgt14(db, user, event, at_allotment=False):
        prepared.append("MGT-14")
    if not forms:
        return prepared

    meeting = event.general_meeting_id or event.board_meeting_id
    resolved_on = date.today()
    if meeting:
        row = await db.get(SecretarialMeeting, meeting)
        if row is not None and row.held_at is not None:
            resolved_on = india_time(row.held_at).date()

    for form_code in forms:
        existing = await db.scalar(
            select(SecretarialFiling.id).where(
                SecretarialFiling.entity_id == event.entity_id,
                SecretarialFiling.form_code == form_code,
                SecretarialFiling.capital_event_id == event.id,
            )
        )
        if existing is not None:
            continue
        if event.event_type == "buyback":
            due = event.offer_on or resolved_on
            note = (
                f"Prepared from {event.title}. To be filed with the Registrar before the letter of "
                f"offer is sent (due {due.isoformat()})."
            )
        else:
            due = resolved_on + timedelta(days=_SH7_DAYS)
            note = (
                f"Prepared from {event.title}. Due within {_SH7_DAYS} days of the resolution "
                f"altering authorised capital on {resolved_on.isoformat()}."
            )
        await filings_service.record(
            db,
            user,
            entity_id=event.entity_id,
            form_code=form_code,
            fy=current_fy(resolved_on),
            status="prepared",
            due_on=due,
            capital_event_id=event.id,
            meeting_id=event.general_meeting_id or event.board_meeting_id,
            circular_id=event.circular_id,
            notes=note,
            commit=False,
        )
        prepared.append(form_code)
    return prepared


# Which ROC form an allotment triggers, by event type. Data rather than a chain of
# ifs because the same fact is already asserted in the content packs
# (`compliance_meta.triggered_filings`) — this is the consumer that key never had.
# PAS-3 is the allotment return itself; SH-7 follows only where the *authorised*
# capital had to be raised to make room, which is a separate resolution and not
# something an allotment implies.
_ALLOTMENT_FILINGS: dict[str, tuple[str, ...]] = {
    "right_issue": ("PAS-3",),
    "private_placement": ("PAS-3",),
    # On the s.42(8) clock: see _PAS3_FIFTEEN_DAY_EVENTS. The special resolution behind a
    # preferential allotment or a private placement is filed in MGT-14 as well, from its own
    # date: see _SPECIAL_RESOLUTION_EVENTS.
    "preferential_allotment": ("PAS-3",),
    "bonus_issue": ("PAS-3",),
    # The exercise, not the grant: s.62(1)(b) confers a right to subscribe, and no
    # shares exist until somebody takes it up.
    "esop_exercise": ("PAS-3",),
    # A buy-back is completed rather than allotted, but the same "mark it done" step starts its
    # returns: SH-11 (return of buy-back, s.68(10), thirty days from completion) and SH-15
    # (certificate of extinguishment, s.68(7)-(9), seven days from the extinguishment).
    "buyback": ("SH-11", "SH-15"),
    # Deliberately absent: "esop_grant" (a grant is not an allotment) and "dividend" (no
    # allotment at all). SH-7 follows an increase of authorised capital, which is its own
    # resolution: raise it from the calendar's "event-driven filing" action.
}

# s.39(4) and rule 12(1): the return of allotment is due within thirty days of the allotment.
_PAS3_DAYS = 30
# s.42(8), as substituted by the Companies (Amendment) Act, 2017: an allotment on private placement
# files its return of allotment "within fifteen days from the date of the allotment". A preferential
# issue must "also comply with conditions laid down in section 42" (rule 13(1) of the Companies (Share
# Capital and Debentures) Rules, 2014), so it is on the same clock. The 2015 proviso (G.S.R. 210(E))
# relaxes only rule 14(1) and the proviso to rule 14(3), for an offer to existing members.
_PAS3_PRIVATE_PLACEMENT_DAYS = 15
_PAS3_FIFTEEN_DAY_EVENTS = {
    "private_placement": "s.42(8): a private placement",
    "preferential_allotment": "s.42(8), applied to a preferential issue by rule 13(1) of the Share Capital Rules",
}
# s.64(1): notice of alteration of share capital, within thirty days of the
# resolution.
_SH7_DAYS = 30
# Per-form windows from the event; anything not listed is thirty days.
_FILING_DAYS = {"SH-7": _SH7_DAYS, "SH-11": 30, "SH-15": 7}


async def _prepare_triggered_filings(
    db: AsyncSession,
    user: CurrentUser,
    event: SecretarialCapitalEvent,
    *,
    on: date,
) -> list[str]:
    """Draft the ROC filings an allotment makes due.

    Until now `allot_event` cut the certificates and stopped, so PAS-3 had to be
    remembered and raised by hand — the single most common way a perfectly good
    allotment turns into a late-filing penalty. The content packs have always
    carried `triggered_filings`; this is the consumer that key never had.

    Prepared, not filed. Filing happens on the MCA portal with the filer's own
    credentials (plan §11) and nothing here pretends otherwise: the row lands in
    `prepared` with a due date, and stays a reminder until somebody records the SRN.

    Never duplicates: a second allotment run finds the existing draft and leaves it
    alone, because a firm that sees two PAS-3 rows for one allotment has to work out
    which is real, and that is worse than no row.
    """
    from app.services.secretarial import filings as filings_service

    forms = _ALLOTMENT_FILINGS.get(event.event_type or "", ())
    fy = current_fy(on)
    prepared: list[str] = []
    for form_code in forms:
        existing = await db.scalar(
            select(SecretarialFiling.id).where(
                SecretarialFiling.entity_id == event.entity_id,
                SecretarialFiling.form_code == form_code,
                SecretarialFiling.capital_event_id == event.id,
            )
        )
        if existing is not None:
            continue
        days = _FILING_DAYS.get(form_code, _PAS3_DAYS)
        fifteen_days = _PAS3_FIFTEEN_DAY_EVENTS.get(event.event_type) if form_code == "PAS-3" else None
        if fifteen_days:
            days = _PAS3_PRIVATE_PLACEMENT_DAYS
        await filings_service.record(
            db,
            user,
            entity_id=event.entity_id,
            form_code=form_code,
            fy=fy,
            status="prepared",
            due_on=on + timedelta(days=days),
            capital_event_id=event.id,
            # An event rests on a board resolution, a general one, or both. The
            # general meeting is the stronger authority where there is one, so it
            # is what the filing points at.
            meeting_id=event.general_meeting_id or event.board_meeting_id,
            circular_id=event.circular_id,
            notes=(
                f"Prepared automatically from {event.title}. "
                f"Due within {days} days of "
                f"{'completion' if event.event_type == 'buyback' else 'allotment'} on {on.isoformat()}"
                + (f" ({fifteen_days})." if fifteen_days else ".")
            ),
            commit=False,
        )
        prepared.append(form_code)
    # The special resolution's MGT-14, if approval did not prepare it (its general meeting was not held
    # yet, or none was linked): counted from the resolution, never from the allotment, which would put
    # the deadline after the real one. An ESOP grant is never allotted, and its exercise rests on the
    # scheme's resolution, so neither comes here.
    if event.event_type in _SPECIAL_RESOLUTION_EVENTS and await _prepare_mgt14(db, user, event, at_allotment=True):
        prepared.append("MGT-14")
    return prepared


async def allot_event(
    db: AsyncSession,
    user: CurrentUser,
    event_id: uuid.UUID,
    *,
    allotted_on: date,
    shares_allotted: Decimal | None = None,
    issue_certificates: bool = True,
    not_on_register: list[str] | None = None,
) -> tuple[SecretarialCapitalEvent, list[SecretarialShareCertificate]]:
    """Allot the shares and issue a certificate to each allottee.

    The register of members moves with it (``_shift_allotted_holdings``). Pass a list as
    ``not_on_register`` to be told which allottees have no member to move: their shares are on a
    certificate but nobody holds them on the register until someone enters them.

    The allottee list on the event is the offer as made; the certificates are the shares
    as issued. Issuing them here rather than by hand afterwards is the point — an
    allotment whose certificates were never cut is the most common gap in a real minute
    book, and this makes it impossible to reach that state by forgetting.
    """
    assert user.company_id is not None
    event = await get_event(db, event_id, user.company_id)
    if event.event_type == "esop_grant":
        # A grant confers a right to subscribe; no shares exist until somebody takes
        # it up. Allotting it would cut certificates for options and raise a PAS-3
        # the Act does not ask for at this point.
        raise ValidationError(
            "A grant is not an allotment — options become shares when they are "
            "exercised. Use Exercise on the grant.",
            field="event_type",
        )
    if event.event_type == "capital_increase":
        raise ValidationError(
            "An increase of authorised capital issues no shares, so there is nothing to allot. "
            "Approving it is the end of the event; SH-7 is prepared at approval.",
            field="event_type",
        )
    if "allotted" not in _EVENT_NEXT.get(event.status, ()):
        raise ValidationError(
            f"An event that is {event.status} cannot be allotted — approve it first"
        )

    certificates: list[SecretarialShareCertificate] = []
    allottees = event.allottees or []

    # Rule 9A(1)(a) / 9B(1)(a): once in force the company issues securities only in demat. The
    # shares are credited to each allottee's demat account (s.56(4) proviso: the depository is told
    # of the allotment at once), so no certificate is cut, and the register of members is the only
    # place they show here. An allottee who is not on it would leave shares held by nobody.
    in_demat = event.event_type != "dividend" and await _demat_in_force(
        db, user, event.entity_id, allotted_on
    )
    if in_demat:
        if not allottees:
            raise ValidationError(
                "No allottees on this event. Under Rule 9A/9B the shares are credited to each "
                "allottee's demat account, so name them (from the register of members) before allotting."
            )
        missing = []
        for allottee in allottees:
            if Decimal(str(allottee.get("shares") or 0)) <= 0:
                continue
            member = (
                await db.get(SecretarialMember, uuid.UUID(str(allottee["member_id"])))
                if allottee.get("member_id")
                else None
            )
            if member is None or member.entity_id != event.entity_id:
                missing.append(str(allottee.get("name") or "an allottee with no name"))
        if missing:
            raise ValidationError(
                "Rule 9A/9B is in force, so the shares are issued only in demat and no certificate is cut: "
                "they show only on the register of members. Add "
                + ", ".join(missing)
                + " under Members, with their demat account, and name them on the allotment first.",
                field="allottees",
            )

    # A buy-back takes shares in; cutting a certificate to each seller would have created them.
    if issue_certificates and not in_demat and event.event_type not in ("dividend", "buyback"):
        if not allottees:
            raise ValidationError(
                "No allottees on this event. Add them before allotting, or allot without "
                "issuing certificates."
            )
        for allottee in allottees:
            shares = Decimal(str(allottee.get("shares") or 0))
            if shares <= 0:
                continue
            certificate = await issue_certificate(
                db,
                user,
                entity_id=event.entity_id,
                no_of_shares=shares,
                share_class=event.share_class or "Equity",
                member_id=(
                    uuid.UUID(str(allottee["member_id"])) if allottee.get("member_id") else None
                ),
                holder_name=allottee.get("name"),
                face_value=event.face_value,
                amount_paid_up=(
                    Decimal(str(allottee.get("amount"))) if allottee.get("amount") else None
                ),
                issue_type="original",
                issued_on=allotted_on,
                capital_event_id=event.id,
                notes=f"Allotted under {event.title}",
            )
            certificates.append(certificate)

    total = shares_allotted or sum(
        (Decimal(str(a.get("shares") or 0)) for a in allottees), Decimal(0)
    )
    event.shares_allotted = total or None
    event.allotted_on = allotted_on
    event.status = "allotted"
    if event.paid_up_before is not None and total and event.face_value:
        # A buy-back extinguishes the shares it takes in (s.68(7)), so paid-up capital falls.
        sign = -1 if event.event_type == "buyback" else 1
        event.paid_up_after = Decimal(event.paid_up_before) + sign * total * Decimal(event.face_value)
    event.modified_by = user.id
    await db.flush()

    off_register: list[str] = []
    if event.event_type != "dividend":
        off_register = await _shift_allotted_holdings(db, event, in_demat=in_demat)
    if not_on_register is not None:
        not_on_register.extend(off_register)

    prepared = await _prepare_triggered_filings(db, user, event, on=allotted_on)

    await log_audit(
        db,
        doctype=EVENT_DOCTYPE,
        document_id=event.id,
        action="allot",
        user_id=user.id,
        company_id=user.company_id,
        data_after={
            "allotted_on": str(allotted_on),
            "shares_allotted": str(total),
            "certificates": [c.certificate_no for c in certificates],
            "filings_prepared": prepared,
            "not_on_register": off_register,
            "in_demat": in_demat,
        },
    )
    return event, certificates


async def exercise_options(
    db: AsyncSession,
    user: CurrentUser,
    grant_id: uuid.UUID,
    *,
    exercised_on: date,
    exercises: list[dict[str, Any]],
    issue_certificates_now: bool = True,
    not_on_register: list[str] | None = None,
) -> tuple[SecretarialCapitalEvent, SecretarialCapitalEvent, list[SecretarialShareCertificate]]:
    """Turn granted options into shares (s.62(1)(b)).

    Modelled as a **new event** pointing back at the grant rather than as a state of
    the grant, because an option scheme is exercised in tranches — different people,
    different years, different prices — so one grant gives rise to many allotments,
    and a grant that also tried to be the allotment could only ever record the last
    one.

    The exercise event is created already approved: the authority is the special
    resolution that approved the *scheme*, which the grant carries, and asking a
    board to re-approve each employee's exercise is not what the Act requires. It is
    then allotted through the ordinary path, so certificates are cut and PAS-3 falls
    due here — which is the point. A grant confers a right to subscribe; no shares
    exist until somebody takes it up.

    Returns (the grant, the exercise event, the certificates issued).
    """
    assert user.company_id is not None
    grant = await get_event(db, grant_id, user.company_id)
    if grant.event_type != "esop_grant":
        raise ValidationError(
            f"'{grant.title}' is a {grant.event_type} event, not an ESOP grant — only "
            "options can be exercised.",
            field="grant_id",
        )
    if grant.status not in ("approved", "allotted"):
        raise ValidationError(
            f"The scheme is still {grant.status}. Options cannot be exercised under a "
            "grant the board has not approved."
        )
    if not exercises:
        raise ValidationError("Say who is exercising and for how many shares", field="exercises")

    taken = sum(Decimal(str(e.get("shares") or 0)) for e in exercises)
    if taken <= 0:
        raise ValidationError("An exercise has to be for at least one share", field="exercises")

    # Options already taken up under this grant, so a scheme cannot be over-exercised.
    already = (
        await db.execute(
            select(func.coalesce(func.sum(SecretarialCapitalEvent.shares_allotted), 0)).where(
                SecretarialCapitalEvent.parent_event_id == grant.id,
                SecretarialCapitalEvent.event_type == "esop_exercise",
                SecretarialCapitalEvent.status == "allotted",
            )
        )
    ).scalar_one()
    granted = Decimal(grant.shares_offered or 0)
    if granted and Decimal(already) + taken > granted:
        raise ValidationError(
            f"{grant.title} granted {granted} options and {already} have already been "
            f"exercised; this exercise of {taken} would take it to "
            f"{Decimal(already) + taken}."
        )

    exercise = SecretarialCapitalEvent(
        company_id=user.company_id,
        entity_id=grant.entity_id,
        parent_event_id=grant.id,
        event_type="esop_exercise",
        title=f"Exercise of options under {grant.title}",
        fy=current_fy(exercised_on),
        share_class=grant.share_class,
        shares_offered=taken,
        face_value=grant.face_value,
        # The exercise price is the grant's; that is what an option *is*.
        price_per_share=grant.price_per_share,
        premium_per_share=grant.premium_per_share,
        board_meeting_id=grant.board_meeting_id,
        general_meeting_id=grant.general_meeting_id,
        circular_id=grant.circular_id,
        paid_up_before=grant.paid_up_after or grant.paid_up_before,
        allottees=exercises,
        status="approved",
        owner=user.id,
        modified_by=user.id,
    )
    db.add(exercise)
    await db.flush()

    await log_audit(
        db,
        doctype=EVENT_DOCTYPE,
        document_id=exercise.id,
        action="INSERT",
        user_id=user.id,
        company_id=user.company_id,
        data_after={
            "grant": grant.title,
            "shares": str(taken),
            "exercised_on": str(exercised_on),
        },
    )

    exercise, certificates = await allot_event(
        db,
        user,
        exercise.id,
        allotted_on=exercised_on,
        shares_allotted=taken,
        issue_certificates=issue_certificates_now,
        not_on_register=not_on_register,
    )
    return grant, exercise, certificates


async def cancel_event(
    db: AsyncSession, user: CurrentUser, event_id: uuid.UUID, *, reason: str | None = None
) -> SecretarialCapitalEvent:
    assert user.company_id is not None
    event = await get_event(db, event_id, user.company_id)
    if "cancelled" not in _EVENT_NEXT.get(event.status, ()):
        raise ValidationError(
            f"An event that is {event.status} cannot be cancelled — shares have already moved"
        )
    event.status = "cancelled"
    event.notes = "\n".join(filter(None, [event.notes, f"Cancelled: {reason}" if reason else None]))
    event.modified_by = user.id
    await db.flush()
    return event


async def list_events(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    entity_id: uuid.UUID | None = None,
    event_type: str | None = None,
    status: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[SecretarialCapitalEvent], int]:
    stmt = select(SecretarialCapitalEvent).where(SecretarialCapitalEvent.company_id == company_id)
    if entity_id:
        stmt = stmt.where(SecretarialCapitalEvent.entity_id == entity_id)
    # Plan §8.1: a delegated user sees only the entities their grant named.
    stmt = await scope_entities(db, stmt, SecretarialCapitalEvent.entity_id, company_id)
    if event_type:
        stmt = stmt.where(SecretarialCapitalEvent.event_type == event_type)
    if status:
        stmt = stmt.where(SecretarialCapitalEvent.status == status)
    stmt = stmt.order_by(SecretarialCapitalEvent.creation.desc())
    return await paginate(db, stmt, page, page_size)


# --- Cap table --------------------------------------------------------------------


async def cap_table(
    db: AsyncSession, entity: SecretarialEntity, *, share_class: str | None = None
) -> dict[str, Any]:
    """Who holds what, built from the live certificates — and honest about the source.

    Where the books are here, the accounts ledger is authoritative and the certificates
    should agree with it; a disagreement is reported rather than silently reconciled,
    because a register that quietly matches itself to the ledger hides the very error
    worth knowing about.

    Once any shares are held in demat the certificates cannot be the record: demat shares have
    none (s.45 proviso), and an allotment or transfer in demat cuts none. The table is then built
    from the register of members (``_cap_table_from_members``).
    """
    stmt = select(SecretarialShareCertificate).where(
        SecretarialShareCertificate.entity_id == entity.id,
        SecretarialShareCertificate.status == "issued",
    )
    if share_class:
        stmt = stmt.where(SecretarialShareCertificate.share_class == share_class)
    certificates = list((await db.execute(stmt.order_by(SecretarialShareCertificate.distinctive_from))).scalars())

    current = list(
        (
            await db.execute(
                select(SecretarialMember).where(
                    SecretarialMember.entity_id == entity.id,
                    SecretarialMember.ceased_on.is_(None),
                )
            )
        ).scalars()
    )
    if share_class:
        current = [m for m in current if (m.share_class or "Equity") == share_class]
    if any(m.demat_shares for m in current):
        return await _cap_table_from_members(db, entity, current, certificates, share_class=share_class)

    notes: list[str] = []
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    total = Decimal(0)

    for certificate in certificates:
        key = (str(certificate.member_id or certificate.holder_name), certificate.share_class)
        row = rows.setdefault(
            key,
            {
                "member_id": certificate.member_id,
                "holder_name": certificate.holder_name,
                "folio_no": certificate.folio_no,
                "share_class": certificate.share_class,
                "shares": Decimal(0),
                "certificates": 0,
                "distinctive_ranges": [],
            },
        )
        row["shares"] += Decimal(certificate.no_of_shares)
        row["certificates"] += 1
        row["distinctive_ranges"].append(
            f"{certificate.distinctive_from}–{certificate.distinctive_to}"
        )
        total += Decimal(certificate.no_of_shares)

    source = "register" if certificates else "opening"

    if not certificates:
        # Nothing issued yet: fall back to the Phase-1 declared holdings so the screen is
        # not blank for an entity whose register was set up but never certificated.
        members = list(
            (
                await db.execute(
                    select(SecretarialMember).where(
                        SecretarialMember.entity_id == entity.id,
                        SecretarialMember.ceased_on.is_(None),
                    )
                )
            ).scalars()
        )
        for member in members:
            if not member.shares_held:
                continue
            rows[(str(member.id), member.share_class or "Equity")] = {
                "member_id": member.id,
                "holder_name": member.member_name,
                "folio_no": member.folio_no,
                "share_class": member.share_class or "Equity",
                "shares": Decimal(member.shares_held),
                "certificates": 0,
                "distinctive_ranges": [],
            }
            total += Decimal(member.shares_held)
        if rows:
            notes.append(
                "No share certificates have been issued, so these are the declared "
                "opening holdings from the register of members."
            )

    if entity.linked_company_id and certificates:
        source = "ledger"
        notes.append(
            "Holdings are backed by the share ledger in this company's books; the "
            "certificates below are the statutory record of the same shares."
        )

    out_rows = []
    for row in rows.values():
        row["pct"] = (row["shares"] / total * 100).quantize(Decimal("0.01")) if total else None
        out_rows.append(row)
    out_rows.sort(key=lambda r: r["shares"], reverse=True)

    return {
        "entity_id": entity.id,
        "source": source,
        "total_shares": total,
        "rows": out_rows,
        "unissued_from": await peek_distinctive(
            db, entity_id=entity.id, share_class=share_class or "Equity"
        ),
        "notes": notes,
    }


async def _cap_table_from_members(
    db: AsyncSession,
    entity: SecretarialEntity,
    members: list[SecretarialMember],
    certificates: list[SecretarialShareCertificate],
    *,
    share_class: str | None,
) -> dict[str, Any]:
    """The cap table when shares are held in demat: the register of members, with the live
    certificates shown against the physical part of each holding.

    A certificate still live for shares the register shows in demat is the same shares counted
    twice, so it is named in the notes rather than added in. A certificate held by someone not on
    the register is a physical holding nobody else records, so it is added as its own row.
    """
    from app.services.secretarial.demat import physical

    by_member: dict[uuid.UUID, list[SecretarialShareCertificate]] = {}
    off_register: list[SecretarialShareCertificate] = []
    member_ids = {m.id for m in members}
    for certificate in certificates:
        if certificate.member_id in member_ids:
            by_member.setdefault(certificate.member_id, []).append(certificate)
        else:
            off_register.append(certificate)

    notes = [
        "Shares are held in demat, so the register of members, kept from the depository's records, is "
        "the record of who holds what. Certificates cover only shares still in physical form; a share "
        "held in a depository has no distinctive number (s.45 proviso)."
    ]
    rows: list[dict[str, Any]] = []
    total = Decimal(0)
    for member in members:
        held = Decimal(member.shares_held or 0)
        live = by_member.get(member.id, [])
        if held <= 0 and not live:
            continue
        phys = physical(member)
        on_paper = sum((Decimal(c.no_of_shares) for c in live), Decimal(0))
        if phys is not None and on_paper > phys:
            notes.append(
                f"{member.member_name}: certificates for {on_paper:,.0f} shares are still live, but only "
                f"{phys:,.0f} are held in physical form. If they were dematerialised, mark them "
                "Dematerialised under Certificates."
            )
        rows.append({
            "member_id": member.id,
            "holder_name": member.member_name,
            "folio_no": member.folio_no,
            "share_class": member.share_class or "Equity",
            "shares": held,
            "certificates": len(live),
            "distinctive_ranges": [f"{c.distinctive_from}–{c.distinctive_to}" for c in live],
            "demat_shares": member.demat_shares,
            "physical_shares": phys,
        })
        total += held
    for certificate in off_register:
        rows.append({
            "member_id": None,
            "holder_name": certificate.holder_name,
            "folio_no": certificate.folio_no,
            "share_class": certificate.share_class,
            "shares": Decimal(certificate.no_of_shares),
            "certificates": 1,
            "distinctive_ranges": [f"{certificate.distinctive_from}–{certificate.distinctive_to}"],
            "demat_shares": None,
            "physical_shares": Decimal(certificate.no_of_shares),
        })
        total += Decimal(certificate.no_of_shares)
    if off_register:
        notes.append(
            "Held on a certificate by someone not on the register of members: "
            + ", ".join(sorted({c.holder_name for c in off_register}))
            + ". Add them under Members."
        )
    if entity.linked_company_id:
        notes.append("This company's books keep a share ledger too; it should agree with the register of members.")

    for row in rows:
        row["pct"] = (row["shares"] / total * 100).quantize(Decimal("0.01")) if total else None
    rows.sort(key=lambda r: r["shares"], reverse=True)
    return {
        "entity_id": entity.id,
        "source": "members",
        "total_shares": total,
        "rows": rows,
        "unissued_from": await peek_distinctive(db, entity_id=entity.id, share_class=share_class or "Equity"),
        "notes": notes,
    }


async def position_as_on(db: AsyncSession, entity: SecretarialEntity, fy: str) -> dict[str, Any]:
    """Shares in issue at the close of a financial year, and what moved during it.

    This is what MGT-7 reports. The register shows *today's* position, so the year-end figure
    is worked back from it by taking off allotments made after the year closed. Events that
    cannot be reversed that way (a buy-back or a share split after the year end) are listed as
    warnings instead of being quietly ignored: a closing figure that looks exact and is not is
    worse than one that says it is approximate.
    """
    from app.services.secretarial.common import fy_period

    start, end = fy_period(fy, entity.fy_end_mmdd)
    today = await cap_table(db, entity)
    total_now = Decimal(today["total_shares"] or 0)

    events = list(
        (
            await db.execute(
                select(SecretarialCapitalEvent).where(
                    SecretarialCapitalEvent.entity_id == entity.id,
                    SecretarialCapitalEvent.status == "allotted",
                )
            )
        ).scalars()
    )

    def allotted_on(e: SecretarialCapitalEvent) -> date | None:
        return e.allotted_on

    after = [e for e in events if allotted_on(e) and allotted_on(e) > end and e.event_type != "buyback"]
    during = [e for e in events if allotted_on(e) and start <= allotted_on(e) <= end]
    allotted_after = sum((Decimal(e.shares_allotted or 0) for e in after), Decimal(0))
    allotted_during = sum(
        (Decimal(e.shares_allotted or 0) for e in during if e.event_type != "buyback"), Decimal(0)
    )
    bought_back_during = sum(
        (Decimal(e.shares_allotted or 0) for e in during if e.event_type == "buyback"), Decimal(0)
    )

    warnings: list[str] = []
    if any(e.event_type == "buyback" and allotted_on(e) and allotted_on(e) > end for e in events):
        warnings.append("A buy-back was completed after the year end; its shares are not added back, so the closing figure may be low.")
    if today["source"] == "opening":
        warnings.append("No share certificates are issued, so this rests on the declared opening holdings.")
    today_date = date.today()
    if end >= today_date:
        warnings.append("The year has not closed; the closing figure is today's position.")

    closing = max(total_now - allotted_after, Decimal(0))
    return {
        "entity_id": entity.id,
        "fy": fy,
        "period_start": start,
        "period_end": end,
        "opening_shares": closing - allotted_during + bought_back_during,
        "allotted_in_year": allotted_during,
        "bought_back_in_year": bought_back_during,
        "closing_shares": closing,
        "events": [
            {
                "type": e.event_type,
                "title": e.title,
                "date": allotted_on(e),
                "shares": e.shares_allotted,
            }
            for e in sorted(during, key=lambda e: allotted_on(e) or start)
        ],
        "source": today["source"],
        "warnings": warnings,
    }
