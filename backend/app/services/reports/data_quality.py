"""Data Quality report: master-data and document problems that make GST/TDS filings fail.

A summary of every check (count + a few examples), or — with ``check`` — the list of affected
records for one check. All checks are plain queries; nothing is guessed.
"""

import re
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import PurchaseInvoice, SalesInvoice
from app.models.accounts.invoicing import PurchaseInvoiceItem, SalesInvoiceItem
from app.models.buying import Supplier
from app.models.selling import Customer
from app.models.stock import Item
from app.schemas.report_envelope import Column, ReportResult
from app.services.reports import common
from app.services.reports.registry import Param, register_report

_GSTIN = re.compile(r"^[0-3]\d[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_PAN = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
_COMPANY_WORDS = {"pvt", "private", "ltd", "limited", "llp", "co", "company", "inc"}
_DETAIL_LIMIT = 200
_EXAMPLES = 3


@dataclass(frozen=True)
class Issue:
    label: str
    detail: str
    doctype: str | None = None
    record_id: str | None = None


@dataclass(frozen=True)
class Window:
    from_date: date
    to_date: date


@dataclass(frozen=True)
class Check:
    id: str
    title: str
    area: str
    severity: str  # Error | Warning | Info
    why: str
    run: Callable[[AsyncSession, uuid.UUID, Window], Awaitable[list[Issue]]]


def tax_id_problem(value: str | None) -> str | None:
    """None when the value is a well-formed GSTIN or PAN. Format only — the check digit and
    the registration itself are not verified."""
    v = (value or "").strip().upper()
    if _GSTIN.match(v) or _PAN.match(v):
        return None
    return f"'{v}' is not a valid GSTIN or PAN format"


def name_key(name: str) -> str:
    """Name with case, punctuation and company suffixes (Pvt, Ltd, ...) removed, so
    'Acme Pvt. Ltd.' and 'ACME Private Limited' compare equal."""
    return "".join(t for t in re.findall(r"[a-z0-9]+", name.lower()) if t not in _COMPANY_WORDS)


# --- party checks -----------------------------------------------------------------------


async def _party_missing_tax_id(db, company_id, model, name_col, doctype) -> list[Issue]:
    rows = (
        await db.execute(
            select(model.id, name_col).where(
                model.company_id == company_id,
                model.disabled.is_(False),
                func.coalesce(func.trim(model.tax_id), "") == "",
            ).order_by(name_col)
        )
    ).all()
    return [Issue(name, "No GSTIN/PAN recorded", doctype, str(i)) for i, name in rows]


async def _party_bad_tax_id(db, company_id, model, name_col, doctype) -> list[Issue]:
    rows = (
        await db.execute(
            select(model.id, name_col, model.tax_id).where(
                model.company_id == company_id,
                model.disabled.is_(False),
                func.coalesce(func.trim(model.tax_id), "") != "",
            ).order_by(name_col)
        )
    ).all()
    return [
        Issue(name, problem, doctype, str(i))
        for i, name, tax_id in rows
        if (problem := tax_id_problem(tax_id))
    ]


async def _party_duplicates(db, company_id, model, name_col, doctype) -> list[Issue]:
    rows = (
        await db.execute(
            select(model.id, name_col, model.tax_id).where(
                model.company_id == company_id, model.disabled.is_(False)
            )
        )
    ).all()
    by_name: dict[str, list] = defaultdict(list)
    by_tax: dict[str, list] = defaultdict(list)
    for i, name, tax_id in rows:
        by_name[name_key(name)].append((i, name))
        if tax_id and tax_id.strip():
            by_tax[tax_id.strip().upper()].append((i, name))
    issues, seen = [], set()
    for kind, groups in (("Similar name", by_name), ("Same GSTIN/PAN", by_tax)):
        for key, members in groups.items():
            ids = frozenset(i for i, _ in members)
            if not key or len(members) < 2 or ids in seen:
                continue
            seen.add(ids)
            issues.append(
                Issue(" / ".join(sorted(n for _, n in members)), kind, doctype, str(members[0][0]))
            )
    return sorted(issues, key=lambda x: x.label)


# --- document checks --------------------------------------------------------------------


async def _lines_without_hsn(db, company_id, w: Window, invoice, line) -> list[Issue]:
    rows = (
        await db.execute(
            select(invoice.id, invoice.name, func.count())
            .join(line, line.invoice_id == invoice.id)
            .where(
                invoice.company_id == company_id,
                invoice.docstatus == 1,
                invoice.posting_date >= w.from_date,
                invoice.posting_date <= w.to_date,
                func.coalesce(func.trim(line.hsn_sac_code), "") == "",
            )
            .group_by(invoice.id, invoice.name)
            .order_by(invoice.name)
        )
    ).all()
    doctype = "Sales Invoice" if invoice is SalesInvoice else "Purchase Invoice"
    return [Issue(name, f"{n} line(s) without HSN/SAC", doctype, str(i)) for i, name, n in rows]


async def _zero_value_invoices(db, company_id, w: Window) -> list[Issue]:
    issues = []
    for model, doctype in ((SalesInvoice, "Sales Invoice"), (PurchaseInvoice, "Purchase Invoice")):
        rows = (
            await db.execute(
                select(model.id, model.name).where(
                    model.company_id == company_id,
                    model.docstatus == 1,
                    model.is_return.is_(False),
                    model.grand_total == 0,
                    model.posting_date >= w.from_date,
                    model.posting_date <= w.to_date,
                ).order_by(model.name)
            )
        ).all()
        issues += [Issue(name, "Invoice total is zero", doctype, str(i)) for i, name in rows]
    return issues


async def _items_without_hsn(db, company_id, w) -> list[Issue]:
    rows = (
        await db.execute(
            select(Item.id, Item.item_code, Item.item_name).where(
                Item.company_id == company_id,
                Item.disabled.is_(False),
                func.coalesce(func.trim(Item.hsn_sac_code), "") == "",
            ).order_by(Item.item_code)
        )
    ).all()
    return [Issue(f"{code} — {name}", "No HSN/SAC on the item", "Item", str(i)) for i, code, name in rows]


async def _items_without_rate(db, company_id, w) -> list[Issue]:
    rows = (
        await db.execute(
            select(Item.id, Item.item_code, Item.item_name).where(
                Item.company_id == company_id,
                Item.disabled.is_(False),
                func.coalesce(Item.standard_rate, 0) == 0,
            ).order_by(Item.item_code)
        )
    ).all()
    return [Issue(f"{code} — {name}", "Default selling rate is zero", "Item", str(i)) for i, code, name in rows]


CHECKS: tuple[Check, ...] = (
    Check("customers-bad-tax-id", "Customers with a malformed GSTIN/PAN", "Customers", "Error",
          "A wrongly typed GSTIN is rejected by the GST portal and breaks GSTR-1 and e-invoicing.",
          lambda db, c, w: _party_bad_tax_id(db, c, Customer, Customer.customer_name, "Customer")),
    Check("suppliers-bad-tax-id", "Suppliers with a malformed GSTIN/PAN", "Suppliers", "Error",
          "A wrong supplier GSTIN will not match GSTR-2B, so the input credit is at risk.",
          lambda db, c, w: _party_bad_tax_id(db, c, Supplier, Supplier.supplier_name, "Supplier")),
    Check("sales-lines-no-hsn", "Sales invoice lines without HSN/SAC", "Sales invoices", "Error",
          "HSN/SAC is mandatory on tax invoices and is summarised in GSTR-1; missing codes fail the return.",
          lambda db, c, w: _lines_without_hsn(db, c, w, SalesInvoice, SalesInvoiceItem)),
    Check("purchase-lines-no-hsn", "Purchase invoice lines without HSN/SAC", "Purchase invoices", "Warning",
          "Without HSN the line cannot be matched properly against the supplier's filing in GSTR-2B.",
          lambda db, c, w: _lines_without_hsn(db, c, w, PurchaseInvoice, PurchaseInvoiceItem)),
    Check("suppliers-no-tax-id", "Suppliers with no GSTIN/PAN", "Suppliers", "Warning",
          "No GSTIN means no input credit; no PAN means TDS must be deducted at the higher rate.",
          lambda db, c, w: _party_missing_tax_id(db, c, Supplier, Supplier.supplier_name, "Supplier")),
    Check("zero-value-invoices", "Zero-value invoices", "Invoices", "Warning",
          "Usually a rate left at zero; zero invoices still use up numbers and appear in returns.",
          _zero_value_invoices),
    Check("items-no-hsn", "Items without HSN/SAC", "Items", "Warning",
          "New invoices for these items start without a tax code and have to be fixed by hand.",
          _items_without_hsn),
    Check("duplicate-customers", "Possible duplicate customers", "Customers", "Warning",
          "Split records split the ledger, the credit limit and the statements.",
          lambda db, c, w: _party_duplicates(db, c, Customer, Customer.customer_name, "Customer")),
    Check("duplicate-suppliers", "Possible duplicate suppliers", "Suppliers", "Warning",
          "Split records split payables and TDS thresholds, and can lead to double payment.",
          lambda db, c, w: _party_duplicates(db, c, Supplier, Supplier.supplier_name, "Supplier")),
    Check("customers-no-tax-id", "Customers with no GSTIN/PAN", "Customers", "Info",
          "Business customers need a GSTIN for B2B invoices; ignore this for consumers.",
          lambda db, c, w: _party_missing_tax_id(db, c, Customer, Customer.customer_name, "Customer")),
    Check("items-no-rate", "Items with a zero default selling rate", "Items", "Info",
          "Invoices for these items need the rate typed in every time.", _items_without_rate),
)
_BY_ID = {c.id: c for c in CHECKS}
_SEVERITY_ORDER = {"Error": 0, "Warning": 1, "Info": 2}


@register_report(
    id="data-quality",
    title="Data Quality",
    description="Master-data and document problems that make GST and TDS filings fail — missing or "
    "malformed GSTIN/PAN, missing HSN, duplicate parties, zero-value invoices.",
    category="Executive",
    permission=("Sales Invoice", "report"),
    params=(
        Param("check", "Show records for one check", "str", choices=tuple(_BY_ID)),
        Param("from_date", "Invoices from", "date"),
        Param("to_date", "Invoices to", "date"),
    ),
)
async def data_quality(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    check: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> ReportResult:
    to_date = to_date or date.today()
    from_date = from_date or common.indian_fy(to_date).from_date
    if from_date > to_date:
        raise ValidationError("from_date must be on or before to_date")
    window = Window(from_date, to_date)
    notes = [
        "GSTIN and PAN are checked for format only; the check digit and the live registration are not verified.",
        f"Invoice checks cover invoices dated {from_date:%d-%m-%Y} to {to_date:%d-%m-%Y}; master-data checks "
        "cover all active records.",
        "Duplicates are found by name (ignoring case, punctuation and Pvt/Ltd/Limited) or by the same GSTIN/PAN.",
    ]

    if check:
        selected = _BY_ID[check]
        issues = await selected.run(db, company_id, window)
        shown = issues[:_DETAIL_LIMIT]
        if len(issues) > _DETAIL_LIMIT:
            notes.append(f"Showing the first {_DETAIL_LIMIT} of {len(issues)} records.")
        return ReportResult(
            id="data-quality",
            title=f"Data Quality — {selected.title}",
            from_date=from_date,
            to_date=to_date,
            filters={"check": check},
            columns=[Column(key="record", label="Record"), Column(key="problem", label="Problem")],
            rows=[{"record": i.label, "problem": i.detail, "doctype": i.doctype, "record_id": i.record_id}
                  for i in shown],
            totals={"records": len(issues)},
            notes=[selected.why, *notes],
        )

    rows, errors, warnings = [], 0, 0
    for c in sorted(CHECKS, key=lambda c: _SEVERITY_ORDER[c.severity]):
        issues = await c.run(db, company_id, window)
        if not issues:
            continue
        errors += c.severity == "Error"
        warnings += c.severity == "Warning"
        rows.append(
            {
                "check_id": c.id,
                "check": c.title,
                "area": c.area,
                "severity": c.severity,
                "count": len(issues),
                "examples": "; ".join(i.label for i in issues[:_EXAMPLES]),
                "why": c.why,
            }
        )
    return ReportResult(
        id="data-quality",
        title="Data Quality",
        from_date=from_date,
        to_date=to_date,
        columns=[
            Column(key="severity", label="Severity"),
            Column(key="check", label="Problem"),
            Column(key="area", label="Area"),
            Column(key="count", label="Records", type="int"),
            Column(key="examples", label="Examples"),
            Column(key="why", label="Why it matters"),
        ],
        rows=rows,
        totals={"checks_failing": len(rows), "errors": errors, "warnings": warnings,
                "checks_run": len(CHECKS)},
        notes=["Pass check=<id> to list the affected records: " + ", ".join(c.id for c in CHECKS), *notes],
    )
