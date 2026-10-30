"""Questions OptiERP cannot answer because the data is not recorded.

The assistant should say "I don't track X yet" rather than approximate (see
docs/REPORTS_CATALOGUE_AND_GAPS.md §2). Whether to start capturing any of these is a product
decision, not something a report can fix.
"""

from dataclasses import dataclass

from app.schemas.report_envelope import ReportResult


@dataclass(frozen=True)
class NotTracked:
    id: str
    title: str
    reason: str


NOT_TRACKED: dict[str, NotTracked] = {
    t.id: t
    for t in (
        NotTracked(
            "sales-rep-performance",
            "Sales rep performance and commissions",
            "Invoices and orders are not linked to a sales person, so sales cannot be "
            "attributed to individuals.",
        ),
        NotTracked(
            "project-profitability",
            "Project profitability and utilisation",
            "Projects and timesheets are not tracked.",
        ),
        NotTracked(
            "payroll-headcount",
            "Headcount, payroll cost and attrition",
            "HR and payroll are not tracked.",
        ),
        NotTracked(
            "lead-funnel",
            "Lead funnel and win rate",
            "CRM leads and opportunities are not tracked. Quotation-to-order conversion is "
            "available separately.",
        ),
        NotTracked(
            "e-invoice-status",
            "E-invoice and e-way bill status register",
            "OptiERP can produce the e-invoice and e-way bill JSON for an invoice, but the IRN, QR code and e-way bill "
            "number the government portal returns are not stored, so there is no record of which invoices have been "
            "registered, which failed and which are pending.",
        ),
        NotTracked(
            "batch-wise-stock",
            "Stock quantity and value by batch",
            "A batch is only a label on a stock line; no balance is kept per batch. Batch expiry dates "
            "are available, but not how much of an item is in each batch.",
        ),
        NotTracked(
            "pos-shift-reports",
            "Cashier, shift and till reports",
            "Point-of-sale is not tracked.",
        ),
    )
}


def not_tracked_result(topic: NotTracked) -> ReportResult:
    return ReportResult(
        id=topic.id,
        title=topic.title,
        status="not_tracked",
        notes=[f"Not tracked: {topic.reason}"],
    )
