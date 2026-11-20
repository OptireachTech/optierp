"""The onboarding & testing checklist for one practice client.

The items are **data** (``ITEMS``): which services they apply to, where "Go" leads, and
either a probe (checked against the client's records, so it turns green by itself) or
nothing (the tester answers Pass / Fail / N/A). Only manual answers are stored.

Probes on the client's books run in a **separate session scoped to the client's company**:
RLS allows one tenant per transaction, and the firm's request session belongs to the firm.
Before opening it we check the user really holds a role in that company — the session
would otherwise just see nothing, but a clear refusal is better than a silent blank.

The manual items are the feature-validation matrix of
docs/CA_CS_CLIENT_ONBOARDING_PLAN.md §7: what to do, and what to compare against.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory, set_company_context
from app.core.security import CurrentUser
from app.models.accounts import Account
from app.models.core import Company, UserRole
from app.models.migration import MigrationImport
from app.models.practice import PracticeChecklistResult, PracticeClient, PracticeTieOut
from app.models.secretarial import SecretarialEntity
from app.models.secretarial.persons import SecretarialAppointment
from app.models.tax_config import TaxRegistration
from app.schemas.practice import ChecklistAnswerIn, ChecklistItemOut, ChecklistOut
from app.services.audit import log_audit

BOOKS = frozenset({"books", "gst", "tds", "itr"})


@dataclass(frozen=True)
class Item:
    key: str
    section: str
    title: str
    help: str
    services: frozenset[str]
    context: str = "books"  # books | secretarial | practice
    route: str | None = None
    probe: str | None = None
    constitutions: frozenset[str] | None = None  # None = any


def _i(key, section, title, help_, services, *, context="books", route=None, probe=None, constitutions=None):
    return Item(key, section, title, help_, frozenset(services), context, route, probe,
                frozenset(constitutions) if constitutions else None)


S_SETUP, S_MIG, S_BOOKS, S_GST, S_TDS, S_ITR, S_CS, S_REP = (
    "1. Setup", "2. Data migration", "3. Books", "4. GST", "5. TDS", "6. Income tax", "7. Secretarial",
    "8. Reports",
)

ITEMS: tuple[Item, ...] = (
    # --- setup
    _i("books_company", S_SETUP, "Books company created",
       "Created with the India chart of accounts, a cost centre and the current financial year.",
       BOOKS, route="/companies", probe="books_company"),
    _i("coa_ready", S_SETUP, "Chart of accounts in place",
       "Ledgers exist. Review groups against the client's old chart before importing.",
       BOOKS, route="/chart-of-accounts", probe="coa_ready"),
    _i("gstin_set", S_SETUP, "GSTIN and GST settings",
       "GSTIN on the company drives every GST return. Set registration type (Regular / Composition) "
       "and filing cadence.", {"gst"}, route="/gst-settings", probe="gstin_set"),
    _i("tax_registration", S_SETUP, "Income-tax registration",
       "PAN, TAN and assessee class. Needed before any computation.",
       {"itr"}, route="/income-tax-settings", probe="tax_registration"),
    _i("print_settings", S_SETUP, "Letterhead and print settings",
       "Logo, signatory and bank details on invoices. Print one invoice and check it.",
       {"books"}, route="/settings/print"),
    # --- migration
    _i("import_done", S_MIG, "Data imported from the old system",
       "Data Migration: upload the Tally XML or Excel export, auto-map, dry run, run. "
       "Masters, opening balances and vouchers.", BOOKS, route="/data-migration", probe="import_done"),
    _i("import_clean", S_MIG, "No failed rows in the latest import",
       "Open the import, filter to errors, fix the mapping and re-run until nothing fails.",
       BOOKS, route="/data-migration/imports", probe="import_clean"),
    _i("tie_out", S_MIG, "Trial balance ties out with the old system",
       "Upload the old system's trial balance on the Tie-out tab. Every ledger must match or have "
       "an explained difference.", BOOKS, context="practice", probe="tie_out"),
    _i("rollback_retry", S_MIG, "Rollback and re-import gives the same result",
       "Roll back one import, re-import it, and check the trial balance is identical.",
       BOOKS, route="/data-migration/imports"),
    # --- books
    _i("ledgers_sample", S_BOOKS, "Ten sampled ledgers match the old system",
       "Open the general ledger for ten ledgers; opening, every entry and closing must match the old printout.",
       {"books"}, route="/reports"),
    _i("ageing", S_BOOKS, "Debtors and creditors match party by party",
       "Accounts receivable / payable ageing against the old outstanding reports.",
       {"books"}, route="/reports"),
    _i("bank_reco", S_BOOKS, "Bank reconciliation for one month",
       "Reconcile one month against the bank statement; book balance must equal the old system's.",
       {"books"}, route="/bank-reconciliation"),
    _i("stock", S_BOOKS, "Stock quantity and value match (if the client keeps stock)",
       "Stock balance per item and warehouse at the cut-off.", {"books"}, route="/stock-balance"),
    _i("statements", S_BOOKS, "Profit & loss and balance sheet match",
       "For the migrated year, against the old system's printed statements.", {"books"}, route="/reports"),
    _i("new_entries", S_BOOKS, "New entries after the cut-off post correctly",
       "Enter one sales invoice, purchase invoice, receipt and payment; check GL and GST postings.",
       {"books"}, route="/sales-invoices/new"),
    # --- GST
    _i("gstr1", S_GST, "GSTR-1 matches the return as filed",
       "For a migrated month: B2B, B2CL, B2CS, credit notes and HSN totals against the portal.",
       {"gst"}, route="/gst-returns"),
    _i("gstr3b", S_GST, "GSTR-3B matches the return as filed",
       "Outward tax and ITC for the same month.", {"gst"}, route="/gst-returns"),
    _i("gstr2b", S_GST, "GSTR-2B reconciliation is sensible",
       "Upload the portal's 2B JSON; check matched, mismatched and missing.", {"gst"}, route="/gst-returns"),
    _i("gst_json", S_GST, "GSTR-1 JSON passes the offline tool",
       "Download the JSON and validate it in the GST offline utility.", {"gst"}, route="/gst-returns"),
    # --- TDS
    _i("tds_26q", S_TDS, "26Q matches the previous filing",
       "For a migrated quarter: deductee-wise, section-wise amounts against TRACES.",
       {"tds"}, route="/tds-returns"),
    _i("tds_16a", S_TDS, "Form 16A values match", "Spot-check two deductees.", {"tds"}, route="/tds-returns"),
    # --- income tax (companies only — pilot decision D1)
    _i("itr_computation", S_ITR, "Computation matches last year's",
       "Book profit from the migrated P&L, IT-Act depreciation and add-backs, against the client's "
       "previous computation.", {"itr"}, route="/tax", constitutions={"company"}),
    _i("itr_26as", S_ITR, "26AS / AIS reconciliation",
       "Upload 26AS/AIS and reconcile TDS credits.", {"itr"}, route="/tax", constitutions={"company"}),
    _i("itr6_json", S_ITR, "ITR-6 JSON passes schema validation",
       "Generate ITR-6 and validate it with the offline utility.", {"itr"}, route="/tax",
       constitutions={"company"}),
    # --- secretarial
    _i("cs_entity", S_CS, "Secretarial record created",
       "The client's statutory record in your practice.", {"secretarial"}, context="secretarial",
       route="/secretarial/company", probe="cs_entity"),
    _i("cs_mca", S_CS, "Company master data matches MCA21",
       "Import the MCA master-data export and compare name, CIN, capital and dates.",
       {"secretarial"}, context="secretarial", route="/secretarial/company"),
    _i("cs_directors", S_CS, "Directors and KMP recorded",
       "Import the MCA director data or add them; check DINs and appointment dates.",
       {"secretarial"}, context="secretarial", route="/secretarial/directors", probe="cs_directors"),
    _i("cs_registers", S_CS, "Registers match the client's registers",
       "Members, charges and directors' registers against the physical or Excel ones.",
       {"secretarial"}, context="secretarial", route="/secretarial/registers/members"),
    _i("cs_calendar", S_CS, "Compliance calendar is complete",
       "Every annual filing for the year, with correct due dates.", {"secretarial"},
       context="secretarial", route="/secretarial/compliance"),
    _i("cs_meeting", S_CS, "One board meeting end to end",
       "Notice, agenda, attendance, minutes signed, certified true copy.", {"secretarial"},
       context="secretarial", route="/secretarial/meetings"),
    _i("cs_transfer", S_CS, "One share transfer updates the registers",
       "SH-4 transfer → register of members and cap table.", {"secretarial"}, context="secretarial",
       route="/secretarial/capital"),
    _i("cs_portal", S_CS, "Client portal works for the client",
       "Invite the client; they sign in, see documents and consent to a circular resolution.",
       {"secretarial"}, context="secretarial", route="/secretarial/client-access"),
    # --- reports
    _i("reports", S_REP, "Analytics reports are useful",
       "Open the owner and CA reports for this client; note anything wrong or missing.",
       {"books"}, route="/analytics-reports"),
)
ITEM_BY_KEY = {item.key: item for item in ITEMS}


def applicable_items(client: PracticeClient) -> list[Item]:
    services = set(client.services or [])
    return [
        item for item in ITEMS
        if item.services & services and (item.constitutions is None or client.constitution in item.constitutions)
    ]


# --- probes ------------------------------------------------------------------------

ProbeResult = tuple[bool, str | None]  # (done, detail)


@dataclass
class _Ctx:
    client: PracticeClient
    firm_db: AsyncSession
    books_db: AsyncSession | None
    entity_db: AsyncSession | None = None
    cache: dict[str, object] = field(default_factory=dict)


async def _books_company(ctx: _Ctx) -> ProbeResult:
    return (ctx.client.books_company_id is not None, None)


async def _coa_ready(ctx: _Ctx) -> ProbeResult:
    if ctx.books_db is None:
        return (False, None)
    n = await ctx.books_db.scalar(
        select(func.count()).select_from(Account).where(
            Account.company_id == ctx.client.books_company_id, Account.is_group.is_(False)
        )
    )
    return (bool(n), f"{n} ledgers")


async def _latest_import(ctx: _Ctx) -> MigrationImport | None:
    if "import" not in ctx.cache:
        ctx.cache["import"] = None if ctx.books_db is None else await ctx.books_db.scalar(
            select(MigrationImport)
            .where(
                MigrationImport.company_id == ctx.client.books_company_id,
                MigrationImport.status.in_(("Imported", "Partially Imported")),
            )
            .order_by(MigrationImport.modified.desc())
            .limit(1)
        )
    return ctx.cache["import"]  # type: ignore[return-value]


async def _import_done(ctx: _Ctx) -> ProbeResult:
    imp = await _latest_import(ctx)
    if imp is None:
        return (False, "No completed import yet")
    return (True, f"{imp.imported_count} records imported")


async def _import_clean(ctx: _Ctx) -> ProbeResult:
    imp = await _latest_import(ctx)
    if imp is None:
        return (False, "No completed import yet")
    if imp.error_count:
        return (False, f"{imp.error_count} rows failed in the latest import")
    return (True, "Latest import had no failures")


async def _tie_out(ctx: _Ctx) -> ProbeResult:
    latest = await ctx.firm_db.scalar(
        select(PracticeTieOut)
        .where(PracticeTieOut.practice_client_id == ctx.client.id)
        .order_by(PracticeTieOut.creation.desc())
        .limit(1)
    )
    if latest is None:
        return (False, "No tie-out run yet")
    s = latest.summary or {}
    unresolved = int(s.get("difference", 0)) + int(s.get("only_in_source", 0)) + int(s.get("only_in_optierp", 0))
    if unresolved:
        return (False, f"{unresolved} ledgers do not tie out (as of {latest.as_of_date})")
    return (True, f"All {s.get('matched', 0)} ledgers match as of {latest.as_of_date}")


async def _gstin_set(ctx: _Ctx) -> ProbeResult:
    if ctx.books_db is None:
        return (False, None)
    company = await ctx.books_db.get(Company, ctx.client.books_company_id)
    return (bool(company and company.tax_id), None)


async def _tax_registration(ctx: _Ctx) -> ProbeResult:
    if ctx.books_db is None:
        return (False, None)
    n = await ctx.books_db.scalar(
        select(func.count()).select_from(TaxRegistration).where(
            TaxRegistration.company_id == ctx.client.books_company_id
        )
    )
    return (bool(n), None)


async def _cs_entity(ctx: _Ctx) -> ProbeResult:
    if ctx.client.secretarial_entity_id is None:
        return (False, None)
    db = ctx.entity_db or ctx.firm_db
    return (await db.get(SecretarialEntity, ctx.client.secretarial_entity_id) is not None, None)


async def _cs_directors(ctx: _Ctx) -> ProbeResult:
    if ctx.client.secretarial_entity_id is None:
        return (False, None)
    n = await (ctx.entity_db or ctx.firm_db).scalar(
        select(func.count()).select_from(SecretarialAppointment).where(
            SecretarialAppointment.entity_id == ctx.client.secretarial_entity_id,
            SecretarialAppointment.ceased_on.is_(None),
        )
    )
    return (bool(n), f"{n} current appointments")


PROBES: dict[str, Callable[[_Ctx], Awaitable[ProbeResult]]] = {
    "books_company": _books_company,
    "coa_ready": _coa_ready,
    "import_done": _import_done,
    "import_clean": _import_clean,
    "tie_out": _tie_out,
    "gstin_set": _gstin_set,
    "tax_registration": _tax_registration,
    "cs_entity": _cs_entity,
    "cs_directors": _cs_directors,
}


async def user_can_open_books(db: AsyncSession, user: CurrentUser, company_id: uuid.UUID) -> bool:
    return (
        await db.scalar(
            select(UserRole.user_id).where(UserRole.user_id == user.id, UserRole.company_id == company_id).limit(1)
        )
    ) is not None


async def build_checklist(db: AsyncSession, client: PracticeClient, user: CurrentUser) -> ChecklistOut:
    items = applicable_items(client)
    answers = {
        r.item_key: r
        for r in (
            await db.scalars(
                select(PracticeChecklistResult).where(PracticeChecklistResult.practice_client_id == client.id)
            )
        ).all()
    }

    books_db: AsyncSession | None = None
    if client.books_company_id and await user_can_open_books(db, user, client.books_company_id):
        books_db = async_session_factory()
        await set_company_context(books_db, client.books_company_id)
    # A connected client's secretarial record lives in the client's tenant, not ours.
    entity_db: AsyncSession = db
    if client.relationship == "connected" and client.secretarial_entity_id and client.engagement_id:
        from app.models.secretarial import Engagement  # noqa: PLC0415

        engagement = await db.get(Engagement, client.engagement_id)
        if engagement is not None and await user_can_open_books(db, user, engagement.client_company_id):
            entity_db = async_session_factory()
            await set_company_context(entity_db, engagement.client_company_id)
    try:
        ctx = _Ctx(client=client, firm_db=db, books_db=books_db, entity_db=entity_db)
        out: list[ChecklistItemOut] = []
        done = 0
        for item in items:
            answer = answers.get(item.key)
            if item.probe:
                try:
                    ok, detail = await PROBES[item.probe](ctx)
                except Exception:  # noqa: BLE001 — one broken probe must not hide the checklist
                    ok, detail = False, "Could not check automatically"
                status = "done" if ok else "todo"
                done += ok
            else:
                status = answer.status if answer else "pending"
                done += status in ("pass", "na")
                detail = None
            out.append(
                ChecklistItemOut(
                    key=item.key, section=item.section, title=item.title, help=item.help,
                    route=item.route, context=item.context, automatic=bool(item.probe),
                    status=status, note=answer.note if answer else None, detail=detail,
                )
            )
    finally:
        if books_db is not None:
            await books_db.close()
        if entity_db is not db:
            await entity_db.close()

    if (client.progress_done, client.progress_total) != (done, len(items)):
        client.progress_done, client.progress_total = done, len(items)
        await db.commit()
    return ChecklistOut(client_id=client.id, done=done, total=len(items), items=out)


async def answer(
    db: AsyncSession, client: PracticeClient, key: str, payload: ChecklistAnswerIn, user: CurrentUser
) -> None:
    from app.core.exceptions import NotFoundError, ValidationError  # noqa: PLC0415

    item = ITEM_BY_KEY.get(key)
    if item is None or item not in applicable_items(client):
        raise NotFoundError("Checklist item not found for this client")
    if item.probe:
        raise ValidationError("This item is checked automatically")
    row = await db.scalar(
        select(PracticeChecklistResult).where(
            PracticeChecklistResult.practice_client_id == client.id, PracticeChecklistResult.item_key == key
        )
    )
    if payload.status is None:
        if row is not None:
            await db.delete(row)
    else:
        if row is None:
            row = PracticeChecklistResult(
                company_id=client.company_id, practice_client_id=client.id, item_key=key,
                status=payload.status, owner=user.id,
            )
            db.add(row)
        row.status = payload.status
        row.note = payload.note
        row.modified_by = user.id
    await db.flush()
    await log_audit(
        db, doctype="Practice Checklist", document_id=client.id, action="UPDATE", user_id=user.id,
        company_id=client.company_id, data_after={"item": key, "status": payload.status, "note": payload.note},
    )
    await db.commit()
