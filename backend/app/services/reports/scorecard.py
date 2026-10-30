"""A1 Owner KPI Scorecard: a dozen headline figures for a period, set against the period before it
and the same dates a year earlier."""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounts import PaymentEntry, SalesInvoice
from app.schemas.report_envelope import Column, ReportResult
from app.services.reports import common, financials
from app.services.reports.common import ZERO, money
from app.services.reports.ratios import working_capital
from app.services.reports.registry import Param, register_report


@dataclass(frozen=True)
class Kpi:
    key: str
    label: str
    kind: str  # money | percent | qty | int


KPIS = (
    Kpi("net_sales", "Net sales", "money"),
    Kpi("invoices", "Invoices raised", "int"),
    Kpi("gross_profit", "Gross profit", "money"),
    Kpi("gross_margin", "Gross margin", "percent"),
    Kpi("net_profit", "Net profit", "money"),
    Kpi("net_margin", "Net margin", "percent"),
    Kpi("collections", "Collections received", "money"),
    Kpi("payments", "Payments made", "money"),
    Kpi("cash_and_bank", "Cash & bank balance", "money"),
    Kpi("receivables", "Receivables", "money"),
    Kpi("payables", "Payables", "money"),
    Kpi("stock", "Stock on hand", "money"),
    Kpi("dso", "Receivable days (DSO)", "qty"),
)


async def _payments(db: AsyncSession, company_id: uuid.UUID, period: common.Period, payment_type: str) -> Decimal:
    amount = (
        PaymentEntry.received_amount * PaymentEntry.target_exchange_rate
        if payment_type == "Receive"
        else PaymentEntry.paid_amount * PaymentEntry.source_exchange_rate
    )
    value = (
        await db.execute(
            select(func.coalesce(func.sum(amount), 0)).where(
                PaymentEntry.company_id == company_id,
                PaymentEntry.docstatus == 1,
                PaymentEntry.payment_type == payment_type,
                PaymentEntry.posting_date >= period.from_date,
                PaymentEntry.posting_date <= period.to_date,
            )
        )
    ).scalar_one()
    return Decimal(value)


async def _snapshot(db: AsyncSession, company_id: uuid.UUID, period: common.Period) -> dict[str, Decimal | None]:
    pos = await financials.position(db, company_id, period.to_date)
    flows = await financials.results(db, company_id, period)
    wc = await working_capital(db, company_id, period, closing=pos, flows=flows)
    sales_filter = (
        SalesInvoice.company_id == company_id,
        SalesInvoice.docstatus == 1,
        SalesInvoice.is_opening.is_(False),
        SalesInvoice.posting_date >= period.from_date,
        SalesInvoice.posting_date <= period.to_date,
    )
    net_sales, invoices = (
        await db.execute(
            select(
                func.coalesce(func.sum(SalesInvoice.base_net_total), 0),
                func.count().filter(SalesInvoice.is_return.is_(False)),
            ).where(*sales_filter)
        )
    ).one()
    return {
        "net_sales": Decimal(net_sales),
        "invoices": Decimal(invoices),
        "gross_profit": flows.gross_profit,
        "gross_margin": common.pct(flows.gross_profit, flows.income),
        "net_profit": flows.net_profit,
        "net_margin": common.pct(flows.net_profit, flows.income),
        "collections": await _payments(db, company_id, period, "Receive"),
        "payments": await _payments(db, company_id, period, "Pay"),
        "cash_and_bank": pos.cash + pos.bank,
        "receivables": pos.receivables,
        "payables": pos.payables,
        "stock": pos.stock,
        "dso": wc.dso,
    }


def _shown(kind: str, value: Decimal | None) -> Decimal | int | None:
    if value is None:
        return None
    return int(value) if kind == "int" else (money(value) if kind in ("money", "percent") else value.quantize(Decimal("0.1")))


@register_report(
    id="owner-kpi-scorecard",
    title="Owner KPI Scorecard",
    description="Sales, profit, collections, cash, receivables, payables, stock and receivable days for a "
    "month, quarter or year — against the previous period and the same period last year.",
    category="Executive",
    permission=("GL Entry", "report"),
    params=(
        Param("basis", "Period", "str", default="month", choices=common.PeriodBasis),
        Param("to_date", "Up to", "date"),
    ),
)
async def owner_kpi_scorecard(
    db: AsyncSession, company_id: uuid.UUID, *, basis: str = "month", to_date: date | None = None
) -> ReportResult:
    to_date = to_date or date.today()
    current = common.Period(common.containing_period(basis, to_date).from_date, to_date)
    cmp = common.comparison(current)
    now = await _snapshot(db, company_id, cmp.current)
    before = await _snapshot(db, company_id, cmp.previous)
    year_ago = await _snapshot(db, company_id, cmp.last_year)

    def delta(kind: str, a: Decimal | None, b: Decimal | None) -> tuple[Decimal | int | None, Decimal | None]:
        if a is None or b is None:
            return None, None
        pct = None if kind in ("percent", "qty") else common.pct_change(a, b)  # margins, days: change is in points
        return _shown(kind, a - b), None if pct is None else money(pct)

    rows = []
    for k in KPIS:
        change, change_pct = delta(k.kind, now[k.key], before[k.key])
        yoy, yoy_pct = delta(k.kind, now[k.key], year_ago[k.key])
        rows.append(
            {
                "kpi": k.label, "kind": k.kind,
                "current": _shown(k.kind, now[k.key]),
                "previous": _shown(k.kind, before[k.key]),
                "change": change, "change_pct": change_pct,
                "last_year": _shown(k.kind, year_ago[k.key]),
                "yoy_change": yoy, "yoy_pct": yoy_pct,
            }
        )
    return ReportResult(
        id="owner-kpi-scorecard",
        title="Owner KPI Scorecard",
        from_date=cmp.current.from_date,
        to_date=cmp.current.to_date,
        filters={
            "basis": basis,
            "previous_from": cmp.previous.from_date, "previous_to": cmp.previous.to_date,
            "last_year_from": cmp.last_year.from_date, "last_year_to": cmp.last_year.to_date,
        },
        columns=[
            Column(key="kpi", label="Measure"),
            Column(key="current", label="This period", type="money", type_key="kind"),
            Column(key="previous", label="Previous period", type="money", type_key="kind"),
            Column(key="change", label="Change", type="money", type_key="kind"),
            Column(key="change_pct", label="Change %", type="percent"),
            Column(key="last_year", label="Same period last year", type="money", type_key="kind"),
            Column(key="yoy_change", label="Change", type="money", type_key="kind"),
            Column(key="yoy_pct", label="Change %", type="percent"),
        ],
        rows=rows,
        totals={k: money(now[k]) for k in ("net_sales", "net_profit", "cash_and_bank", "receivables", "payables")},
        notes=[
            f"This period {cmp.current.from_date:%d-%m-%Y} to {cmp.current.to_date:%d-%m-%Y}; previous period "
            f"{cmp.previous.from_date:%d-%m-%Y} to {cmp.previous.to_date:%d-%m-%Y} (same length); last year "
            f"{cmp.last_year.from_date:%d-%m-%Y} to {cmp.last_year.to_date:%d-%m-%Y}.",
            "Net sales = pre-tax value of submitted sales invoices less credit notes. Gross profit = income − cost of "
            "goods sold and net profit = income − all expenses, both from the ledger (year-end closing vouchers left out).",
            "Collections and payments are submitted payment entries in company currency. Cash & bank, receivables, "
            "payables and stock are ledger balances on the last day of each period.",
            common.DSO.text + " (sales and receivables include GST).",
            "For margins and days, Change is the difference in points / days; for money and counts, Change % = "
            "(this − earlier) ÷ |earlier| × 100, blank when there is nothing to compare with.",
        ],
    )
