"""Demat: whether a company must hold its securities in dematerialised form, and whether it does.

Companies (Prospectus and Allotment of Securities) Rules, 2014:

* **Rule 9A** - every unlisted public company, from 2 October 2018, other than a Nidhi, a Government
  company or a wholly owned subsidiary (sub-rule (11), inserted by G.S.R. 43(E) of 22 January 2019).
* **Rule 9B** (G.S.R. 802(E) of 27 October 2023) - every private company that, on the last day of a
  financial year ending on or after 31 March 2023, is not a small company "as per audited financial
  statements" (a Government company excepted, sub-rule (6)). It has eighteen months from the end of
  that year to comply. A producer company has five years instead (proviso, G.S.R. 583(E) of 20
  September 2024). For the first year (31 March 2023) a company other than a producer company has
  until 30 June 2025 (further proviso, G.S.R. 131(E) of 12 February 2025). An OPC is a private company
  (section 3(1)(c)), so the rule reaches one that is not small. A section 8 company is never a small
  company (section 2(85), proviso), so it is under Rule 9A if public and Rule 9B if private.

Once in force: a holder must dematerialise before transferring; promoters, directors and key
managerial personnel must hold all their securities in demat before the company makes an offer,
buy-back, bonus or rights issue; a subscriber must hold their existing securities in demat before
subscribing; the company files PAS-6 every half-year within sixty days; and while it is in default
of the depository and RTA fees or the security deposit it may make no offer, buy-back, bonus or
rights issue. A listed company is under SEBI's regime instead (LODR reg. 40) and is shown as such.

Small-company status uses the dated limits in ``compliance.small_company_limits``. A year whose
figures are missing is *cannot tell*, never an exemption. Where this module reads beyond the rules'
words it says so: when a private company's first PAS-6 is due (MCA has not said; see
``pas6_verdict``).
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.security import CurrentUser
from app.models.secretarial import (
    SecretarialAppointment,
    SecretarialEntity,
    SecretarialMember,
)
from app.schemas.secretarial import DematSetup
from app.services.audit import log_audit
from app.services.secretarial import financial_facts as facts_service
from app.services.secretarial.common import add_months, current_fy, fy_label, fy_period, get_entity, parse_fy

RULE_9A_FROM = date(2018, 10, 2)
RULE_9B_FIRST_YEAR_END = date(2023, 3, 31)
# 18 months from 31 March 2023 was 30 September 2024; extended to 30 June 2025 for every private company
# other than a producer company (G.S.R. 131(E)).
RULE_9B_FIRST_DEADLINE = date(2025, 6, 30)
RULE_9B_MONTHS = 18
PRODUCER_MONTHS = 60  # "within a period of five years of closure of such financial year" (G.S.R. 583(E))
RULES = "Companies (Prospectus and Allotment of Securities) Rules, 2014"

# Capital events that are an "offer" for the insiders-in-demat test.
OFFER_EVENTS = ("right_issue", "private_placement", "preferential_allotment", "bonus_issue", "buyback")

_PRIVATE_LIKE = ("private", "opc", "producer")


def setup_of(entity: SecretarialEntity) -> DematSetup:
    return DematSetup.model_validate(entity.demat or {})


def _result(regime: str, status: str, reasons: list[str], *, comply_by: date | None = None,
            caught_by_year_end: date | None = None, citation: str | None = None) -> dict[str, Any]:
    return {
        "regime": regime,
        "status": status,
        "comply_by": comply_by,
        "caught_by_year_end": caught_by_year_end,
        "reasons": reasons,
        "citation": citation,
    }


async def scope(
    db: AsyncSession, entity: SecretarialEntity, *, up_to: date | None = None, on: date | None = None
) -> dict[str, Any]:
    """Is the entity bound to hold its securities in demat, and from when?

    ``status``: ``in_force`` (the compliance date has passed by ``on``), ``upcoming`` (caught, date
    not yet reached), ``not_in_scope``, ``not_applicable`` (an LLP, a government company) or
    ``cannot_tell``. Year ends are read up to ``up_to`` (default: the last closed year at ``on``)."""
    from app.services.secretarial.compliance import _in_group, _small_company, prior_year_facts

    on = on or date.today()
    setup = setup_of(entity)
    if entity.kind != "company":
        return _result("none", "not_applicable", ["an LLP has no share capital to dematerialise"])
    if entity.is_listed:
        return _result(
            "listed", "in_force",
            ["a listed company: transfers only in demat under SEBI (LODR) Regulations, 2015, reg. 40"],
            citation="SEBI (LODR) Regulations, 2015 reg. 40",
        )
    if setup.government_company:
        return _result("none", "not_applicable", ["a government company, outside Rules 9A and 9B"])

    cls = entity.entity_class
    if cls == "nidhi":
        return _result(
            "none", "not_applicable", ["a Nidhi is outside Rule 9A (sub-rule (11)(a))"],
            citation=f"{RULES} r.9A(11)",
        )
    if cls == "public":
        if setup.wholly_owned_subsidiary:
            return _result(
                "none", "not_applicable",
                ["an unlisted public company that is a wholly owned subsidiary is outside Rule 9A (sub-rule (11)(c))"],
                citation=f"{RULES} r.9A(11)",
            )
        reasons = ["an unlisted public company: Rule 9A has applied since 2 October 2018"]
        status = "in_force" if on >= RULE_9A_FROM else "upcoming"
        return _result("rule_9a", status, reasons, comply_by=RULE_9A_FROM, citation=f"{RULES} r.9A")
    if cls == "section8":
        return _result(
            "unknown", "cannot_tell",
            ["a section 8 company is never a small company (section 2(85), proviso): it is under Rule 9A "
             "if it is public and Rule 9B if it is private; the module does not record which"],
        )
    if cls not in _PRIVATE_LIKE:
        return _result("none", "cannot_tell", [f"class '{cls}' is not one the module can place"])

    # Rule 9B: the first year end on or after 31 March 2023 at which it is not a small company.
    citation = f"{RULES} r.9B"
    producer = cls == "producer"
    months = PRODUCER_MONTHS if producer else RULE_9B_MONTHS
    caveat = (
        ["a producer company has five years from that year end (r.9B(2), proviso)"] if producer else []
    ) + (
        ["Rule 9B has no exception for a wholly owned subsidiary"] if setup.wholly_owned_subsidiary else []
    )
    if up_to is None:
        start, _ = fy_period(current_fy(on, entity.fy_end_mmdd), entity.fy_end_mmdd)
        up_to = start - timedelta(days=1)
    fy = current_fy(RULE_9B_FIRST_YEAR_END, entity.fy_end_mmdd)
    missing: list[str] = []
    while True:
        period_start, period_end = fy_period(fy, entity.fy_end_mmdd)
        if period_end > up_to:
            break
        if period_end >= RULE_9B_FIRST_YEAR_END and not (
            entity.incorporated_on and entity.incorporated_on > period_end
        ):
            facts = await facts_service.get_facts(db, entity, fy)
            prev_facts, first_year = await prior_year_facts(db, entity, fy)
            in_group = await _in_group(db, entity, period_start, period_end)
            small, note = _small_company(
                facts or {}, in_group, period_end, prev_facts=prev_facts, first_year=first_year
            )
            if small is False:
                comply_by = (
                    RULE_9B_FIRST_DEADLINE
                    if period_end == RULE_9B_FIRST_YEAR_END and not producer
                    else add_months(period_end, months)
                )
                reasons = [f"not a small company on {period_end:%d %B %Y}: {note}", *caveat]
                if missing:
                    reasons.append(
                        "not entered: " + "; ".join(missing) + ". An earlier year end may have "
                        "started the clock sooner"
                    )
                return _result(
                    "rule_9b", "in_force" if on > comply_by else "upcoming", reasons,
                    comply_by=comply_by, caught_by_year_end=period_end, citation=citation,
                )
            if small is None:
                # Name the figure that is missing, not the year being tested: the turnover test reads
                # the preceding year (s.2(85)(ii)), so "FY 2022-23" sent a CS to a year already entered.
                gaps = []
                if (facts or {}).get("paid_up_capital") is None:
                    gaps.append(f"the paid-up capital for FY {fy}")
                if not first_year and (prev_facts or {}).get("turnover") is None:
                    gaps.append(f"the turnover for FY {fy_label(parse_fy(fy) - 1)}")
                missing.append(" and ".join(gaps) or f"FY {fy}")
        fy = current_fy(period_end + timedelta(days=1), entity.fy_end_mmdd)

    if missing:
        return _result(
            "rule_9b", "cannot_tell",
            [f"not entered: {'; '.join(missing)}. A private company that is "
             "not a small company at a year end from 31 March 2023 must move to demat within "
             + ("five years" if producer else "eighteen months"),
             *caveat],
            citation=citation,
        )
    return _result(
        "rule_9b", "not_in_scope",
        ["a small company at every year end since 31 March 2023, so Rule 9B has not reached it yet", *caveat],
        citation=citation,
    )


def physical(member: SecretarialMember) -> Decimal | None:
    """Shares held in physical form; ``None`` if the demat part has not been recorded."""
    if member.demat_shares is None:
        return None if (member.shares_held or 0) > 0 else Decimal(0)
    return max(Decimal(member.shares_held or 0) - Decimal(member.demat_shares), Decimal(0))


async def _insider_person_ids(db: AsyncSession, entity_id: uuid.UUID, on: date) -> dict[uuid.UUID, str]:
    rows = (
        await db.execute(
            select(SecretarialAppointment.person_id, SecretarialAppointment.role_type).where(
                SecretarialAppointment.entity_id == entity_id,
                SecretarialAppointment.role_type.in_(("director", "kmp")),
                SecretarialAppointment.appointed_on <= on,
                (SecretarialAppointment.ceased_on.is_(None)) | (SecretarialAppointment.ceased_on > on),
            )
        )
    ).all()
    out: dict[uuid.UUID, str] = {}
    for person_id, role in rows:
        out[person_id] = "director" if role == "director" or out.get(person_id) == "director" else "KMP"
    return out


async def holdings(db: AsyncSession, entity: SecretarialEntity, *, on: date | None = None) -> list[dict[str, Any]]:
    """Every current member with what is physical, and whether they are a promoter, director or KMP."""
    on = on or date.today()
    insiders = await _insider_person_ids(db, entity.id, on)
    members = (
        await db.execute(
            select(SecretarialMember)
            .where(SecretarialMember.entity_id == entity.id, SecretarialMember.ceased_on.is_(None))
            .order_by(SecretarialMember.folio_no)
        )
    ).scalars().all()
    out = []
    for m in members:
        roles = []
        if m.is_promoter:
            roles.append("promoter")
        if m.person_id in insiders:
            roles.append(insiders[m.person_id])
        phys = physical(m)
        out.append({
            "member_id": m.id,
            "member_name": m.member_name,
            "folio_no": m.folio_no,
            "share_class": m.share_class,
            "shares_held": m.shares_held,
            "demat_shares": m.demat_shares,
            "physical_shares": phys,
            "depository": m.depository,
            "recorded": m.demat_shares is not None,
            "insider_roles": roles,
        })
    return out


async def overview(db: AsyncSession, company_id: uuid.UUID, entity_id: uuid.UUID) -> dict[str, Any]:
    entity = await get_entity(db, entity_id, company_id)
    setup = setup_of(entity)
    result = await scope(db, entity)
    rows = await holdings(db, entity)
    classes = sorted({r["share_class"] or "Equity" for r in rows if (r["shares_held"] or 0) > 0})
    isin_classes = {i.share_class for i in setup.isins}

    gaps: list[str] = []
    bound = result["status"] in ("in_force", "upcoming")
    if bound or result["status"] == "cannot_tell":
        for cls in classes:
            if cls not in isin_classes:
                gaps.append(f"no ISIN recorded for {cls} shares")
        if not setup.rta_name:
            gaps.append("no registrar and transfer agent recorded")
        if not setup.depositories:
            gaps.append("no depository recorded")
        if setup.fees_paid_up is False:
            gaps.append("depository or RTA fees are in default: no offer, buy-back, bonus or rights issue until paid")
        if setup.security_deposit_maintained is False:
            gaps.append("the security deposit is not maintained: no offer, buy-back, bonus or rights issue until it is")
        for r in rows:
            if r["physical_shares"] is None:
                gaps.append(f"{r['member_name']} (folio {r['folio_no']}): demat holding not recorded")
            elif r["physical_shares"] > 0 and r["insider_roles"]:
                gaps.append(
                    f"{r['member_name']} ({', '.join(r['insider_roles'])}) holds {r['physical_shares']:,.0f} shares "
                    "in physical form: they must be dematerialised before any offer, buy-back, bonus or rights issue"
                )
    physical_total = sum((r["physical_shares"] or 0) for r in rows)
    total = sum((r["shares_held"] or 0) for r in rows)
    return {
        "entity_id": entity.id,
        "scope": result,
        "setup": setup.model_dump(mode="json"),
        "holders": rows,
        "shares_total": total,
        "shares_physical": physical_total,
        "holders_not_recorded": sum(1 for r in rows if r["physical_shares"] is None),
        "gaps": gaps,
    }


async def save_setup(
    db: AsyncSession, company_id: uuid.UUID, entity_id: uuid.UUID, payload: DematSetup, user: CurrentUser
) -> dict[str, Any]:
    entity = await get_entity(db, entity_id, company_id)
    before = entity.demat
    entity.demat = payload.model_dump(mode="json")
    entity.modified_by = user.id
    await db.flush()
    await log_audit(
        db, doctype="Secretarial Entity", document_id=entity.id, action="UPDATE", user_id=user.id,
        company_id=company_id, data_before={"demat": before}, data_after={"demat": entity.demat},
    )
    await db.commit()
    return await overview(db, company_id, entity_id)


async def assert_transfer_allowed(
    db: AsyncSession, entity: SecretarialEntity, *, transferor_member_id: uuid.UUID | None,
    no_of_shares: Decimal, on: date,
) -> None:
    """Rule 9A / 9B: a holder must dematerialise before transferring. Only once the rule is in force;
    a company the module cannot place is not blocked (the demat screen says why)."""
    result = await scope(db, entity, on=on)
    if result["status"] != "in_force" or result["regime"] not in ("rule_9a", "rule_9b"):
        return
    rule = "Rule 9A" if result["regime"] == "rule_9a" else "Rule 9B"
    member = await db.get(SecretarialMember, transferor_member_id) if transferor_member_id else None
    if member is None:
        raise ValidationError(
            f"{rule} is in force for this company, so shares may be transferred only once they are in "
            "demat. Pick the transferor from the register of members, with their demat holding recorded."
        )
    if member.demat_shares is None or Decimal(member.demat_shares) < Decimal(no_of_shares):
        held = "not recorded" if member.demat_shares is None else f"{Decimal(member.demat_shares):,.0f}"
        raise ValidationError(
            f"{rule} is in force for this company: {member.member_name} must have the shares dematerialised "
            f"before transferring them ({no_of_shares:,.0f} to transfer; in demat: {held}). Record the demat "
            "holding on the register of members once the depository confirms it."
        )


async def assert_certificate_allowed(db: AsyncSession, entity: SecretarialEntity, *, on: date) -> None:
    """Rule 9A(1)(a) / 9B(1)(a): once in force the company issues its securities only in dematerialised
    form, so no new share certificate. ``on`` is the certificate's issue date: one issued before the
    rule reached the company can still be recorded, which is how an existing register is set up.

    Only for a certificate issued by hand. A split or a replacement for a lost certificate covers
    shares already on paper; an allotment or transfer in demat cuts none in the first place."""
    result = await scope(db, entity, on=on)
    if result["status"] != "in_force" or result["regime"] not in ("rule_9a", "rule_9b"):
        return
    rule, sub = ("Rule 9A", "r.9A(1)(a)") if result["regime"] == "rule_9a" else ("Rule 9B", "r.9B(1)(a)")
    since = result.get("comply_by")
    when = f", whose compliance date was {since.day} {since:%B %Y}" if since else ""
    raise ValidationError(
        f"{rule} is in force for this company{when}, so it issues shares only in dematerialised form "
        f"({sub}) and no new share certificate can be issued on {on.day} {on:%B %Y}. Shares allotted are "
        "credited to the holders' demat accounts instead. To record a certificate issued before the rule "
        "applied, give its issue date. A lost or defaced certificate is replaced with Cancel & reissue.",
        field="issued_on",
    )


async def assert_offer_allowed(db: AsyncSession, entity: SecretarialEntity, event_type: str, *, on: date) -> None:
    """Before an offer, buy-back, bonus or rights issue: insiders fully in demat, fees and deposit paid."""
    if event_type not in OFFER_EVENTS:
        return
    result = await scope(db, entity, on=on)
    if result["status"] != "in_force" or result["regime"] not in ("rule_9a", "rule_9b"):
        return
    rule = "Rule 9A" if result["regime"] == "rule_9a" else "Rule 9B"
    setup = setup_of(entity)
    problems: list[str] = []
    if setup.fees_paid_up is False:
        problems.append("the depository or RTA fees are in default")
    if setup.security_deposit_maintained is False:
        problems.append("the security deposit with the depository and RTA is not maintained")
    for row in await holdings(db, entity, on=on):
        if not row["insider_roles"]:
            continue
        if row["physical_shares"] is None:
            problems.append(f"{row['member_name']} ({', '.join(row['insider_roles'])}): demat holding not recorded")
        elif row["physical_shares"] > 0:
            problems.append(
                f"{row['member_name']} ({', '.join(row['insider_roles'])}) holds "
                f"{row['physical_shares']:,.0f} shares in physical form"
            )
    if problems:
        raise ValidationError(
            f"{rule} is in force for this company, so before an offer, buy-back, bonus or rights issue: "
            + "; ".join(problems) + "."
        )


def pas6_verdict(result: dict[str, Any], half_year_end: date) -> tuple[str, list[str]] | None:
    """PAS-6 for one half-year, from ``scope`` read up to that half-year. ``None`` = no opinion."""
    from app.services.secretarial.applicability import Verdict as V

    regime, status = result["regime"], result["status"]
    if regime == "listed":
        return V.NOT_APPLICABLE, ["a listed company reconciles its share capital under SEBI's regime, not PAS-6"]
    if status == "not_applicable":
        return V.NOT_APPLICABLE, result["reasons"]
    if status == "cannot_tell":
        return V.UNKNOWN, result["reasons"]
    if status == "not_in_scope":
        return V.NOT_APPLICABLE, result["reasons"]
    comply_by = result["comply_by"]
    # Rule 9B(5) applies rule 9A(4) to (10), and with them the half-yearly PAS-6 of rule 9A(8), but says
    # nothing of the first half-year. MCA has not clarified it and commentators differ (some file from
    # the first half-year after the company was caught); the module starts from the compliance date.
    reading = (
        ["MCA has not said from which half-year a private company's first PAS-6 is due; the module starts "
         "from the half-year that ends after the compliance date - confirm"]
        if result["regime"] == "rule_9b" else []
    )
    if comply_by and half_year_end < comply_by:
        return V.NOT_APPLICABLE, [
            *result["reasons"],
            f"PAS-6 is read as due for half-years ending on or after the compliance date, {comply_by:%d %B %Y}",
            *reading,
        ]
    return V.APPLIES, [
        *result["reasons"], f"{result['citation']}: PAS-6 within sixty days of each half-year", *reading,
    ]
