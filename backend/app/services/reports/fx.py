"""E10 Foreign Currency Exposure: open invoices in foreign currency, and the unrealised gain or loss at today's rate."""

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accounts import PurchaseInvoice, SalesInvoice
from app.models.core import Company, CurrencyExchange
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report

_DUST = Decimal("0.005")


@register_report(
    id="fx-exposure",
    title="Foreign Currency Exposure",
    description="What customers owe you and what you owe suppliers in foreign currency, at the rate it was booked and at "
    "the latest exchange rate, with the unrealised gain or loss.",
    category="Cash & liquidity",
    permission=("GL Entry", "report"),
    params=(Param("as_of", "As on", "date"),),
)
async def fx_exposure(db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None) -> ReportResult:
    as_of = as_of or date.today()
    company = await db.get(Company, company_id)
    home = company.default_currency if company else "INR"
    rate_rows = (
        await db.execute(
            select(CurrencyExchange.from_currency, CurrencyExchange.exchange_rate, CurrencyExchange.date)
            .where(CurrencyExchange.to_currency == home, CurrencyExchange.date <= as_of)
            .order_by(CurrencyExchange.date, CurrencyExchange.creation)
        )
    ).all()
    latest = {c: (Decimal(rate), day) for c, rate, day in rate_rows}  # later rows overwrite earlier ones

    groups: dict[tuple[str, str], dict] = defaultdict(lambda: {"n": 0, "foreign": ZERO, "booked": ZERO})
    for side, model in (("Receivable", SalesInvoice), ("Payable", PurchaseInvoice)):
        for inv in (
            await db.execute(
                select(model).where(
                    model.company_id == company_id, model.docstatus == 1, model.currency != home, model.outstanding_amount > _DUST,
                    model.posting_date <= as_of,
                )
            )
        ).scalars():
            booked = Decimal(inv.outstanding_amount)  # outstanding is kept in company currency
            rate = Decimal(inv.conversion_rate)
            g = groups[(inv.currency, side)]
            g["n"] += 1
            g["booked"] += booked
            g["foreign"] += booked / rate if rate else ZERO
    rows, gain_total, missing = [], ZERO, 0
    for (currency, side), g in sorted(groups.items(), key=lambda kv: (kv[0][1] != "Receivable", kv[0][0])):
        rate, rate_date = latest.get(currency, (None, None))
        now = None if rate is None else g["foreign"] * rate
        gain = None if now is None else (now - g["booked"] if side == "Receivable" else g["booked"] - now)
        if gain is None:
            missing += 1
        else:
            gain_total += gain
        rows.append(
            {
                "currency": currency, "side": side, "invoices": g["n"], "foreign_amount": money(g["foreign"]),
                "booked_rate": money(g["booked"] / g["foreign"]) if g["foreign"] else None, "booked_value": money(g["booked"]),
                "current_rate": None if rate is None else rate, "rate_date": rate_date,
                "current_value": None if now is None else money(now), "unrealised_gain_loss": None if gain is None else money(gain),
                "note": "No exchange rate on or before this date" if rate is None else None,
            }
        )
    net: dict[str, Decimal] = defaultdict(Decimal)
    for (currency, side), g in groups.items():
        net[currency] += g["foreign"] if side == "Receivable" else -g["foreign"]
    return ReportResult(
        id="fx-exposure",
        title="Foreign Currency Exposure",
        as_of=as_of,
        columns=[
            Column(key="currency", label="Currency"),
            Column(key="side", label="Owed"),
            Column(key="invoices", label="Open invoices", type="int"),
            Column(key="foreign_amount", label="Amount in currency", type="money"),
            Column(key="booked_rate", label="Average booked rate", type="qty"),
            Column(key="booked_value", label="Value when booked", type="money"),
            Column(key="current_rate", label="Latest rate", type="qty"),
            Column(key="rate_date", label="Rate dated", type="date"),
            Column(key="current_value", label="Value at latest rate", type="money"),
            Column(key="unrealised_gain_loss", label="Unrealised gain (loss)", type="money"),
            Column(key="note", label="Note"),
        ],
        rows=rows,
        totals={
            "currencies": len({k[0] for k in groups}), "open_invoices": sum(g["n"] for g in groups.values()),
            "unrealised_gain_loss": money(gain_total), "rows_without_rate": missing, "company_currency": home,
            **{f"net_exposure_{c.lower()}": money(v) for c, v in sorted(net.items())},
        },
        total_types={"currencies": "int", "open_invoices": "int", "rows_without_rate": "int", "company_currency": "text"},
        notes=[
            f"Open submitted sales and purchase invoices whose currency differs from the company currency ({home}). The amount in "
            "currency = the unpaid balance in company currency ÷ the invoice's booking rate; value at latest rate = that amount × "
            "the latest exchange rate on or before the date (from the exchange-rate list).",
            "Unrealised gain or loss: for what customers owe you, value at latest rate minus value when booked; for what you owe "
            "suppliers, the reverse (a weaker home currency makes a payable cost more, a loss). Rows with no exchange rate are "
            "listed but not valued.",
            "Net exposure per currency (in that currency) = receivables − payables: positive means you gain if it strengthens. Foreign "
            "currency bank balances and advances are not included, and the loss or gain is not posted to the ledger by this report.",
        ],
        chart=ChartHint(kind="bar", x="currency", y=["booked_value", "current_value"]),
    )
