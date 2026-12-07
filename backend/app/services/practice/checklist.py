"""The onboarding & testing checklist for one practice client.

The items are **data** (``ITEMS``): which services they apply to, where "Setup" leads, and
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
from app.models.accounts.invoicing import SalesInvoice
from app.models.accounts.masters import BankAccount
from app.models.buying import Supplier
from app.models.core import Company, UserRole
from app.models.migration import MigrationImport
from app.models.practice import PracticeChecklistResult, PracticeClient, PracticeTieOut
from app.models.secretarial import SecretarialEntity
from app.models.secretarial.persons import SecretarialAppointment
from app.models.selling import Customer
from app.models.stock import Item as Item_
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
    context: str = "books"  # books | secretarial | practice | details
    route: str | None = None
    probe: str | None = None
    constitutions: frozenset[str] | None = None  # None = any
    # "migrate" = only when data comes from another system, "fresh" = only for a business
    # starting fresh (source_system "none"), None = both.
    start: str | None = None
    not_for_self: bool = False  # practice-only ideas (a client portal) on a business's own list


def _i(key, section, title, help_, services, *, context="books", route=None, probe=None, constitutions=None,
       start=None, not_for_self=False):
    return Item(key, section, title, help_, frozenset(services), context, route, probe,
                frozenset(constitutions) if constitutions else None, start, not_for_self)


S_SETUP, S_MIG, S_START, S_BOOKS, S_GST, S_TDS, S_ITR, S_CS, S_REP = (
    "1. Setup", "2. Data migration", "2. Starting data", "3. Books", "4. GST", "5. TDS", "6. Income tax",
    "7. Secretarial", "8. Reports",
)
ALL = BOOKS | {"secretarial"}

ITEMS: tuple[Item, ...] = (
    # --- setup
    _i("details", S_SETUP, "Business details",
       "PAN, and the GSTIN if registered. The GSTIN decides the state, and so whether GST is "
       "charged as CGST + SGST or IGST.", ALL, context="details", probe="details"),
    _i("books_company", S_SETUP, "Books created",
       "India chart of accounts, a cost centre and the current financial year are ready.",
       BOOKS, probe="books_company"),
    _i("coa_ready", S_SETUP, "Chart of accounts in place",
       "Ledgers exist. If you are moving from another system, compare the groups with the old chart "
       "before importing.", BOOKS, route="/chart-of-accounts", probe="coa_ready"),
    _i("gstin_set", S_SETUP, "GST settings",
       "Registration type (Regular / Composition) and filing cadence. Turns green once a GSTIN is "
       "saved under Business details.", {"gst"}, route="/gst-settings", probe="gstin_set"),
    _i("tax_registration", S_SETUP, "Income-tax registration",
       "PAN, TAN and assessee class. Needed before any computation.",
       {"itr"}, route="/income-tax-settings", probe="tax_registration"),
    # --- starting fresh: no old system to migrate from
    _i("bank_account", S_START, "Bank account added",
       "The account money comes into and goes out of. Needed for receipts, payments and bank "
       "reconciliation.", BOOKS, route="/m/bank-account", probe="bank_account", start="fresh"),
    _i("parties", S_START, "Customers and suppliers added",
       "One at a time, or all at once: on Data migration, download the OptiERP Excel template, fill "
       "the Customers and Suppliers sheets and upload it.", BOOKS, route="/m/customer", probe="parties",
       start="fresh"),
    _i("products", S_START, "Products and services added",
       "What you sell and buy, with HSN/SAC and GST rate. The Excel template has an Items sheet for "
       "doing this in bulk.", BOOKS, route="/items", probe="products", start="fresh"),
    _i("opening_balances", S_START, "Opening balances entered",
       "If the business already has money in the bank, cash, loans, capital, or amounts owed to or by "
       "others, enter them as on your start date (the Excel template, or a journal entry marked "
       "Opening). Brand new with nothing yet? Mark N/A.", {"books"}, route="/data-migration/imports",
       start="fresh"),
    _i("first_invoice", S_START, "First sales invoice",
       "Create and submit one invoice. Check the PDF and the GST on it.", BOOKS,
       route="/sales-invoices/new", probe="first_invoice", start="fresh"),
    # --- migration
    _i("import_done", S_MIG, "Data imported from the old system",
       "Upload the Tally XML or Excel export, then: auto-map names, dry run, run import. Masters, "
       "opening balances and vouchers.", BOOKS, route="/data-migration/imports", probe="import_done",
       start="migrate"),
    _i("import_clean", S_MIG, "No failed rows in the latest import",
       "Open the import, filter to errors, fix the mapping and re-run until nothing fails.",
       BOOKS, route="/data-migration/imports", probe="import_clean", start="migrate"),
    _i("tie_out", S_MIG, "Trial balance ties out with the old system",
       "Upload the old system's trial balance on the Tie-out tab. Every ledger must match or have "
       "an explained difference.", BOOKS, context="practice", probe="tie_out", start="migrate"),
    _i("rollback_retry", S_MIG, "Rollback and re-import gives the same result",
       "Roll back one import, re-import it, and check the trial balance is identical.",
       BOOKS, route="/data-migration/imports", start="migrate"),
    # --- books (letterhead here, not in setup: bringing the data across comes first)
    _i("print_settings", S_BOOKS, "Letterhead and print settings",
       "Logo, address, signatory and bank details on invoices. Print one invoice and check it.",
       {"books"}, route="/settings/print"),
    _i("ledgers_sample", S_BOOKS, "Ten sampled ledgers match the old system",
       "Open the general ledger for ten ledgers; opening, every entry and closing must match the old printout.",
       {"books"}, route="/reports", start="migrate"),
    _i("ageing", S_BOOKS, "Debtors and creditors match party by party",
       "Accounts receivable / payable ageing against the old outstanding reports.",
       {"books"}, route="/reports", start="migrate"),
    _i("bank_reco", S_BOOKS, "Bank reconciliation for one month",
       "Reconcile one month against the bank statement; the closing balance must agree.",
       {"books"}, route="/bank-reconciliation"),
    _i("stock", S_BOOKS, "Stock quantity and value match (if the business keeps stock)",
       "Stock balance per item and warehouse at the cut-off.", {"books"}, route="/stock-balance",
       start="migrate"),
    _i("statements", S_BOOKS, "Profit & loss and balance sheet match",
       "For the migrated year, against the old system's printed statements.", {"books"}, route="/reports",
       start="migrate"),
    _i("new_entries", S_BOOKS, "New entries after the cut-off post correctly",
       "Enter one sales invoice, purchase invoice, receipt and payment; check GL and GST postings.",
       {"books"}, route="/sales-invoices/new", start="migrate"),
    _i("daily_entries", S_BOOKS, "A purchase, a receipt and a payment post correctly",
       "Enter one of each; check the ledger, the party balance and the GST on the purchase.",
       {"books"}, route="/purchase-invoices/new", start="fresh"),
    # --- GST
    _i("gstr1", S_GST, "GSTR-1 matches the return as filed",
       "For one month: B2B, B2CL, B2CS, credit notes and HSN totals against the portal.",
       {"gst"}, route="/gst-returns"),
    _i("gstr3b", S_GST, "GSTR-3B matches the return as filed",
       "Outward tax and ITC for the same month.", {"gst"}, route="/gst-returns"),
    _i("gstr2b", S_GST, "GSTR-2B reconciliation is sensible",
       "Upload the portal's 2B JSON; check matched, mismatched and missing.", {"gst"}, route="/gst-returns"),
    _i("gst_json", S_GST, "GSTR-1 JSON passes the offline tool",
       "Download the JSON and validate it in the GST offline utility.", {"gst"}, route="/gst-returns"),
    # --- TDS
    _i("tds_26q", S_TDS, "26Q matches the previous filing",
       "For one quarter: deductee-wise, section-wise amounts against TRACES.",
       {"tds"}, route="/tds-returns"),
    _i("tds_16a", S_TDS, "Form 16A values match", "Spot-check two deductees.", {"tds"}, route="/tds-returns"),
    # --- income tax (companies only, pilot decision D1)
    _i("itr_computation", S_ITR, "Computation matches last year's",
       "Book profit from the P&L, IT-Act depreciation and add-backs, against last year's computation.",
       {"itr"}, route="/tax", constitutions={"company"}),
    _i("itr_26as", S_ITR, "26AS / AIS reconciliation",
       "Upload 26AS/AIS and reconcile TDS credits.", {"itr"}, route="/tax", constitutions={"company"}),
    _i("itr6_json", S_ITR, "ITR-6 JSON passes schema validation",
       "Generate ITR-6 and validate it with the offline utility.", {"itr"}, route="/tax",
       constitutions={"company"}),
    # --- secretarial
    _i("cs_entity", S_CS, "Secretarial record created",
       "The company's statutory record: name, CIN, capital and dates.", {"secretarial"}, context="secretarial",
       route="/secretarial/company", probe="cs_entity"),
    _i("cs_mca", S_CS, "Company master data matches MCA21",
       "Import the MCA master-data export and compare name, CIN, capital and dates.",
       {"secretarial"}, context="secretarial", route="/secretarial/company"),
    _i("cs_directors", S_CS, "Directors and KMP recorded",
       "Import the MCA director data or add them; check DINs and appointment dates.",
       {"secretarial"}, context="secretarial", route="/secretarial/directors", probe="cs_directors"),
    _i("cs_registers", S_CS, "Registers match the existing registers",
       "Members, charges and directors' registers against the physical or Excel ones.",
       {"secretarial"}, context="secretarial", route="/secretarial/registers/members"),
    _i("cs_calendar", S_CS, "Compliance calendar is complete",
       "Every annual filing for the year, with correct due dates.", {"secretarial"},
       context="secretarial", route="/secretarial/compliance"),
    _i("cs_meeting", S_CS, "One board meeting end to end",
       "Notice, agenda, attendance, minutes signed, certified true copy.", {"secretarial"},
       context="secretarial", route="/secretarial/meetings"),
    _i("cs_transfer", S_CS, "One share transfer updates the registers",
       "SH-4 transfer to register of members and cap table.", {"secretarial"}, context="secretarial",
       route="/secretarial/capital"),
    _i("cs_portal", S_CS, "Client portal works for the client",
       "Invite the client; they sign in, see documents and consent to a circular resolution.",
       {"secretarial"}, context="secretarial", route="/secretarial/client-access", not_for_self=True),
    # --- reports
    _i("reports", S_REP, "Analytics reports are useful",
       "Open the owner and CA reports; note anything wrong or missing.",
       {"books"}, route="/analytics-reports"),
)
ITEM_BY_KEY = {item.key: item for item in ITEMS}


def is_fresh(client: PracticeClient) -> bool:
    return (client.source_system or "").lower() == "none"


def applicable_items(client: PracticeClient) -> list[Item]:
    services = set(client.services or [])
    start = "fresh" if is_fresh(client) else "migrate"
    return [
        item for item in ITEMS
        if item.services & services
        and (item.constitutions is None or client.constitution in item.constitutions)
        and (item.start is None or item.start == start)
        and not (item.not_for_self and client.relationship == "self")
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


async def _details(ctx: _Ctx) -> ProbeResult:
    c = ctx.client
    missing = []
    if not c.pan:
        missing.append("PAN")
    if "gst" in (c.services or []) and not c.gstin:
        missing.append("GSTIN")
    if missing:
        return (False, "Missing: " + ", ".join(missing))
    return (True, " · ".join(x for x in (f"PAN {c.pan}", f"GSTIN {c.gstin}" if c.gstin else None) if x))


async def _count(ctx: _Ctx, model, *where) -> int:
    if ctx.books_db is None:
        return 0
    return int(
        await ctx.books_db.scalar(
            select(func.count()).select_from(model).where(model.company_id == ctx.client.books_company_id, *where)
        )
        or 0
    )


async def _bank_account(ctx: _Ctx) -> ProbeResult:
    n = await _count(ctx, BankAccount, BankAccount.is_company_account.is_(True))
    return (bool(n), f"{n} bank account{'s' if n != 1 else ''}" if n else "None yet")


async def _parties(ctx: _Ctx) -> ProbeResult:
    customers = await _count(ctx, Customer)
    suppliers = await _count(ctx, Supplier)
    return (bool(customers and suppliers), f"{customers} customers, {suppliers} suppliers")


async def _products(ctx: _Ctx) -> ProbeResult:
    n = await _count(ctx, Item_)
    return (bool(n), f"{n} products and services" if n else "None yet")


async def _first_invoice(ctx: _Ctx) -> ProbeResult:
    n = await _count(ctx, SalesInvoice, SalesInvoice.docstatus == 1)
    return (bool(n), f"{n} submitted" if n else "None submitted yet")


PROBES: dict[str, Callable[[_Ctx], Awaitable[ProbeResult]]] = {
    "details": _details,
    "bank_account": _bank_account,
    "parties": _parties,
    "products": _products,
    "first_invoice": _first_invoice,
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
