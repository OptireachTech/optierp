"""Home-screen dashboard: a short list of cards, only the ones the caller may see.

Design decisions (docs/DASHBOARD_API.md):

* **Profit** is the books P&L for the period (``financial_reports.statements.profit_and_loss``:
  income less expense from the ledger), not invoice margin, so it agrees with the Accounts screens.
* **Overdue** is by ``due_date`` (the date the invoice carries, which came from the party's payment
  terms when it was raised; the same field the AR/AP ageing reports use), falling back to the
  posting date when an invoice has none.
* A card needs ``read`` on every document type behind it (``CardDef.needs``); an owner sees all.
* Nothing here re-sums the ledger when a report function already does: P&L, cash and bank, AR/AP
  rows, reorder suggestions, work-order summary, and the statutory calendar are called as they are.
  Only sales and purchases over an arbitrary window are summed here, with the reports' own filters.
* Each card is cached 60 s per company, period and compare flag (the practice card per user too:
  it depends on who is asking). ``as_of`` is the compute time of the oldest card returned.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory, set_company_context
from app.core.exceptions import ValidationError
from app.core.permissions import SUPERUSER_ROLE, effective_permissions, get_user_roles
from app.core.security import CurrentUser
from app.models.accounts import PurchaseInvoice, SalesInvoice
from app.models.manufacturing import WorkOrder
from app.models.practice import PracticeClient, PracticeProfile
from app.schemas.dashboard import DashboardCard, DashboardOut, DashboardPeriod
from app.services import manufacturing_reports, stock_reorder
from app.services.financial_reports import receivables, statements
from app.services.reports import cash as cash_reports
from app.services.reports import common, financials
from app.services.reports.common import ZERO, money
from app.services.reports.compliance_ops import statutory_calendar
from app.services.reports.sales import _sales_filters  # the reports' own definition of "a sale"

log = logging.getLogger(__name__)

PERIODS = ("today", "month", "fy")
CACHE_SECONDS = 60
DUE_SOON_DAYS = 7
PRACTICE_WINDOW_DAYS = 30
PRACTICE_CLIENT_CAP = 40
OPEN_WORK_ORDER = ("Not Started", "In Process")

Perms = dict[str, set[str]]


# --- which cards a caller sees --------------------------------------------------------------


@dataclass(frozen=True)
class CardDef:
    key: str
    label: str
    format: str  # money | count | percent
    unit: str
    needs: tuple[tuple[str, str], ...]  # (document type, action) pairs
    any_of: bool = False  # True: one of ``needs`` is enough, otherwise all are


CARDS: tuple[CardDef, ...] = (
    CardDef("sales", "Sales", "money", "INR", (("Sales Invoice", "read"),)),
    CardDef("purchases", "Purchases", "money", "INR", (("Purchase Invoice", "read"),)),
    CardDef("profit", "Profit", "money", "INR", (("GL Entry", "read"), ("Account", "read"))),
    CardDef("cash_bank", "Cash and bank", "money", "INR", (("GL Entry", "read"), ("Account", "read"))),
    CardDef("receivables", "Receivables", "money", "INR", (("Sales Invoice", "read"),)),
    CardDef("payables", "Payables", "money", "INR", (("Purchase Invoice", "read"),)),
    CardDef("low_stock", "Low stock", "count", "items", (("Item", "read"),)),
    CardDef("production", "Production progress", "percent", "%", (("Work Order", "read"),)),
    CardDef("tax_due", "GST and TDS due", "count", "items", (("GST Return", "read"), ("TDS Return", "read")), any_of=True),
    CardDef("practice_due", "Client due dates", "count", "items", (("Practice Client", "read"),)),
)
_BY_KEY = {c.key: c for c in CARDS}


def visible_cards(perms: Perms, *, owner: bool = False) -> list[CardDef]:
    """The cards ``perms`` ({doctype: {action, …}}, as ``effective_permissions`` gives) allows."""

    def has(pair: tuple[str, str]) -> bool:
        return pair[1] in perms.get(pair[0], ())

    if owner:
        return list(CARDS)
    return [c for c in CARDS if (any if c.any_of else all)(has(p) for p in c.needs)]


# --- periods --------------------------------------------------------------------------------


def resolve_periods(name: str, today: date) -> tuple[common.Period, common.Period]:
    """(current, previous). Both run to the same point in their own span, so a month or year
    to date is compared with the same stretch of the one before, not with a finished one."""
    if name == "today":
        return common.Period(today, today), common.Period(today - timedelta(days=1), today - timedelta(days=1))
    if name == "month":
        cur = common.Period(today.replace(day=1), today)
        last = common.previous_month(today)
        return cur, common.Period(last.from_date, last.from_date.replace(day=min(today.day, last.to_date.day)))
    if name == "fy":
        cur = common.Period(common.indian_fy(today).from_date, today)
        return cur, common.same_period_last_year(cur)
    raise ValidationError(f"period must be one of {', '.join(PERIODS)}")


def ageing(rows: list[tuple[date | None, date, Decimal]], today: date) -> dict[str, Any]:
    """Split open invoices into not-yet-due and days overdue (by due date). ``rows`` are
    (due_date, posting_date, outstanding)."""
    buckets = {"current": ZERO, "overdue_1_30": ZERO, "overdue_31_60": ZERO, "overdue_61_90": ZERO, "overdue_90_plus": ZERO}
    overdue_count = 0
    for due, posted, amount in rows:
        late = (today - (due or posted)).days
        if late <= 0:
            key = "current"
        else:
            overdue_count += 1
            key = "overdue_1_30" if late <= 30 else "overdue_31_60" if late <= 60 else "overdue_61_90" if late <= 90 else "overdue_90_plus"
        buckets[key] += amount
    overdue = sum((v for k, v in buckets.items() if k != "current"), ZERO)
    return {
        "ageing": {k: money(v) for k, v in buckets.items()},
        "overdue_amount": money(overdue),
        "overdue_count": overdue_count,
        "open_count": len(rows),
    }


# --- cards: each returns (value, previous_value, detail) -------------------------------------

CardResult = tuple[Decimal | None, Decimal | None, dict[str, Any]]


@dataclass(frozen=True)
class Ctx:
    db: AsyncSession
    company_id: uuid.UUID
    user: CurrentUser
    today: date
    cur: common.Period
    prev: common.Period
    compare: bool


async def _net_total(db: AsyncSession, model, filters: tuple, p: common.Period) -> Decimal:
    value = await db.scalar(
        select(func.coalesce(func.sum(model.base_net_total), 0)).where(
            *filters, model.posting_date >= p.from_date, model.posting_date <= p.to_date
        )
    )
    return money(Decimal(value or 0))


async def _sales(c: Ctx) -> CardResult:
    f = _sales_filters(c.company_id)
    value = await _net_total(c.db, SalesInvoice, f, c.cur)
    prev = await _net_total(c.db, SalesInvoice, f, c.prev) if c.compare else None
    return value, prev, {"basis": "pre-tax value of submitted sales invoices, less credit notes"}


async def _purchases(c: Ctx) -> CardResult:
    f = (PurchaseInvoice.company_id == c.company_id, PurchaseInvoice.docstatus == 1, PurchaseInvoice.is_opening.is_(False))
    value = await _net_total(c.db, PurchaseInvoice, f, c.cur)
    prev = await _net_total(c.db, PurchaseInvoice, f, c.prev) if c.compare else None
    return value, prev, {"basis": "pre-tax value of submitted purchase invoices, less debit notes"}


async def _profit(c: Ctx) -> CardResult:
    async def pnl(p: common.Period) -> dict:
        return await statements.profit_and_loss(c.db, c.company_id, from_date=p.from_date, to_date=p.to_date)

    now = await pnl(c.cur)
    prev = money((await pnl(c.prev))["net_profit"]) if c.compare else None
    return money(now["net_profit"]), prev, {
        "total_income": money(now["total_income"]),
        "total_expense": money(now["total_expense"]),
        "basis": "books profit and loss for the period (income less expense in the ledger)",
    }


async def _cash_bank(c: Ctx) -> CardResult:
    now = await cash_reports.cash_bank_position(c.db, c.company_id, as_of=c.today)
    prev = None
    if c.compare:
        prev = (await cash_reports.cash_bank_position(c.db, c.company_id, as_of=c.prev.to_date)).totals["total_liquidity"]
    return now.totals["total_liquidity"], prev, {"cash": now.totals["cash"], "bank": now.totals["bank"], "as_on": c.today}


def _open_invoices(rows) -> list[tuple[date | None, date, Decimal]]:
    return [(r.due_date, r.posting_date, Decimal(r.outstanding_amount)) for r in rows]


async def _ledger_change(c: Ctx, side: str) -> Decimal:
    """How much the receivable (or payable) accounts moved from the end of the previous period
    to today, from the ledger (``financials.position``, the balance-sheet figures)."""
    now = await financials.position(c.db, c.company_id, c.today)
    then = await financials.position(c.db, c.company_id, c.prev.to_date)
    return getattr(now, side) - getattr(then, side)


async def _outstanding_card(c: Ctx, rows, side: str) -> CardResult:
    """Total outstanding with ageing. The previous value is today's outstanding less what the
    ledger moved since the previous period's end date: invoices only carry today's outstanding, so
    the past figure is rebuilt from the ledger's movement rather than from the invoices."""
    value = money(sum((Decimal(r.outstanding_amount) for r in rows), ZERO))
    detail: dict[str, Any] = {**ageing(_open_invoices(rows), c.today), "overdue_basis": "due date"}
    prev = None
    if c.compare:
        prev = money(value - await _ledger_change(c, side))
        detail["previous_basis"] = f"today's outstanding less the change in the {side} accounts since {c.prev.to_date}"
    return value, prev, detail


async def _receivables(c: Ctx) -> CardResult:
    rows = await receivables.accounts_receivable(c.db, c.company_id, as_of=c.today)
    return await _outstanding_card(c, rows, "receivables")


async def _payables(c: Ctx) -> CardResult:
    rows = await receivables.accounts_payable(c.db, c.company_id, as_of=c.today)
    return await _outstanding_card(c, rows, "payables")


async def _low_stock(c: Ctx) -> CardResult:
    rows = await stock_reorder.reorder_suggestions(c.db, c.company_id)
    worst = sorted(rows, key=lambda r: r.shortfall, reverse=True)[:5]
    return Decimal(len(rows)), None, {
        "worst": [{"item_id": r.item_id, "item_code": r.item_code, "item_name": r.item_name, "shortfall": r.shortfall} for r in worst]
    }


async def _production(c: Ctx) -> CardResult:
    summary = [r for r in await manufacturing_reports.work_order_summary(c.db, c.company_id) if r.status in OPEN_WORK_ORDER]
    qty = sum((r.total_qty for r in summary), ZERO)
    done = sum((r.total_produced_qty for r in summary), ZERO)
    late = await c.db.scalar(
        select(func.count()).select_from(WorkOrder).where(
            WorkOrder.company_id == c.company_id,
            WorkOrder.docstatus == 1,
            WorkOrder.status.in_(OPEN_WORK_ORDER),
            WorkOrder.planned_end_date < c.today,
        )
    )
    return (money(done / qty * 100) if qty else None), None, {
        "open_orders": sum(r.count for r in summary),
        "overdue_orders": int(late or 0),
        "planned_qty": qty,
        "produced_qty": done,
    }


# --- tax due ---------------------------------------------------------------------------------

_GST, _TDS = "GST", ("TDS / TCS", "TDS")
RETURN_LOOKBACK_DAYS = 120  # as far back as the reminders chase a late GST return


def _month_start(d: date) -> date:
    return d.replace(day=1)


def _return_in_scope(key: str, since: date) -> bool:
    """The reminders' rule: only returns for periods from the month the company was set up, so
    a company created this year is not told it missed last year's returns."""
    kind, _, period = key.partition(":")
    if kind in ("GSTR1", "GSTR3B"):
        year, month = (int(x) for x in period.split("-"))
        return date(year, month, 1) >= since
    if kind == "TDSRET":
        fy, quarter = (int(x) for x in period.split("-Q"))
        end_month = {1: 6, 2: 9, 3: 12, 4: 3}[quarter]
        return date(fy + (quarter == 4), end_month, 28) >= since
    return True


async def _tax_raw(db: AsyncSession, company_id: uuid.UUID, today: date) -> list[dict]:
    """Deadlines worth showing, from the statutory calendar (the same rows and "Filed" marks the
    reminders use, docs/REMINDERS_AND_NOTIFICATIONS_PLAN.md §8.8).

    * A GST or TDS return is **overdue** once its due date has passed and nobody has marked it
      filed; one marked filed is done and is left out. Only the returns this company files count
      (GST: a GSTIN and not composition; TDS returns: a TAN), for periods from the month the company
      was set up.
    * TDS still to deposit is worked out from the ledger, so it is overdue on fact.
    * The calendar's general "deposit TDS by the 7th" line has no record behind it, so it shows only
      while still ahead.
    """
    from app.models.core import Company  # noqa: PLC0415
    from app.services.reminders import filing  # noqa: PLC0415

    files_gst, files_tds = await filing.applies(db, company_id)
    company = await db.get(Company, company_id)
    created = getattr(company, "creation", None)
    since = _month_start(created.date() if isinstance(created, datetime) else today)
    cal = await statutory_calendar(db, company_id, as_of=today, days_ahead=PRACTICE_WINDOW_DAYS,
                                   days_back=RETURN_LOOKBACK_DAYS)
    out = []
    for e in cal.rows:
        if e["area"] != _GST and e["area"] not in _TDS:
            continue
        if e["status"] == "Filed":
            continue  # marked filed: nothing left to do
        key = e.get("obligation_key")
        if key:
            gst_return = key.startswith("GSTR")
            if (gst_return and not files_gst) or (not gst_return and not files_tds):
                continue
            if not _return_in_scope(key, since):
                continue
        elif e["amount"] is None:
            if e["days_left"] < 0 or not files_tds:
                continue
        out.append({**e, "area": "GST" if e["area"] == _GST else "TDS"})
    return out


def _tax_card_from(entries: list[dict], perms_gst: bool, perms_tds: bool) -> CardResult:
    shown = [e for e in entries if (e["area"] == "GST" and perms_gst) or (e["area"] == "TDS" and perms_tds)]
    overdue = [e for e in shown if e["status"] == "Overdue"]
    soon = [e for e in shown if e["status"] == "Due within 7 days"]
    nxt = next((e for e in shown if e["days_left"] >= 0), None)
    detail: dict[str, Any] = {
        "overdue": len(overdue),
        "due_within_7_days": len(soon),
        "gst_overdue": sum(1 for e in overdue if e["area"] == "GST") if perms_gst else None,
        "tds_overdue": sum(1 for e in overdue if e["area"] == "TDS") if perms_tds else None,
        "overdue_items": [{k: e[k] for k in ("due_date", "area", "obligation", "days_left", "obligation_key")}
                          for e in overdue[:8]],
        "next_due": None if nxt is None else {k: nxt[k] for k in ("due_date", "area", "obligation", "days_left")},
        "note": "A GST or TDS return counts as overdue once its due date has passed and nobody has marked it "
        "filed (Settings → Reminders → Returns filed, or Mark filed on the reminder). TDS to deposit is from the ledger.",
    }
    if perms_tds:
        detail["tds_still_to_deposit"] = money(sum((e["amount"] for e in shown if e["amount"] is not None), ZERO))
    return Decimal(len(overdue) + len(soon)), None, detail


# --- practice: next due dates across the clients I work on ---------------------------------


async def _practice(c: Ctx) -> CardResult | None:
    from app.models.secretarial import Engagement  # noqa: PLC0415
    from app.models.secretarial.compliance import CLOSED_STATUSES, SecretarialComplianceItem  # noqa: PLC0415
    from app.services.practice import assignments  # noqa: PLC0415

    db, user, firm = c.db, c.user, c.company_id
    if await db.scalar(select(PracticeProfile.id).where(PracticeProfile.company_id == firm)) is None:
        return None  # not a practice: no card at all
    stmt = select(PracticeClient).where(PracticeClient.company_id == firm, PracticeClient.relationship != "self")
    if not await assignments.can_see_all(db, user, firm):
        stmt = stmt.where(PracticeClient.id.in_(await assignments.assigned_client_ids(db, firm, user.id)))
    clients = list((await db.scalars(stmt.order_by(PracticeClient.client_name).limit(PRACTICE_CLIENT_CAP + 1))).all())
    truncated = len(clients) > PRACTICE_CLIENT_CAP
    clients = clients[:PRACTICE_CLIENT_CAP]

    horizon = c.today + timedelta(days=PRACTICE_WINDOW_DAYS)
    rows: list[dict] = []
    no_access = 0

    async def perms_in(company_id: uuid.UUID) -> Perms | str | None:
        # What this person may do in that client's books *now*: the roles an engagement projects
        # (consent and access level) are real role rows, so this honours both.
        roles = set(await get_user_roles(db, user.id, company_id))
        if not roles:
            return None
        return "all" if SUPERUSER_ROLE in roles else await effective_permissions(db, roles, company_id)

    def can(perms: Perms | str | None, doctype: str) -> bool:
        if perms is None:
            return False
        return perms == "all" or "read" in perms.get(doctype, ())  # type: ignore[union-attr]

    for client in clients:
        used = False
        # Secretarial: a connected client's entity lives in the client's own organisation.
        sec_company = client.company_id
        if client.relationship == "connected" and client.engagement_id:
            eng = await db.get(Engagement, client.engagement_id)
            sec_company = eng.client_company_id if eng else None
        if client.secretarial_entity_id and sec_company:
            perms = await perms_in(sec_company)
            if can(perms, "Secretarial Compliance Item"):
                used = True
                async with _tenant_session(db, sec_company, firm) as sdb:
                    items = (await sdb.scalars(
                        select(SecretarialComplianceItem).where(
                            SecretarialComplianceItem.entity_id == client.secretarial_entity_id,
                            SecretarialComplianceItem.status.notin_(CLOSED_STATUSES),
                            SecretarialComplianceItem.due_on <= horizon,
                        ).order_by(SecretarialComplianceItem.due_on).limit(20)
                    )).all()
                for it in items:
                    rows.append(_due_row(client, "Secretarial", it.title, it.due_on, c.today))
        if client.books_company_id:
            perms = await perms_in(client.books_company_id)
            gst, tds = can(perms, "GST Return"), can(perms, "TDS Return")
            if gst or tds:
                used = True
                async with _tenant_session(db, client.books_company_id, firm) as bdb:
                    entries = await _tax_raw(bdb, client.books_company_id, c.today)
                for e in entries:
                    if (e["area"] == "GST" and gst) or (e["area"] == "TDS" and tds):
                        rows.append(_due_row(client, e["area"], e["obligation"], e["due_date"], c.today))
        no_access += 0 if used else 1

    rows.sort(key=lambda r: (r["due_date"], r["client_name"]))
    overdue = sum(1 for r in rows if r["status"] == "Overdue")
    soon = sum(1 for r in rows if r["status"] == "Due within 7 days")
    return Decimal(overdue + soon), None, {
        "overdue": overdue,
        "due_within_7_days": soon,
        "next_due": rows[:8],
        "clients_checked": len(clients),
        "clients_without_access": no_access,
        "clients_truncated": truncated,
        "window_days": PRACTICE_WINDOW_DAYS,
    }


def _due_row(client: PracticeClient, area: str, what: str, due: date, today: date) -> dict:
    left = (due - today).days
    return {
        "client_id": client.id,
        "client_name": client.client_name,
        "area": area,
        "obligation": what,
        "due_date": due,
        "days_left": left,
        "status": "Overdue" if left < 0 else "Due within 7 days" if left <= DUE_SOON_DAYS else "Upcoming",
    }


class _tenant_session:
    """A short-lived session scoped to another organisation (RLS allows one tenant per
    transaction, and the request session belongs to the firm). The caller has already been
    checked to hold a role there; when it is the firm itself the request session is reused."""

    def __init__(self, db: AsyncSession, company_id: uuid.UUID, own_company: uuid.UUID) -> None:
        self._db, self._company, self._own, self._session = db, company_id, own_company, None

    async def __aenter__(self) -> AsyncSession:
        if self._company == self._own:
            return self._db
        self._session = async_session_factory()
        await set_company_context(self._session, self._company)
        return self._session

    async def __aexit__(self, *exc) -> None:
        if self._session is not None:
            await self._session.close()


# --- cache -----------------------------------------------------------------------------------

_cache: dict[tuple, tuple[float, datetime, Any]] = {}


def clear_cache() -> None:
    _cache.clear()


async def _cached(key: tuple, compute: Callable[[], Awaitable[Any]]) -> tuple[datetime, Any]:
    now = time.monotonic()
    hit = _cache.get(key)
    if hit and hit[0] > now:
        return hit[1], hit[2]
    value = await compute()
    computed_at = datetime.now(timezone.utc)
    if len(_cache) > 2000:  # drop what has expired before it grows without bound
        for k in [k for k, v in _cache.items() if v[0] <= now]:
            del _cache[k]
    _cache[key] = (now + CACHE_SECONDS, computed_at, value)
    return computed_at, value


# --- entry point -----------------------------------------------------------------------------

_COMPUTE: dict[str, Callable[[Ctx], Awaitable[Any]]] = {
    "sales": _sales, "purchases": _purchases, "profit": _profit, "cash_bank": _cash_bank,
    "receivables": _receivables, "payables": _payables, "low_stock": _low_stock, "production": _production,
}


async def build_dashboard(
    db: AsyncSession, user: CurrentUser, *, period: str = "month", compare: bool = False, today: date | None = None
) -> DashboardOut:
    if user.company_id is None:
        raise ValidationError("Open a company first")
    company_id = user.company_id
    today = today or date.today()
    cur, prev = resolve_periods(period, today)
    owner = SUPERUSER_ROLE in set(user.roles or [])
    perms: Perms = {} if owner else await effective_permissions(db, set(user.roles or []), company_id)
    wanted = visible_cards(perms, owner=owner)
    ctx = Ctx(db, company_id, user, today, cur, prev, compare)

    cards: list[DashboardCard] = []
    stamps: list[datetime] = []
    for d in wanted:
        gst = owner or "read" in perms.get("GST Return", ())
        tds = owner or "read" in perms.get("TDS Return", ())
        # Keyed so a cached card is never served to someone who may not see it: the key holds the
        # company and period, and the two cards whose content depends on the person also hold that.
        key: tuple = (company_id, period, compare, today, d.key)
        try:
            # A savepoint per card: one failing query must not poison the session for the rest.
            async with db.begin_nested():
                if d.key == "tax_due":
                    stamp, raw = await _cached((company_id, today, "tax_raw"), lambda: _tax_raw(db, company_id, today))
                    result: CardResult | None = _tax_card_from(raw, gst, tds)
                elif d.key == "practice_due":
                    stamp, result = await _cached((*key, user.id), lambda: _practice(ctx))
                else:
                    stamp, result = await _cached(key, lambda d=d: _COMPUTE[d.key](ctx))
        except Exception:  # noqa: BLE001 — a broken card must not take the Home screen down
            log.exception("dashboard card %s failed", d.key)
            cards.append(DashboardCard(key=d.key, label=d.label, value=None, format=d.format, unit=d.unit,
                                       detail={"unavailable": True}))
            continue
        if result is None:
            continue
        value, previous, detail = result
        stamps.append(stamp)
        cards.append(DashboardCard(
            key=d.key, label=d.label, value=value, previous_value=previous,
            change_pct=common.pct_change(value, previous) if value is not None and previous is not None else None,
            format=d.format, unit=d.unit, detail=detail,
        ))
    return DashboardOut(
        period_name=period,  # type: ignore[arg-type]
        period=DashboardPeriod(**{"from": cur.from_date, "to": cur.to_date, "previous_from": prev.from_date, "previous_to": prev.to_date}),
        compare=compare,
        as_of=min(stamps) if stamps else datetime.now(timezone.utc),
        cards=cards,
    )
