"""Forward-looking reports: expected collections, the 13-week cash forecast, stock cover, budget run-rate.

These are rule-based, never statistical models. Every assumption (a customer's usual delay, a what-if
shift, what is left out) is returned in the report's ``notes`` next to the numbers, so a reader can
check them and an assistant can quote them.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.models.accounts import (
    Account, GLEntry, PaymentEntry, PaymentEntryReference, PurchaseInvoice, SalesInvoice,
)
from app.models.selling import Customer
from app.schemas.report_envelope import ChartHint, Column, DrillLink, ReportResult
from app.services.reports import commitments
from app.services.reports.common import ZERO, money
from app.services.reports.registry import Param, register_report
from app.services.reports.tds import tds_payable_vs_deposited

# How far back a customer's payments are looked at to learn how late they usually pay.
HISTORY_DAYS = 365
MAX_WEEKS = 52
_DELAY_RANGE = (-60, 180)


def _whole_days(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _check_what_if(weeks: int, extra_delay_days: int) -> None:
    if not 1 <= weeks <= MAX_WEEKS:
        raise ValidationError(f"weeks must be between 1 and {MAX_WEEKS}")
    low, high = _DELAY_RANGE
    if not low <= extra_delay_days <= high:
        raise ValidationError(f"extra_delay_days must be between {low} and {high}")


# --- customers' payment habits -------------------------------------------------------------


@dataclass(frozen=True)
class PaymentHabit:
    delay_days: Decimal  # average days after the due date the money actually arrived (negative = early)
    payments: int  # how many invoice settlements the average rests on
    amount: Decimal


async def payment_habits(
    db: AsyncSession, company_id: uuid.UUID, as_of: date
) -> tuple[dict[uuid.UUID, PaymentHabit], PaymentHabit | None]:
    """Each customer's amount-weighted delay between an invoice's due date and the receipt that settled it,
    over the last ``HISTORY_DAYS``; and the same figure for all customers together (None when nobody has paid)."""
    delay = PaymentEntry.posting_date - func.coalesce(SalesInvoice.due_date, SalesInvoice.posting_date)
    allocated = PaymentEntryReference.allocated_amount
    rows = (
        await db.execute(
            select(
                SalesInvoice.customer_id,
                func.sum(allocated * delay),
                func.sum(allocated),
                func.count(),
            )
            .select_from(PaymentEntryReference)
            .join(PaymentEntry, PaymentEntry.id == PaymentEntryReference.payment_entry_id)
            .join(SalesInvoice, SalesInvoice.id == PaymentEntryReference.reference_id)
            .where(
                PaymentEntry.company_id == company_id,
                PaymentEntry.docstatus == 1,
                PaymentEntry.payment_type == "Receive",
                PaymentEntry.posting_date <= as_of,
                PaymentEntry.posting_date >= as_of - timedelta(days=HISTORY_DAYS),
                PaymentEntryReference.reference_doctype == "Sales Invoice",
                allocated > 0,
                SalesInvoice.company_id == company_id,
                SalesInvoice.docstatus == 1,
                SalesInvoice.is_return.is_(False),
            )
            .group_by(SalesInvoice.customer_id)
        )
    ).all()

    habits: dict[uuid.UUID, PaymentHabit] = {}
    weighted_all = amount_all = ZERO
    count_all = 0
    for customer_id, weighted, amount, n in rows:
        weighted, amount = Decimal(weighted), Decimal(amount)
        habits[customer_id] = PaymentHabit(weighted / amount, n, amount)
        weighted_all += weighted
        amount_all += amount
        count_all += n
    overall = PaymentHabit(weighted_all / amount_all, count_all, amount_all) if amount_all else None
    return habits, overall


# --- expected receipts ---------------------------------------------------------------------


@dataclass
class CustomerForecast:
    customer_id: uuid.UUID
    name: str
    outstanding: Decimal = ZERO
    overdue: Decimal = ZERO  # already past its due date today
    in_horizon: Decimal = ZERO
    later: Decimal = ZERO
    delay_days: Decimal = ZERO  # as applied (before the what-if shift)
    basis: str = "due date"
    payments: int = 0


@dataclass
class ReceiptsForecast:
    as_of: date
    weeks: int
    extra_delay_days: int
    weekly: list[Decimal]
    invoices: list[int]
    later: Decimal
    later_invoices: int
    overdue_in_first_week: Decimal
    customers: list[CustomerForecast] = field(default_factory=list)
    company_delay: Decimal | None = None

    @property
    def outstanding(self) -> Decimal:
        return sum(self.weekly, ZERO) + self.later

    def week_start(self, k: int) -> date:
        return self.as_of + timedelta(days=7 * k)


async def receipts_forecast(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    as_of: date,
    weeks: int,
    extra_delay_days: int = 0,
) -> ReceiptsForecast:
    """Each open sales invoice is expected on its due date plus its customer's usual delay plus the what-if
    shift; money already overdue is placed in the first week (it can only arrive from now on)."""
    habits, overall = await payment_habits(db, company_id, as_of)

    due = func.coalesce(SalesInvoice.due_date, SalesInvoice.posting_date)
    rows = (
        await db.execute(
            select(
                Customer.id, Customer.customer_name, due,
                func.sum(SalesInvoice.outstanding_amount), func.count(),
            )
            .join(Customer, Customer.id == SalesInvoice.customer_id)
            .where(
                SalesInvoice.company_id == company_id,
                SalesInvoice.docstatus == 1,
                SalesInvoice.outstanding_amount > 0,
            )
            .group_by(Customer.id, Customer.customer_name, due)
            .order_by(Customer.customer_name, due)
        )
    ).all()

    result = ReceiptsForecast(
        as_of=as_of, weeks=weeks, extra_delay_days=extra_delay_days,
        weekly=[ZERO] * weeks, invoices=[0] * weeks, later=ZERO, later_invoices=0,
        overdue_in_first_week=ZERO,
        company_delay=None if overall is None else overall.delay_days,
    )
    by_customer: dict[uuid.UUID, CustomerForecast] = {}
    for customer_id, name, due_date, amount, n in rows:
        amount = Decimal(amount)
        c = by_customer.get(customer_id)
        if c is None:
            habit = habits.get(customer_id)
            if habit is not None:
                c = CustomerForecast(customer_id, name, delay_days=habit.delay_days,
                                     basis="own payments", payments=habit.payments)
            elif overall is not None:
                c = CustomerForecast(customer_id, name, delay_days=overall.delay_days,
                                     basis="company average", payments=0)
            else:
                c = CustomerForecast(customer_id, name)
            by_customer[customer_id] = c

        expected = due_date + timedelta(days=_whole_days(c.delay_days) + extra_delay_days)
        already_late = expected < as_of
        if already_late:
            expected = as_of
        if due_date < as_of:
            c.overdue += amount
        c.outstanding += amount

        index = (expected - as_of).days // 7
        if index >= weeks:
            result.later += amount
            result.later_invoices += n
            c.later += amount
        else:
            result.weekly[index] += amount
            result.invoices[index] += n
            c.in_horizon += amount
            if already_late:
                result.overdue_in_first_week += amount
    result.customers = sorted(by_customer.values(), key=lambda c: (-c.outstanding, c.name))
    return result


def _delay_note(f: ReceiptsForecast) -> str:
    if f.company_delay is None:
        return (f"No customer payments in the last {HISTORY_DAYS} days, so every invoice is expected on its due date.")
    return (
        f"Customers who have paid before use their own average delay (over the last {HISTORY_DAYS} days, weighted "
        f"by amount); the rest use the company average of {_whole_days(f.company_delay)} day(s)."
    )


# --- B16 Receivables Forecast ---------------------------------------------------------------


@register_report(
    id="receivables-forecast",
    title="Receivables Forecast",
    description="When the money customers owe is likely to arrive, week by week, based on how late each "
    "customer has actually paid in the past. Optional: delay every collection by N days to test a worse case.",
    category="Cash & liquidity",
    permission=("Sales Invoice", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("weeks", "Weeks ahead", "int", default=13),
        Param("extra_delay_days", "What-if: delay all collections by (days)", "int", default=0),
        Param("view", "Show", "str", default="week", choices=("week", "customer")),
    ),
)
async def receivables_forecast(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    as_of: date | None = None,
    weeks: int = 13,
    extra_delay_days: int = 0,
    view: str = "week",
) -> ReportResult:
    as_of = as_of or date.today()
    _check_what_if(weeks, extra_delay_days)
    f = await receipts_forecast(db, company_id, as_of=as_of, weeks=weeks, extra_delay_days=extra_delay_days)

    if view == "customer":
        rows = [
            {
                "customer_id": str(c.customer_id),
                "customer_name": c.name,
                "outstanding": money(c.outstanding),
                "overdue": money(c.overdue),
                "usual_delay_days": money(c.delay_days),
                "basis": c.basis if c.basis != "own payments" else f"own payments ({c.payments})",
                "expected_in_horizon": money(c.in_horizon),
                "expected_later": money(c.later),
            }
            for c in f.customers
        ]
        columns = [
            Column(key="customer_name", label="Customer"),
            Column(key="outstanding", label="Outstanding", type="money"),
            Column(key="overdue", label="Already overdue", type="money"),
            Column(key="usual_delay_days", label="Usual delay (days)", type="qty"),
            Column(key="basis", label="Based on"),
            Column(key="expected_in_horizon", label=f"Expected in {weeks} weeks", type="money"),
            Column(key="expected_later", label="Expected later", type="money"),
        ]
        chart = ChartHint(kind="bar", x="customer_name", y=["expected_in_horizon", "expected_later"])
        drill = [DrillLink(label="Customer", doctype="Customer", id_key="customer_id")]
    else:
        rows, running = [], ZERO
        for k in range(weeks):
            running += f.weekly[k]
            start = f.week_start(k)
            rows.append(
                {
                    "bucket": "This week" if k == 0 else f"Week {k + 1}",
                    "from_date": start,
                    "to_date": start + timedelta(days=6),
                    "invoices": f.invoices[k],
                    "expected_receipts": money(f.weekly[k]),
                    "cumulative": money(running),
                }
            )
        rows.append(
            {
                "bucket": "Later", "from_date": f.week_start(weeks), "to_date": None,
                "invoices": f.later_invoices, "expected_receipts": money(f.later),
                "cumulative": money(running + f.later),
            }
        )
        columns = [
            Column(key="bucket", label="Expected"),
            Column(key="from_date", label="From", type="date"),
            Column(key="to_date", label="To", type="date"),
            Column(key="invoices", label="Invoices", type="int"),
            Column(key="expected_receipts", label="Expected receipts", type="money"),
            Column(key="cumulative", label="Cumulative", type="money"),
        ]
        chart = ChartHint(kind="bar", x="bucket", y=["expected_receipts"])
        drill = []

    in_horizon = sum(f.weekly, ZERO)
    notes = [
        "Expected date = invoice due date + the customer's usual delay"
        + (f" + {extra_delay_days} day(s) (what-if)" if extra_delay_days else "")
        + ". Amount = unpaid balance of submitted sales invoices.",
        _delay_note(f),
        "Delay = receipt date − due date (invoice date when no due date), so a customer who pays early has a "
        "negative delay. Only receipts allocated to invoices count; settlements by journal entry or credit "
        "note do not.",
        "Money already past its due date is placed in the first week: the forecast cannot say it arrived in the past.",
        "Credit notes and unallocated advances are not netted off, so the forecast can overstate receipts "
        "from customers who hold credit.",
        "This is a rule of thumb from past behaviour, not a promise: one large late payer can move a whole week.",
    ]
    return ReportResult(
        id="receivables-forecast",
        title="Receivables Forecast",
        as_of=as_of,
        filters={"weeks": weeks, "extra_delay_days": extra_delay_days, "view": view},
        columns=columns,
        rows=rows,
        totals={
            "total_outstanding": money(f.outstanding),
            "expected_in_horizon": money(in_horizon),
            "expected_later": money(f.later),
            "overdue_placed_in_first_week": money(f.overdue_in_first_week),
            "company_average_delay_days": None if f.company_delay is None else money(f.company_delay),
        },
        total_types={"company_average_delay_days": "qty"},
        notes=notes,
        drill=drill,
        chart=chart,
    )


# --- D2 13-week Cash Forecast ---------------------------------------------------------------


def _week_index(expected: date, as_of: date) -> int:
    return (max(expected, as_of) - as_of).days // 7


async def liquid_balance(db: AsyncSession, company_id: uuid.UUID, as_of: date) -> Decimal:
    """Cash plus bank balance on a date (debits − credits on every cash and bank account)."""
    total = (
        await db.execute(
            select(func.coalesce(func.sum(GLEntry.debit - GLEntry.credit), 0))
            .join(Account, Account.id == GLEntry.account_id)
            .where(
                GLEntry.company_id == company_id,
                GLEntry.posting_date <= as_of,
                Account.account_type.in_(["Cash", "Bank"]),
            )
        )
    ).scalar_one()
    return Decimal(total)


async def supplier_payments(
    db: AsyncSession, company_id: uuid.UUID, *, as_of: date, weeks: int, delay_days: int
) -> tuple[list[Decimal], Decimal, Decimal]:
    """Open purchase invoices paid on their due date plus ``delay_days``; returns the amount per week,
    the amount falling after the horizon, and the part that was already overdue (placed in week 1)."""
    due = func.coalesce(PurchaseInvoice.due_date, PurchaseInvoice.posting_date)
    rows = (
        await db.execute(
            select(due, func.sum(PurchaseInvoice.outstanding_amount))
            .where(
                PurchaseInvoice.company_id == company_id,
                PurchaseInvoice.docstatus == 1,
                PurchaseInvoice.outstanding_amount > 0,
            )
            .group_by(due)
        )
    ).all()
    weekly, later, overdue = [ZERO] * weeks, ZERO, ZERO
    for due_date, amount in rows:
        amount = Decimal(amount)
        pay_on = due_date + timedelta(days=delay_days)
        if pay_on < as_of:
            overdue += amount
        index = _week_index(pay_on, as_of)
        if index >= weeks:
            later += amount
        else:
            weekly[index] += amount
    return weekly, later, overdue


def _commitments_note(found: list[commitments.Commitment]) -> str:
    if not found:
        return ("Recurring commitments: none fall due in these weeks. Record salary, rent and loan instalments under "
                "Accounts > Recurring Commitment to include them.")
    parts = [f"{c.title} ({c.frequency.lower()}, {money(c.amount)} x {len(c.due_dates)})" for c in found]
    return "Recurring commitments counted on their due dates: " + "; ".join(parts) + "."


@register_report(
    id="cash-forecast-13-week",
    title="13-week Cash Forecast",
    description="Week-by-week projection of cash and bank: today's balance, plus the receipts expected from "
    "customers, less supplier payments, TDS deposits, your recurring commitments (salary, rent, instalments) "
    "and any extra weekly spend you enter. Shows the week cash would run out, if any.",
    category="Cash & liquidity",
    permission=("GL Entry", "report"),
    params=(
        Param("as_of", "As on", "date"),
        Param("weeks", "Weeks ahead", "int", default=13),
        Param("extra_delay_days", "What-if: customers pay later by (days)", "int", default=0),
        Param("payables_delay_days", "What-if: you pay suppliers later by (days)", "int", default=0),
        Param("weekly_other_outflow", "Extra spend per week (not in recurring commitments)", "decimal", default=0),
    ),
)
async def cash_forecast_13_week(
    db: AsyncSession,
    company_id: uuid.UUID,
    *,
    as_of: date | None = None,
    weeks: int = 13,
    extra_delay_days: int = 0,
    payables_delay_days: int = 0,
    weekly_other_outflow: Decimal | int = 0,
) -> ReportResult:
    as_of = as_of or date.today()
    weekly_other_outflow = Decimal(weekly_other_outflow or 0)
    _check_what_if(weeks, extra_delay_days)
    low, high = _DELAY_RANGE
    if not low <= payables_delay_days <= high:
        raise ValidationError(f"payables_delay_days must be between {low} and {high}")
    if weekly_other_outflow < ZERO:
        raise ValidationError("weekly_other_outflow cannot be negative")

    opening = await liquid_balance(db, company_id, as_of)
    receipts = await receipts_forecast(
        db, company_id, as_of=as_of, weeks=weeks, extra_delay_days=extra_delay_days
    )
    payables, payables_later, payables_overdue = await supplier_payments(
        db, company_id, as_of=as_of, weeks=weeks, delay_days=payables_delay_days
    )

    horizon_end = as_of + timedelta(days=7 * weeks - 1)
    due_commitments = await commitments.due_commitments(db, company_id, as_of, horizon_end)
    committed = [ZERO] * weeks
    for c in due_commitments:
        for due_date in c.due_dates:
            committed[_week_index(due_date, as_of)] += c.amount

    tds = [ZERO] * weeks
    tds_report = await tds_payable_vs_deposited(db, company_id, as_of=as_of)
    for r in tds_report.rows:
        index = _week_index(r["due_date"], as_of)
        if index < weeks:
            tds[index] += r["unpaid"]

    rows, balance, lowest = [], opening, (opening, None)
    first_short = None
    for k in range(weeks):
        start = receipts.week_start(k)
        out = payables[k] + tds[k] + committed[k] + weekly_other_outflow
        week_opening = balance
        balance = balance + receipts.weekly[k] - out
        short = balance < ZERO
        if short and first_short is None:
            first_short = k
        if balance < lowest[0]:
            lowest = (balance, k)
        rows.append(
            {
                "bucket": "This week" if k == 0 else f"Week {k + 1}",
                "from_date": start,
                "to_date": start + timedelta(days=6),
                "opening": money(week_opening),
                "receipts": money(receipts.weekly[k]),
                "supplier_payments": money(payables[k]),
                "tax_deposits": money(tds[k]),
                "commitments": money(committed[k]),
                "other_spend": money(weekly_other_outflow),
                "closing": money(balance),
                "status": "Cash short" if short else "OK",
            }
        )

    def week_label(k: int | None) -> str | None:
        return None if k is None else rows[k]["bucket"]

    notes = [
        "Closing cash = opening cash + expected receipts − supplier payments − TDS deposits − recurring commitments "
        "− extra spend, week by week. Opening cash is the cash and bank balance on the 'as on' date.",
        "Receipts: each open sales invoice is expected on its due date + the customer's usual delay"
        + (f" + {extra_delay_days} day(s) (what-if)" if extra_delay_days else "")
        + f" — see Receivables Forecast. {_delay_note(receipts)}",
        "Supplier payments: each open purchase invoice is paid on its due date"
        + (f" + {payables_delay_days} day(s) (what-if)" if payables_delay_days else "")
        + ". Anything already past due is paid in the first week.",
        "TDS deposits: unpaid TDS is deposited on its challan due date (7th of the next month; 30 April for March), "
        "or in the first week if that date has passed.",
        _commitments_note(due_commitments),
        (f"Extra spend: {money(weekly_other_outflow)} each week, as entered, on top of the commitments."
         if weekly_other_outflow else
         "Extra spend: none entered. Costs that are neither open bills nor recorded as recurring commitments are not "
         "in this forecast; enter a weekly amount to include them."),
        "Not forecast: GST payments, advance tax, sales not yet invoiced, purchases not yet billed, and TDS on "
        "future payments. A forecast built only from open invoices is usually optimistic about cash.",
    ]
    return ReportResult(
        id="cash-forecast-13-week",
        title="13-week Cash Forecast",
        as_of=as_of,
        filters={
            "weeks": weeks, "extra_delay_days": extra_delay_days, "payables_delay_days": payables_delay_days,
            "weekly_other_outflow": str(money(weekly_other_outflow)),
        },
        columns=[
            Column(key="bucket", label="Week"),
            Column(key="from_date", label="From", type="date"),
            Column(key="to_date", label="To", type="date"),
            Column(key="opening", label="Opening cash", type="money"),
            Column(key="receipts", label="Receipts", type="money"),
            Column(key="supplier_payments", label="Supplier payments", type="money"),
            Column(key="tax_deposits", label="TDS deposits", type="money"),
            Column(key="commitments", label="Recurring commitments", type="money"),
            Column(key="other_spend", label="Extra spend", type="money"),
            Column(key="closing", label="Closing cash", type="money"),
            Column(key="status", label="Status"),
        ],
        rows=rows,
        totals={
            "opening_cash": money(opening),
            "total_receipts": money(sum(receipts.weekly, ZERO)),
            "total_supplier_payments": money(sum(payables, ZERO)),
            "total_tax_deposits": money(sum(tds, ZERO)),
            "total_commitments": money(sum(committed, ZERO)),
            "total_other_spend": money(weekly_other_outflow * weeks),
            "closing_cash": money(balance),
            "lowest_cash": money(lowest[0]),
            "lowest_cash_week": week_label(lowest[1]),
            "first_short_week": week_label(first_short),
            "payables_after_horizon": money(payables_later),
            "overdue_payables_in_first_week": money(payables_overdue),
        },
        total_types={"lowest_cash_week": "text", "first_short_week": "text"},
        notes=notes,
        chart=ChartHint(kind="line", x="bucket", y=["closing"]),
    )
