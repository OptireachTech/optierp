"""GST summary: output tax vs input credit by month, taken straight from the GSTR-3B calculation."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services import gst_returns, gst_settings
from app.services.accounts_common import get_company
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report


def _heads(row) -> Decimal:
    return row.igst + row.cgst + row.sgst + row.cess


@register_report(
    id="gst-liability-vs-itc",
    title="GST Liability vs Input Credit",
    description="Month by month: GST charged on sales, input credit on purchases, and the net you "
    "pay — the same figures GSTR-3B will show.",
    category="Statutory",
    permission=("Sales Invoice", "report"),
    params=(
        Param("to_date", "Up to month containing", "date"),
        Param("months", "Months", "int", default=6),
    ),
)
async def gst_liability_vs_itc(
    db: AsyncSession, company_id: uuid.UUID, *, to_date: date | None = None, months: int = 6
) -> ReportResult:
    to_date = to_date or date.today()
    if not 1 <= months <= 24:
        raise ValidationError("months must be between 1 and 24")
    if await gst_settings.is_composition(db, company_id):
        raise ValidationError(
            "This company is registered under the composition scheme — it pays a flat tax on turnover "
            "(CMP-08 / GSTR-4) and has no input credit, so this report does not apply.",
            code="ERR_COMPOSITION",
        )
    company = await get_company(db, company_id)

    # Oldest month first.
    first = _month_back(to_date, months - 1)
    periods = [common.month_of(m) for m in common.month_starts(common.Period(first, to_date))]

    rows, tot_output, tot_itc, tot_net = [], ZERO, ZERO, ZERO
    for p in periods:
        r = await gst_returns.gstr3b(db, company, from_date=p.from_date, to_date=p.to_date)
        by_label = {row.label[:3]: row for row in r.outward}
        output = _heads(by_label["(a)"]) + _heads(by_label["(b)"]) + _heads(by_label["(d)"])
        itc = sum((_heads(row) for row in r.itc), ZERO)
        net = r.net_tax_payable
        tot_output += output
        tot_itc += itc
        tot_net += _heads(net)
        rows.append(
            {
                "month": p.from_date,
                "taxable_value": money(by_label["(a)"].taxable_value),
                "output_tax": money(output),
                "itc_claimed": money(itc),
                "net_payable": money(_heads(net)),
                "itc_pct_of_output": _pct(common.pct(itc, output)),
                "net_igst": money(net.igst),
                "net_cgst": money(net.cgst),
                "net_sgst": money(net.sgst),
                "net_cess": money(net.cess),
            }
        )
    return ReportResult(
        id="gst-liability-vs-itc",
        title="GST Liability vs Input Credit",
        from_date=periods[0].from_date,
        to_date=periods[-1].to_date,
        filters={"months": months},
        columns=[
            Column(key="month", label="Month", type="date"),
            Column(key="taxable_value", label="Taxable sales", type="money"),
            Column(key="output_tax", label="GST on sales", type="money"),
            Column(key="itc_claimed", label="Input credit", type="money"),
            Column(key="net_payable", label="Net payable", type="money"),
            Column(key="itc_pct_of_output", label="Credit as % of tax", type="percent"),
            Column(key="net_igst", label="IGST", type="money"),
            Column(key="net_cgst", label="CGST", type="money"),
            Column(key="net_sgst", label="SGST", type="money"),
            Column(key="net_cess", label="Cess", type="money"),
        ],
        rows=rows,
        totals={
            "total_output_tax": money(tot_output),
            "total_itc": money(tot_itc),
            "total_net_payable": money(tot_net),
            "itc_pct_of_output": _pct(common.pct(tot_itc, tot_output)),
        },
        total_types={"itc_pct_of_output": "percent"},
        notes=[
            "Computed by the same routine as GSTR-3B: GST on sales = outward taxable (3.1a) + zero-rated with "
            "payment (3.1b) + reverse charge (3.1d); input credit = eligible ITC (section 4); "
            "net payable = GST on sales − input credit.",
            "A negative net payable means credit is left over and carries forward.",
            "Net payable is split by tax head (IGST / CGST / SGST / Cess) before any set-off between heads, "
            "which the GST portal applies when you pay.",
            "Input credit here is what the books claim; matching it to GSTR-2B is a separate check (ITC at Risk).",
        ],
        chart=ChartHint(kind="bar", x="month", y=["output_tax", "itc_claimed"]),
    )


def _month_back(d: date, months: int) -> date:
    index = d.year * 12 + (d.month - 1) - months
    return date(index // 12, index % 12 + 1, 1)


def _pct(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)
