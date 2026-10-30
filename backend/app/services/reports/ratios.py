"""E1 Financial Ratios and D4 Working Capital Cycle.

Every ratio is a named formula from ``common`` over ledger figures from ``financials``, so the
numbers tie to the Balance Sheet and Profit & Loss screens.
"""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.reports import common, financials
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report


def _r(value: Decimal | None, places: str = "0.01") -> Decimal | None:
    return None if value is None else value.quantize(Decimal(places))


@dataclass(frozen=True)
class WorkingCapital:
    period: common.Period
    receivables: Decimal
    inventory: Decimal  # average of opening and closing stock
    payables: Decimal
    billed_sales: Decimal
    cogs: Decimal
    billed_purchases: Decimal
    dso: Decimal | None
    dio: Decimal | None
    dpo: Decimal | None

    @property
    def ccc(self) -> Decimal | None:
        if self.dso is None or self.dio is None or self.dpo is None:
            return None
        return self.dso + self.dio - self.dpo

    @property
    def net_working_capital(self) -> Decimal:
        return self.receivables + self.inventory - self.payables


async def working_capital(
    db: AsyncSession,
    company_id: uuid.UUID,
    period: common.Period,
    *,
    closing: financials.Position | None = None,
    flows: financials.Results | None = None,
) -> WorkingCapital:
    closing = closing or await financials.position(db, company_id, period.to_date)
    opening = await financials.position(db, company_id, period.from_date - timedelta(days=1))
    flows = flows or await financials.results(db, company_id, period)
    average_stock = (opening.stock + closing.stock) / 2
    # A business that holds no stock has no days of inventory (0), rather than "unknown".
    dio = ZERO if average_stock == ZERO and flows.cogs == ZERO else common.days_ratio(
        average_stock, flows.cogs, period.days
    )
    return WorkingCapital(
        period=period,
        receivables=closing.receivables,
        inventory=average_stock,
        payables=closing.payables,
        billed_sales=flows.billed_sales,
        cogs=flows.cogs,
        billed_purchases=flows.billed_purchases,
        dso=common.days_ratio(closing.receivables, flows.billed_sales, period.days),
        dio=dio,
        dpo=common.days_ratio(closing.payables, flows.billed_purchases, period.days),
    )


# --- E1 Financial Ratios ----------------------------------------------------------------


@register_report(
    id="financial-ratios",
    title="Financial Ratios",
    description="Liquidity, profitability, efficiency and leverage ratios from the ledger, each with "
    "its formula — current ratio, margins, return on equity, DSO / DIO / DPO and more.",
    category="Profitability",
    permission=("GL Entry", "report"),
    params=(Param("from_date", "From", "date"), Param("to_date", "To", "date")),
)
async def financial_ratios(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    from_date: date | None = None,
    to_date: date | None = None,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    period = common.Period(from_date, to_date)

    pos = await financials.position(db, company_id, to_date)
    flows = await financials.results(db, company_id, period)
    wc = await working_capital(db, company_id, period, closing=pos, flows=flows)
    cash = pos.cash + pos.bank

    def row(group: str, ratio: str, kind: str, value: Decimal | None, basis: str) -> dict:
        return {"group": group, "ratio": ratio, "kind": kind, "value": _r(value), "basis": basis}

    rows = [
        row("Liquidity", "Current ratio", "qty", common.safe_div(pos.current_assets, pos.current_liabilities),
            f"{money(pos.current_assets)} ÷ {money(pos.current_liabilities)}"),
        row("Liquidity", "Quick ratio", "qty",
            common.safe_div(pos.current_assets - pos.stock, pos.current_liabilities),
            f"({money(pos.current_assets)} − {money(pos.stock)}) ÷ {money(pos.current_liabilities)}"),
        row("Liquidity", "Cash ratio", "qty", common.safe_div(cash, pos.current_liabilities),
            f"{money(cash)} ÷ {money(pos.current_liabilities)}"),
        row("Profitability", "Gross margin %", "percent", common.pct(flows.gross_profit, flows.income),
            f"({money(flows.income)} − {money(flows.cogs)}) ÷ {money(flows.income)}"),
        row("Profitability", "Net margin %", "percent", common.pct(flows.net_profit, flows.income),
            f"{money(flows.net_profit)} ÷ {money(flows.income)}"),
        row("Profitability", "Return on equity %", "percent", common.pct(flows.net_profit, pos.net_worth),
            f"{money(flows.net_profit)} ÷ {money(pos.net_worth)}"),
        row("Profitability", "Return on assets %", "percent", common.pct(flows.net_profit, pos.total_assets),
            f"{money(flows.net_profit)} ÷ {money(pos.total_assets)}"),
        row("Efficiency", "Receivable days (DSO)", "qty", wc.dso,
            f"{money(wc.receivables)} ÷ {money(wc.billed_sales)} × {period.days} days"),
        row("Efficiency", "Inventory days (DIO)", "qty", wc.dio,
            f"{money(wc.inventory)} ÷ {money(wc.cogs)} × {period.days} days"),
        row("Efficiency", "Payable days (DPO)", "qty", wc.dpo,
            f"{money(wc.payables)} ÷ {money(wc.billed_purchases)} × {period.days} days"),
        row("Efficiency", "Cash conversion cycle (days)", "qty", wc.ccc, "DSO + DIO − DPO"),
        row("Efficiency", "Inventory turnover", "qty", common.turnover(wc.cogs, wc.inventory),
            f"{money(wc.cogs)} ÷ {money(wc.inventory)}"),
        row("Efficiency", "Asset turnover", "qty", common.safe_div(flows.income, pos.total_assets),
            f"{money(flows.income)} ÷ {money(pos.total_assets)}"),
        row("Leverage", "Liabilities to equity", "qty",
            common.safe_div(pos.total_liabilities, pos.net_worth),
            f"{money(pos.total_liabilities)} ÷ {money(pos.net_worth)}"),
    ]
    return ReportResult(
        id="financial-ratios",
        title="Financial Ratios",
        from_date=from_date,
        to_date=to_date,
        columns=[
            Column(key="group", label="Group"),
            Column(key="ratio", label="Ratio"),
            Column(key="value", label="Value", type="qty", type_key="kind"),
            Column(key="basis", label="Worked out as"),
        ],
        rows=rows,
        totals={
            "income": money(flows.income),
            "net_profit": money(flows.net_profit),
            "net_worth": money(pos.net_worth),
            "days_in_period": period.days,
        },
        total_types={"days_in_period": "int"},
        notes=[
            common.CURRENT_RATIO.text, common.QUICK_RATIO.text, common.CASH_RATIO.text,
            common.GROSS_MARGIN.text, common.NET_MARGIN.text, common.ROE.text, common.ROA.text,
            common.DSO.text, common.DIO.text, common.DPO.text, common.CCC.text,
            common.INVENTORY_TURNOVER.text, common.ASSET_TURNOVER.text, common.LIABILITIES_TO_EQUITY.text,
            "Balances are on the 'To' date; income, cost and profit are for the period. Returns and turnover are "
            "NOT annualised, so a part-year looks smaller than a full year.",
            "Income = income accounts; cost of goods sold = accounts of that type. Net profit = income − all "
            "expenses. Year-end closing vouchers are left out.",
            "Net worth = assets − liabilities; capital accounts (such as Shareholders Funds) count as equity, not "
            "liabilities, even where the chart files them under Liabilities.",
            "Current assets / liabilities are the cash, bank, receivable, stock, payable and tax accounts plus "
            "anything under a 'Current Assets' / 'Current Liabilities' group — loans filed under the latter count "
            "as current.",
            "Sales and purchases for DSO / DPO are invoice totals including GST (receivables and payables include "
            "it); inventory is the average of opening and closing stock. A ratio is blank when its denominator is zero.",
        ],
    )


# --- D4 Working Capital Cycle -----------------------------------------------------------


@register_report(
    id="working-capital-cycle",
    title="Working Capital Cycle",
    description="How many days cash is tied up: receivable days, inventory days, payable days and the "
    "cash conversion cycle, period by period.",
    category="Cash & liquidity",
    permission=("GL Entry", "report"),
    params=(
        Param("basis", "Period", "str", default="month", choices=common.PeriodBasis),
        Param("periods", "How many periods", "int", default=6),
        Param("to_date", "Up to", "date"),
    ),
)
async def working_capital_cycle(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    basis: str = "month",
    periods: int = 6,
    to_date: date | None = None,
) -> ReportResult:
    if not 1 <= periods <= 24:
        raise ValidationError("periods must be between 1 and 24")
    to_date = to_date or date.today()
    spans = common.trailing_periods(to_date, basis, periods)

    out, latest = [], None
    for span in spans:
        wc = await working_capital(db, company_id, span)
        latest = wc
        out.append(
            {
                "period": span.to_date,
                "receivables": money(wc.receivables),
                "inventory": money(wc.inventory),
                "payables": money(wc.payables),
                "net_working_capital": money(wc.net_working_capital),
                "dso": _r(wc.dso, "0.1"),
                "dio": _r(wc.dio, "0.1"),
                "dpo": _r(wc.dpo, "0.1"),
                "ccc": _r(wc.ccc, "0.1"),
            }
        )
    assert latest is not None
    return ReportResult(
        id="working-capital-cycle",
        title="Working Capital Cycle",
        from_date=spans[0].from_date,
        to_date=spans[-1].to_date,
        filters={"basis": basis, "periods": periods},
        columns=[
            Column(key="period", label="Period ending", type="date"),
            Column(key="receivables", label="Receivables", type="money"),
            Column(key="inventory", label="Avg inventory", type="money"),
            Column(key="payables", label="Payables", type="money"),
            Column(key="net_working_capital", label="Net working capital", type="money"),
            Column(key="dso", label="DSO (days)", type="qty"),
            Column(key="dio", label="DIO (days)", type="qty"),
            Column(key="dpo", label="DPO (days)", type="qty"),
            Column(key="ccc", label="Cash cycle (days)", type="qty"),
        ],
        rows=out,
        totals={
            "latest_dso": _r(latest.dso, "0.1"),
            "latest_dio": _r(latest.dio, "0.1"),
            "latest_dpo": _r(latest.dpo, "0.1"),
            "latest_cash_conversion_cycle": _r(latest.ccc, "0.1"),
            "latest_net_working_capital": money(latest.net_working_capital),
        },
        total_types={k: "qty" for k in ("latest_dso", "latest_dio", "latest_dpo", "latest_cash_conversion_cycle")},
        notes=[
            common.DSO.text, common.DIO.text, common.DPO.text, common.CCC.text,
            "Net working capital = receivables + average inventory − payables, all from ledger accounts.",
            "Each row uses that period's own sales, cost of goods sold and purchases and its closing balances; "
            "the newest period runs to the 'Up to' date, so a part-month is scaled by its own length.",
            "Sales and purchases are invoice totals including GST (receivables and payables include it). "
            "A business holding no stock shows 0 inventory days. A figure is blank when its denominator is zero.",
        ],
        chart=ChartHint(kind="line", x="period", y=["dso", "dio", "dpo", "ccc"]),
    )
