"""Compliance reports: I3 HSN-wise & Rate-wise Summary, I7 TDS Default Watch and I11 Statutory Due-Date Calendar."""

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import PurchaseInvoice, PurchaseInvoiceItem, SalesInvoice, SalesInvoiceItem
from app.models.buying import Supplier
from app.schemas.report_envelope import ChartHint, Column, ReportResult
from app.services.accounts_common import _hsn_rates
from app.services.reports import common
from app.services.reports.common import ZERO, money
from app.services.reports.itc import valid_gstin
from app.services.reports.registry import Param, register_report
from app.services.reports.tds import challan_due, tds_payable_vs_deposited

HUNDRED = Decimal(100)
_NO_HSN = "(No HSN / SAC code)"


def _round(value: Decimal | None) -> Decimal | None:
    return None if value is None else money(value)


def _period(from_date: date | None, to_date: date | None) -> tuple[date, date]:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    return from_date, to_date


# --- I3 HSN-wise & Rate-wise Summary ---------------------------------------------------------


@register_report(
    id="hsn-summary",
    title="HSN-wise & Rate-wise Summary",
    description="Sales or purchases grouped by HSN / SAC code or by GST rate, with the taxable value and the tax at the "
    "rate in the HSN master — to check your HSN table before filing and to spot lines with no code.",
    category="Statutory",
    permission=("Sales Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("side", "Show", "str", default="sales", choices=("sales", "purchase")),
        Param("view", "Group by", "str", default="hsn", choices=("hsn", "rate")),
    ),
)
async def hsn_summary(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None,
    side: str = "sales", view: str = "hsn",
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    if side not in ("sales", "purchase") or view not in ("hsn", "rate"):
        raise ValidationError("side must be sales or purchase, and view hsn or rate")
    invoice, line = (SalesInvoice, SalesInvoiceItem) if side == "sales" else (PurchaseInvoice, PurchaseInvoiceItem)
    found = (
        await db.execute(
            select(line.hsn_sac_code, func.coalesce(func.sum(line.qty), 0), func.coalesce(func.sum(line.base_net_amount), 0),
                   func.count(func.distinct(invoice.id)), func.count())
            .join(invoice, invoice.id == line.invoice_id)
            .where(invoice.company_id == company_id, invoice.docstatus == 1, invoice.is_opening.is_(False),
                   invoice.posting_date >= from_date, invoice.posting_date <= to_date)
            .group_by(line.hsn_sac_code)
        )
    ).all()
    codes = {c for c, *_ in found if c}
    rates = await _hsn_rates(db, codes)

    by_hsn = []
    for code, qty, taxable, invoices, lines in found:
        rate = rates.get(code) if code else None
        taxable = Decimal(taxable)
        by_hsn.append({"hsn": code or _NO_HSN, "qty": Decimal(qty), "taxable_value": taxable, "rate": rate,
                       "tax": None if rate is None else taxable * rate / HUNDRED, "invoices": int(invoices), "lines": int(lines)})
    total_taxable = sum((r["taxable_value"] for r in by_hsn), ZERO)
    total_tax = sum((r["tax"] for r in by_hsn if r["tax"] is not None), ZERO)
    unknown = sum((r["taxable_value"] for r in by_hsn if r["rate"] is None), ZERO)

    if view == "rate":
        groups: dict[Decimal | None, dict] = defaultdict(lambda: {"taxable": ZERO, "tax": ZERO, "codes": 0, "lines": 0})
        for r in by_hsn:
            g = groups[r["rate"]]
            g["taxable"] += r["taxable_value"]
            g["tax"] += r["tax"] or ZERO
            g["codes"] += 1
            g["lines"] += r["lines"]
        rows = [
            {"rate": "Not in HSN master" if rate is None else f"{rate.normalize():f}%", "hsn_codes": g["codes"], "lines": g["lines"],
             "taxable_value": money(g["taxable"]), "tax": None if rate is None else money(g["tax"]),
             "share_pct": _round(common.pct(g["taxable"], total_taxable))}
            for rate, g in sorted(groups.items(), key=lambda kv: (kv[0] is None, kv[0] or ZERO))
        ]
        columns = [
            Column(key="rate", label="GST rate"),
            Column(key="hsn_codes", label="HSN codes", type="int"),
            Column(key="lines", label="Invoice lines", type="int"),
            Column(key="taxable_value", label="Taxable value", type="money"),
            Column(key="tax", label="Tax at master rate", type="money"),
            Column(key="share_pct", label="Share of taxable value", type="percent"),
        ]
    else:
        rows = [
            {"hsn": r["hsn"], "digits": len(r["hsn"]) if r["hsn"] != _NO_HSN else None, "qty": r["qty"],
             "rate": None if r["rate"] is None else f"{r['rate'].normalize():f}%", "taxable_value": money(r["taxable_value"]),
             "tax": None if r["tax"] is None else money(r["tax"]), "invoices": r["invoices"], "lines": r["lines"],
             "issue": ("No HSN / SAC code on these lines" if r["hsn"] == _NO_HSN
                       else "Code not found in the HSN master" if r["rate"] is None else None)}
            for r in sorted(by_hsn, key=lambda r: (r["hsn"] == _NO_HSN, -r["taxable_value"], r["hsn"]))
        ]
        columns = [
            Column(key="hsn", label="HSN / SAC"),
            Column(key="digits", label="Digits", type="int"),
            Column(key="qty", label="Quantity", type="qty"),
            Column(key="rate", label="GST rate"),
            Column(key="taxable_value", label="Taxable value", type="money"),
            Column(key="tax", label="Tax at master rate", type="money"),
            Column(key="invoices", label="Invoices", type="int"),
            Column(key="lines", label="Lines", type="int"),
            Column(key="issue", label="Issue"),
        ]
    return ReportResult(
        id="hsn-summary",
        title="HSN-wise & Rate-wise Summary",
        from_date=from_date,
        to_date=to_date,
        filters={"side": side, "view": view},
        columns=columns,
        rows=rows,
        totals={"hsn_codes": len(codes), "taxable_value": money(total_taxable), "tax_at_master_rate": money(total_tax),
                "taxable_without_rate": money(unknown), "lines_without_hsn": sum(r["lines"] for r in by_hsn if r["hsn"] == _NO_HSN)},
        total_types={"hsn_codes": "int", "lines_without_hsn": "int"},
        notes=[
            f"Submitted {side} invoices dated in the period (credit and debit notes net off). Taxable value is pre-tax in company "
            "currency; the HSN / SAC code is the one saved on each invoice line.",
            "Tax at master rate = taxable value × the GST rate for that code in the HSN master. It is a check figure: the tax "
            "actually charged on an invoice (exemptions, composition, reverse charge, mixed rates) can differ, and GSTR-1 "
            "table 12 uses the tax charged. A code with several rates in the master uses the most common.",
            "Lines with no code, or a code the master does not know, are listed so they can be fixed before filing. Required "
            "digits depend on turnover (4, 6 or 8); the digit count is shown, not enforced.",
        ],
        chart=ChartHint(kind="bar", x="rate" if view == "rate" else "hsn", y=["taxable_value"]),
    )


# --- I7 TDS Default Watch --------------------------------------------------------------------


@register_report(
    id="tds-default-watch",
    title="TDS Default Watch",
    description="Suppliers you have paid heavily without deducting TDS, and suppliers with no PAN on record (a higher rate "
    "applies) — what tends to bring a notice.",
    category="Statutory",
    permission=("Purchase Invoice", "report"),
    params=(
        Param("from_date", "From", "date"),
        Param("to_date", "To", "date"),
        Param("annual_threshold", "Flag billing above (₹)", "decimal", default=100000),
        Param("show_all", "Show suppliers with no flag too", "bool", default=False),
    ),
)
async def tds_default_watch(
    db: AsyncSession, company_id: uuid.UUID, *, from_date: date | None = None, to_date: date | None = None,
    annual_threshold: Decimal | int = 100000, show_all: bool = False,
) -> ReportResult:
    from_date, to_date = _period(from_date, to_date)
    threshold = Decimal(annual_threshold)
    if threshold <= ZERO:
        raise ValidationError("annual_threshold must be greater than zero")
    invoice = PurchaseInvoice
    found = (
        await db.execute(
            select(Supplier.id, Supplier.supplier_name, Supplier.tax_id, func.count(),
                   func.coalesce(func.sum(invoice.base_net_total), 0), func.coalesce(func.sum(invoice.tax_withholding_amount), 0))
            .join(Supplier, Supplier.id == invoice.supplier_id)
            .where(invoice.company_id == company_id, invoice.docstatus == 1, invoice.is_opening.is_(False),
                   invoice.is_return.is_(False), invoice.posting_date >= from_date, invoice.posting_date <= to_date)
            .group_by(Supplier.id, Supplier.supplier_name, Supplier.tax_id)
        )
    ).all()
    rows, counts = [], {"no_pan": 0, "no_tds": 0}
    for supplier_id, name, tax_id, bills, billed, tds in found:
        billed, tds = Decimal(billed), Decimal(tds)
        pan = (tax_id or "").strip()[2:12].upper() if valid_gstin(tax_id) else None
        flags = []
        if pan is None:
            flags.append("No PAN on record (higher TDS rate applies)")
            counts["no_pan"] += 1
        if billed >= threshold and tds <= ZERO:
            flags.append(f"Billed above {money(threshold)} with no TDS deducted")
            counts["no_tds"] += 1
        if not flags and not show_all:
            continue
        rows.append(
            {"supplier_id": str(supplier_id), "supplier": name, "gstin": tax_id, "pan": pan, "bills": int(bills),
             "billed": money(billed), "tds_deducted": money(tds),
             "effective_rate_pct": _round(common.pct(tds, billed)), "flags": "; ".join(flags) or None}
        )
    rows.sort(key=lambda r: (-r["billed"], r["supplier"]))
    return ReportResult(
        id="tds-default-watch",
        title="TDS Default Watch",
        from_date=from_date,
        to_date=to_date,
        filters={"annual_threshold": str(threshold), "show_all": show_all},
        columns=[
            Column(key="supplier", label="Supplier"),
            Column(key="gstin", label="GSTIN"),
            Column(key="pan", label="PAN (from GSTIN)"),
            Column(key="bills", label="Bills", type="int"),
            Column(key="billed", label="Billed (before tax)", type="money"),
            Column(key="tds_deducted", label="TDS deducted", type="money"),
            Column(key="effective_rate_pct", label="Effective rate", type="percent"),
            Column(key="flags", label="Flags"),
        ],
        rows=rows,
        totals={"suppliers_listed": len(rows), "without_pan": counts["no_pan"], "billed_without_tds": counts["no_tds"],
                "total_billed": money(sum((r["billed"] for r in rows), ZERO)), "total_tds": money(sum((r["tds_deducted"] for r in rows), ZERO))},
        total_types={"suppliers_listed": "int", "without_pan": "int", "billed_without_tds": "int"},
        notes=[
            "Submitted purchase invoices in the period, before tax, with the TDS deducted on them. OptiERP keeps no separate PAN "
            "field, so PAN is read from characters 3 to 12 of a supplier's GSTIN; a supplier with no valid GSTIN is treated as having "
            "no PAN on record, which is a flag because TDS must then be deducted at the higher rate (Section 206AA).",
            "'Billed with no TDS' = billing at or above the threshold you set and nothing deducted. Whether TDS was actually due "
            "depends on the nature of the payment (section, single-bill and annual limits, lower-deduction certificates, "
            "payments to companies or individuals), which is not recorded against suppliers, so treat flags as questions for your CA.",
            "Most billing first.",
        ],
    )


# --- I11 Statutory Due-Date Calendar ---------------------------------------------------------

_QUARTER_RETURNS = ((7, 31, "Q1 (Apr-Jun)"), (10, 31, "Q2 (Jul-Sep)"), (1, 31, "Q3 (Oct-Dec)"), (5, 31, "Q4 (Jan-Mar)"))
_ADVANCE_TAX = ((6, 15, "15%"), (9, 15, "45%"), (12, 15, "75%"), (3, 15, "100%"))
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def _months_between(start: date, end: date):
    cur = start.replace(day=1)
    while cur <= end:
        yield cur
        cur = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)


@register_report(
    id="statutory-calendar",
    title="Statutory Due-Date Calendar",
    description="GST, TDS and income-tax deadlines in the weeks around today, with the TDS you still owe, so nothing is missed.",
    category="Statutory",
    permission=("GL Entry", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("days_ahead", "Look ahead (days)", "int", default=60),
        Param("days_back", "Look back for overdue (days)", "int", default=30),
    ),
)
async def statutory_calendar(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date | None = None, days_ahead: int = 60, days_back: int = 30,
) -> ReportResult:
    as_of = as_of or date.today()
    if not 1 <= days_ahead <= 400 or not 0 <= days_back <= 400:
        raise ValidationError("days_ahead must be 1 to 400 and days_back 0 to 400")
    lo, hi = as_of - timedelta(days=days_back), as_of + timedelta(days=days_ahead)
    entries: list[dict] = []

    def add(due: date, area: str, what: str, consequence: str, amount: Decimal | None = None, key: str | None = None) -> None:
        if lo <= due <= hi:
            entries.append({"due_date": due, "area": area, "obligation": what, "amount": None if amount is None else money(amount),
                            "consequence": consequence, "obligation_key": key, "filed": None})

    for month in _months_between(lo - timedelta(days=62), hi):
        previous = date(month.year - (month.month == 1), (month.month - 2) % 12 + 1, 1)
        period = f"{_MONTHS[previous.month - 1]} {previous.year}"
        add(month.replace(day=7), "TDS / TCS", f"Deposit TDS / TCS deducted in {period}",
            "Interest at 1.5% a month on the tax; disallowance of 30% of the expense if deposited after the due date")
        add(month.replace(day=11), "GST", f"GSTR-1 for {period} (monthly filers)", "Late fee per day, and the buyer's credit is delayed",
            key=f"GSTR1:{previous:%Y-%m}")
        add(month.replace(day=20), "GST", f"GSTR-3B for {period} (monthly filers)", "Late fee per day and 18% a year interest on tax paid late",
            key=f"GSTR3B:{previous:%Y-%m}")
    for year in range(lo.year, hi.year + 1):
        for number, (m, d, quarter) in enumerate(_QUARTER_RETURNS, start=1):
            fy_start = year if number <= 2 else year - 1
            add(date(year, m, d), "TDS", f"TDS return {quarter}", "Late fee of ₹200 a day (Section 234E) up to the TDS amount",
                key=f"TDSRET:{fy_start}-Q{number}")
        for m, d, share in _ADVANCE_TAX:
            add(date(year, m, d), "Income tax", f"Advance tax instalment: {share} of the year's tax", "Interest under Sections 234B and 234C")
        add(date(year, 7, 31), "Income tax", "Income-tax return (individuals and firms not needing audit)", "Late fee under Section 234F and interest")
        add(date(year, 9, 30), "Income tax", "Tax audit report (Section 44AB)", "Penalty up to 0.5% of turnover, maximum ₹1.5 lakh")
        add(date(year, 10, 31), "Income tax", "Income-tax return (companies and audit cases)", "Late fee under Section 234F and interest")

    owed = await tds_payable_vs_deposited(db, company_id, as_of=as_of)
    for r in owed.rows:
        due = challan_due(r["month"])
        if due < lo and r["unpaid"] > ZERO:
            due = lo  # still owed from before the look-back window: show it as overdue, not hidden
        add(due, "TDS / TCS", f"TDS still to deposit for {r['month']:%B %Y} ({r['sections']})",
            "Interest at 1.5% a month; expense disallowed", amount=r["unpaid"])

    # Returns someone marked filed (Settings → Reminders → Returns filed, or "Mark filed" on a reminder).
    from app.services.reminders.filing import marks as filing_marks  # noqa: PLC0415

    filed = await filing_marks(db, company_id, [e["obligation_key"] for e in entries if e["obligation_key"]])
    for e in entries:
        left = (e["due_date"] - as_of).days
        e["days_left"] = left
        mark = filed.get(e["obligation_key"]) if e["obligation_key"] else None
        if mark is not None:
            e["status"] = "Filed"
            e["filed"] = f"{mark.filed_on:%d %b %Y}" + (f" · {mark.reference}" if mark.reference else "")
        else:
            e["status"] = "Overdue" if left < 0 else "Due within 7 days" if left <= 7 else "Upcoming"
    entries.sort(key=lambda e: (e["due_date"], e["area"], e["obligation"]))
    return ReportResult(
        id="statutory-calendar",
        title="Statutory Due-Date Calendar",
        as_of=as_of,
        filters={"days_ahead": days_ahead, "days_back": days_back},
        columns=[
            Column(key="due_date", label="Due date", type="date"),
            Column(key="days_left", label="Days left", type="int"),
            Column(key="status", label="Status"),
            Column(key="area", label="Area"),
            Column(key="obligation", label="What is due"),
            Column(key="amount", label="Amount owed", type="money"),
            Column(key="consequence", label="If missed"),
            Column(key="filed", label="Filed (date · ARN)"),
        ],
        rows=entries,
        totals={"deadlines": len(entries), "overdue": sum(1 for e in entries if e["status"] == "Overdue"),
                "due_within_7_days": sum(1 for e in entries if e["status"] == "Due within 7 days"),
                "tds_still_to_deposit": money(sum((e["amount"] for e in entries if e["amount"] is not None), ZERO))},
        total_types={"deadlines": "int", "overdue": "int", "due_within_7_days": "int"},
        notes=[
            "A rule-based calendar of the usual Indian deadlines (monthly GST for monthly filers, TDS payment on the 7th, quarterly "
            "TDS returns, advance tax on 15 Jun / Sep / Dec / Mar, income-tax return and audit dates). It does not know your "
            "registrations: QRMP or composition filers, extensions notified by the government, and holidays are not applied.",
            "Rows with an amount are TDS you have deducted but not yet deposited, from the TDS Payable report; the others show no "
            "amount because the tax to pay for GST and income tax is computed in the GST and tax workspaces.",
            "The 'if missed' column is a summary of the main consequence; rates and limits change, so confirm with your CA. "
            "Company law (ROC) and PF / ESI dates are not included here.",
            "GST and TDS returns show 'Filed' once someone marks them filed (Settings → Reminders → Returns filed); that also "
            "stops their reminders. Nothing is fetched from the GST or TRACES portals.",
        ],
    )
