"""Bank Reconciliation tool — Module 02.

Statement lines (Bank Transactions) are matched to the vouchers in the books that account
for them (``BankTransactionMatch``). A line may be matched to several vouchers (one bank
credit for three cheques), and a voucher spread over several lines (one payment the bank
shows in two parts). A line the books do not have yet can be turned into a voucher from
here: a receipt or payment settling invoices, a journal entry (charges, interest), or an
internal transfer. Two opposite lines that cancel out (a returned cheque) are paired.

What is still open of a voucher on bank account X = its amount on X minus what lines of X
have matched. A voucher no line has matched falls back to its ``clearance_date`` (manual
clearance, data from before matches existed). :func:`open_vouchers` is the one place this
is worked out; the summary, the reconciliation statement and the Uncleared Items report
all use it. A voucher's ``clearance_date`` is kept as the latest line date once it is fully
matched, so screens that show "Cleared On" stay right.

A Bank Transaction posts no GL of its own.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import combinations

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.security import CurrentUser
from app.models.accounts import (
    Account,
    BankAccount,
    BankStatementImport,
    BankTransaction,
    BankTransactionMatch,
    GLEntry,
    JournalEntry,
    JournalEntryAccount,
    PaymentEntry,
    PurchaseInvoice,
    SalesInvoice,
    TaxPayment,
)
from app.models.base import DOCSTATUS_CANCELLED
from app.models.buying import Supplier
from app.models.selling import Customer
from app.schemas.accounts import (
    BankReconciliationSummary,
    BankReconUnclearedRow,
    BankTransactionCreateVoucherIn,
    BankTransactionImportIn,
    BankTransactionMatchIn,
    BankTransactionPayInvoiceIn,
    InvoiceMatchSuggestion,
    JournalEntryAccountIn,
    JournalEntryCreate,
    PaymentEntryCreate,
    PaymentReferenceIn,
)
from app.schemas.accounts.payments import (
    BankReconciliationStatement,
    BankTransactionChargesIn,
    BankTransactionPairIn,
    BankTransactionRecordPaymentIn,
    BankTransactionResponse,
    BankTransactionReturnedChequeIn,
    BankTransactionTaxPaymentIn,
    BankTransactionTransferIn,
    MatchOption,
    MatchOptions,
    ReconStatementLine,
    SettlementProposal,
    SettlementProposalIn,
)
from app.services import journal_entry as je_service
from app.services import payment_entry as pe_service
from app.services import settlement
from app.services.audit import log_audit

ZERO = Decimal("0")
TOLERANCE = Decimal("0.01")  # a statement line and its vouchers must agree to the cent
VOUCHER_TYPES = ("Payment Entry", "Journal Entry")
PAIR = "Bank Transaction"

# Words in a party's name that say nothing about who it is, so they can't prove a
# bank line names that party ("Mango Appliances" vs "Hooli Appliances").
_NAME_NOISE = frozenset({
    "the", "and", "of", "co", "company", "ltd", "limited", "pvt", "private", "llp", "inc",
    "corp", "corporation", "india", "indian", "enterprises", "industries", "traders",
    "trading", "services", "solutions", "group", "stores", "store", "retail", "mart",
    "appliances", "distributors", "components", "metals", "home", "global", "international",
})


def _words(text: str | None) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def _line_names(txn: BankTransaction, party_name: str | None, invoice_name: str) -> bool:
    """Does the statement line name this invoice's party, or carry its number?

    Bank narrations are terse and often cut short ("NEFT CR WAYNE DISTRIBUTORS"), so a
    party counts as named when one of its telling words appears in the line's
    description or reference. Generic words (Ltd, Stores, Appliances) don't count."""
    line = f"{txn.description or ''} {txn.reference_number or ''}"
    if invoice_name and invoice_name.lower() in line.lower():
        return True
    # Banks often drop "/" and "-" from narrations: SINV/26-27/00001 arrives as SINV262700001.
    number = _norm_ref(invoice_name)
    if len(number) >= 6 and number in _norm_ref(line):
        return True
    words = {w for w in _words(party_name) if len(w) >= 3}
    telling = (words - _NAME_NOISE) or words  # a name made only of generic words still counts whole
    return bool(telling & _words(line))


def _norm_ref(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def _reference_on_line(txn: BankTransaction, reference: str | None) -> bool:
    """A voucher's cheque/UTR number appears in the line's reference or narration."""
    ref = _norm_ref(reference)
    if ref.isdigit():
        # Banks zero-pad cheque numbers (000000000086); a payment may hold just "86" or "000086".
        # A short number is trusted only as the line's whole reference, never as digits found
        # inside a longer number or the narration (an amount or date would match it).
        number = ref.lstrip("0")
        if not number:
            return False
        tokens = re.findall(r"[a-z0-9]+", (txn.reference_number or "").lower())
        if any(t.isdigit() and t.lstrip("0") == number for t in tokens):
            return True
    if len(ref) < 4:
        return False
    return ref in _norm_ref(txn.reference_number) or ref in _norm_ref(txn.description)


def _recorded_for(recorded: list[BankReconUnclearedRow], txn: BankTransaction, party_name: str | None) -> bool:
    """A payment already in the books for this party carries the line's cheque/UTR number:
    that identifies the party even when the bank's narration doesn't name it."""
    return any(r.party_name and r.party_name == party_name and _reference_on_line(txn, r.reference_no)
               for r in recorded)


def _already_recorded_doubt(recorded: list[BankReconUnclearedRow], txn: BankTransaction) -> str | None:
    """Settling an invoice from a line that an existing payment already records pays twice."""
    if not recorded:
        return None
    best = recorded[0]  # match_suggestions ranks a voucher carrying the line's reference first
    who = (f" {'from' if _signed(txn) > ZERO else 'to'} {best.party_name}") if best.party_name else ""
    ref = f", {best.reference_no}" if best.reference_no else ""
    return (f"{best.voucher_no} already records this payment{who} ({abs(best.amount):,.2f}{ref}). "
            f"Use Match on it instead: settling an invoice here records the money a second time")


def _signed(txn: BankTransaction) -> Decimal:
    """Statement line as a signed amount against the bank account: deposit +, withdrawal -."""
    return Decimal(txn.deposit) - Decimal(txn.withdrawal)


def _line_open(txn: BankTransaction) -> Decimal:
    """Signed: what of the line no voucher accounts for yet."""
    return _signed(txn) - sum((Decimal(m.amount) for m in txn.matches), ZERO)


def _same_direction(a: Decimal, b: Decimal) -> bool:
    return (a > ZERO and b > ZERO) or (a < ZERO and b < ZERO)


# --- lookups ------------------------------------------------------------------------------------


async def _get_bank_account(db: AsyncSession, account_id: uuid.UUID, company_id: uuid.UUID) -> BankAccount:
    ba = await db.get(BankAccount, account_id)
    if ba is None or ba.company_id != company_id:
        raise NotFoundError("Bank account not found")
    return ba


async def _get_transaction(db: AsyncSession, txn_id: uuid.UUID, company_id: uuid.UUID) -> BankTransaction:
    txn = await db.scalar(
        select(BankTransaction)
        .where(BankTransaction.id == txn_id, BankTransaction.company_id == company_id)
        .execution_options(populate_existing=True)
    )
    if txn is None:
        raise NotFoundError("Bank transaction not found")
    return txn


async def _bank_gl(db: AsyncSession, txn: BankTransaction, company_id: uuid.UUID) -> tuple[BankAccount, uuid.UUID]:
    ba = await _get_bank_account(db, txn.bank_account_id, company_id)
    if ba.gl_account_id is None:
        raise ValidationError(
            "This bank account has no ledger account set — set it on the Bank Account first",
            field="bank_account_id",
        )
    return ba, ba.gl_account_id


async def _party_names(db: AsyncSession, keys: set[tuple[str, uuid.UUID]]) -> dict[uuid.UUID, str]:
    names: dict[uuid.UUID, str] = {}
    customers = [pid for pt, pid in keys if pt == "Customer"]
    suppliers = [pid for pt, pid in keys if pt == "Supplier"]
    if customers:
        for cid, cname in (await db.execute(
            select(Customer.id, Customer.customer_name).where(Customer.id.in_(customers))
        )).all():
            names[cid] = cname
    if suppliers:
        for sid, sname in (await db.execute(
            select(Supplier.id, Supplier.supplier_name).where(Supplier.id.in_(suppliers))
        )).all():
            names[sid] = sname
    return names


# --- what is still open on a bank account -------------------------------------------------------


@dataclass
class _Voucher:
    voucher_type: str
    voucher_id: uuid.UUID
    voucher_no: str
    posting_date: date
    reference_no: str | None
    amount: Decimal  # signed, whole amount on the account
    open_amount: Decimal  # signed, still unmatched on the account
    party_name: str | None
    remarks: str | None

    @property
    def key(self) -> tuple[str, uuid.UUID]:
        return (self.voucher_type, self.voucher_id)


async def _vouchers_on_account(
    db: AsyncSession, company_id: uuid.UUID, gl_account_id: uuid.UUID, as_of: date | None
) -> list[tuple[str, uuid.UUID, str, date, str | None, Decimal, date | None, str | None, uuid.UUID | None, str | None]]:
    """Submitted payments and journal entries touching the account, signed against it."""
    out = []
    pe_q = select(PaymentEntry).where(
        PaymentEntry.company_id == company_id,
        PaymentEntry.docstatus == 1,
        (PaymentEntry.paid_from_id == gl_account_id) | (PaymentEntry.paid_to_id == gl_account_id),
    )
    if as_of is not None:
        pe_q = pe_q.where(PaymentEntry.posting_date <= as_of)
    for pe in (await db.execute(pe_q)).scalars().all():
        amount = ZERO
        if pe.paid_to_id == gl_account_id:
            amount += Decimal(pe.received_amount) * Decimal(pe.target_exchange_rate)
        if pe.paid_from_id == gl_account_id:
            amount -= Decimal(pe.paid_amount) * Decimal(pe.source_exchange_rate)
        out.append(("Payment Entry", pe.id, pe.name, pe.posting_date, pe.reference_no, amount,
                    pe.clearance_date, pe.party_type, pe.party_id, pe.remarks))

    je_q = (
        select(JournalEntry, func.coalesce(func.sum(JournalEntryAccount.debit - JournalEntryAccount.credit), 0))
        .join(JournalEntryAccount, JournalEntryAccount.journal_entry_id == JournalEntry.id)
        .where(
            JournalEntry.company_id == company_id,
            JournalEntry.docstatus == 1,
            JournalEntryAccount.account_id == gl_account_id,
        )
        .group_by(JournalEntry.id)
    )
    if as_of is not None:
        je_q = je_q.where(JournalEntry.posting_date <= as_of)
    for je, amount in (await db.execute(je_q)).all():
        out.append(("Journal Entry", je.id, je.name, je.posting_date, getattr(je, "cheque_no", None),
                    Decimal(amount), je.clearance_date, None, None, je.remarks))
    return out


async def _matched_on_account(
    db: AsyncSession, company_id: uuid.UUID, gl_account_id: uuid.UUID, as_of: date | None
) -> tuple[dict[tuple[str, uuid.UUID], Decimal], set[tuple[str, uuid.UUID]]]:
    """(what lines of this account have matched per voucher, every voucher matched anywhere)."""
    q = (
        select(BankTransactionMatch.voucher_type, BankTransactionMatch.voucher_id,
               func.sum(BankTransactionMatch.amount))
        .join(BankTransaction, BankTransaction.id == BankTransactionMatch.bank_transaction_id)
        .join(BankAccount, BankAccount.id == BankTransaction.bank_account_id)
        .where(
            BankTransactionMatch.company_id == company_id,
            BankTransactionMatch.voucher_type.in_(VOUCHER_TYPES),
            BankAccount.gl_account_id == gl_account_id,
        )
        .group_by(BankTransactionMatch.voucher_type, BankTransactionMatch.voucher_id)
    )
    if as_of is not None:
        q = q.where(BankTransaction.date <= as_of)
    matched = {(vt, vid): Decimal(total) for vt, vid, total in (await db.execute(q)).all()}
    anywhere = {
        (vt, vid) for vt, vid in (await db.execute(
            select(BankTransactionMatch.voucher_type, BankTransactionMatch.voucher_id)
            .where(BankTransactionMatch.company_id == company_id,
                   BankTransactionMatch.voucher_type.in_(VOUCHER_TYPES))
            .distinct()
        )).all()
    }
    return matched, anywhere


async def _open_vouchers(
    db: AsyncSession, company_id: uuid.UUID, gl_account_id: uuid.UUID, as_of: date | None = None
) -> list[_Voucher]:
    rows = await _vouchers_on_account(db, company_id, gl_account_id, as_of)
    matched, anywhere = await _matched_on_account(db, company_id, gl_account_id, as_of)
    names = await _party_names(db, {(r[7], r[8]) for r in rows if r[7] and r[8]})
    out: list[_Voucher] = []
    for vtype, vid, vno, pdate, ref, amount, clearance, ptype, pid, remarks in rows:
        key = (vtype, vid)
        if key in anywhere:
            open_amount = amount - matched.get(key, ZERO)
        elif clearance is None or (as_of is not None and clearance > as_of):
            open_amount = amount
        else:
            open_amount = ZERO
        if abs(open_amount) <= Decimal("0.005"):
            continue
        out.append(_Voucher(vtype, vid, vno, pdate, ref, amount, open_amount,
                            names.get(pid) if pid else None, remarks))
    out.sort(key=lambda v: (v.posting_date, v.voucher_no))
    return out


async def open_vouchers(
    db: AsyncSession, company_id: uuid.UUID, gl_account_id: uuid.UUID, as_of: date | None = None
) -> list[BankReconUnclearedRow]:
    """Vouchers in the books the bank has not (fully) shown yet: the Uncleared Items."""
    return [
        BankReconUnclearedRow(
            voucher_type=v.voucher_type, voucher_id=v.voucher_id, voucher_no=v.voucher_no,
            posting_date=v.posting_date, reference_no=v.reference_no, amount=v.open_amount,
            voucher_amount=v.amount, party_name=v.party_name, remarks=v.remarks,
        )
        for v in await _open_vouchers(db, company_id, gl_account_id, as_of)
    ]


# kept for callers of the old name
_uncleared_vouchers = open_vouchers


async def _books_balance(db: AsyncSession, company_id: uuid.UUID, gl_account_id: uuid.UUID,
                         as_of: date | None = None) -> Decimal:
    q = select(func.coalesce(func.sum(GLEntry.debit - GLEntry.credit), 0)).where(
        GLEntry.company_id == company_id, GLEntry.account_id == gl_account_id,
    )
    if as_of is not None:
        q = q.where(GLEntry.posting_date <= as_of)
    return Decimal((await db.execute(q)).scalar_one())


# --- keeping lines and vouchers in step with their matches --------------------------------------


def _refresh_line(txn: BankTransaction) -> None:
    signed = _signed(txn)
    allocated = sum((Decimal(m.amount) for m in txn.matches), ZERO)
    remaining = signed - allocated
    txn.allocated_amount = abs(allocated)
    txn.unallocated_amount = abs(remaining)
    if not txn.matches:
        txn.status = "Unreconciled"
    elif abs(remaining) <= Decimal("0.005"):
        txn.status = "Reconciled"
    else:
        txn.status = "Partially Reconciled"


async def _load_voucher(db: AsyncSession, voucher_type: str, voucher_id: uuid.UUID):
    model = PaymentEntry if voucher_type == "Payment Entry" else JournalEntry
    return await db.get(model, voucher_id)


async def _refresh_clearance(db: AsyncSession, company_id: uuid.UUID, gl_account_id: uuid.UUID,
                             voucher_type: str, voucher_id: uuid.UUID, user_id: uuid.UUID | None) -> None:
    """clearance_date = the latest matching line's date once the voucher is fully matched on
    this account, else empty."""
    if voucher_type not in VOUCHER_TYPES:
        return
    voucher = await _load_voucher(db, voucher_type, voucher_id)
    if voucher is None or voucher.docstatus == DOCSTATUS_CANCELLED:
        return
    await db.flush()
    rows = await _vouchers_on_account(db, company_id, gl_account_id, None)
    amount = next((r[5] for r in rows if r[0] == voucher_type and r[1] == voucher_id), None)
    if amount is None:
        return
    matched_rows = (await db.execute(
        select(BankTransactionMatch.amount, BankTransaction.date)
        .join(BankTransaction, BankTransaction.id == BankTransactionMatch.bank_transaction_id)
        .join(BankAccount, BankAccount.id == BankTransaction.bank_account_id)
        .where(BankTransactionMatch.voucher_type == voucher_type,
               BankTransactionMatch.voucher_id == voucher_id,
               BankAccount.gl_account_id == gl_account_id)
    )).all()
    matched = sum((Decimal(a) for a, _ in matched_rows), ZERO)
    if matched_rows and abs(amount - matched) <= Decimal("0.005"):
        voucher.clearance_date = max(d for _, d in matched_rows)
    else:
        voucher.clearance_date = None
    voucher.modified_by = user_id


def _add_match(txn: BankTransaction, voucher_type: str, voucher_id: uuid.UUID, voucher_no: str | None,
               amount: Decimal, *, created: bool = False, user_id: uuid.UUID | None = None) -> None:
    txn.matches.append(BankTransactionMatch(
        id=uuid.uuid4(), company_id=txn.company_id, idx=len(txn.matches) + 1,
        voucher_type=voucher_type, voucher_id=voucher_id, voucher_no=voucher_no,
        amount=amount, created_voucher=created, owner=user_id, modified_by=user_id,
    ))


async def _finish(db: AsyncSession, txn: BankTransaction, action: str, user: CurrentUser,
                  company_id: uuid.UUID) -> BankTransaction:
    _refresh_line(txn)
    txn.modified_by = user.id
    await db.flush()
    await log_audit(db, doctype="Bank Transaction", document_id=txn.id, action=action,
                    user_id=user.id, company_id=company_id)
    await db.commit()
    return await _get_transaction(db, txn.id, company_id)


def _require_open(txn: BankTransaction) -> None:
    if txn.status == "Reconciled":
        raise ValidationError("This statement line is already reconciled")


# --- import + list ------------------------------------------------------------------------------


async def import_transactions(
    db: AsyncSession, payload: BankTransactionImportIn, user: CurrentUser
) -> list[BankTransaction]:
    """Typed or posted lines for a bank account (each line: deposit OR withdrawal). Lines
    already imported are skipped unless ``allow_duplicates``."""
    from app.services import bank_statement_service  # noqa: PLC0415 — avoids an import cycle

    result = await bank_statement_service.create_lines(
        db, user, bank_account_id=payload.bank_account_id, rows=payload.transactions,
        skip_duplicates=not payload.allow_duplicates, statement=None,
    )
    await db.commit()
    return [await _get_transaction(db, t.id, user.company_id) for t in result.created]


async def list_transactions(
    db: AsyncSession, company_id: uuid.UUID, *, bank_account_id: uuid.UUID,
    status: str | None, page: int, page_size: int,
) -> tuple[list[BankTransaction], int]:
    base = select(BankTransaction).where(
        BankTransaction.company_id == company_id,
        BankTransaction.bank_account_id == bank_account_id,
    )
    if status == "Open":
        base = base.where(BankTransaction.status != "Reconciled")
    elif status:
        base = base.where(BankTransaction.status == status)
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (
        await db.execute(
            base.order_by(BankTransaction.date, BankTransaction.name)
            .offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()
    return list(rows), total


async def lines_for_voucher(
    db: AsyncSession, company_id: uuid.UUID, voucher_type: str, voucher_id: uuid.UUID
) -> list[BankTransaction]:
    """The statement lines a voucher is matched to (shown on the payment's own screen)."""
    ids = (await db.execute(
        select(BankTransactionMatch.bank_transaction_id).where(
            BankTransactionMatch.company_id == company_id,
            BankTransactionMatch.voucher_type == voucher_type,
            BankTransactionMatch.voucher_id == voucher_id,
        )
    )).scalars().all()
    if not ids:
        return []
    return list((await db.execute(
        select(BankTransaction).where(BankTransaction.id.in_(ids)).order_by(BankTransaction.date)
    )).scalars().all())


# --- suggestions --------------------------------------------------------------------------------


async def match_suggestions(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID
) -> list[BankReconUnclearedRow]:
    """Open vouchers whose open amount equals what is still open of the line (within a
    cent), nearest date first."""
    txn = await _get_transaction(db, txn_id, company_id)
    ba = await _get_bank_account(db, txn.bank_account_id, company_id)
    if ba.gl_account_id is None:
        return []
    target = _line_open(txn)
    rows = [
        r for r in await open_vouchers(db, company_id, ba.gl_account_id)
        if abs(r.amount - target) <= TOLERANCE
    ]
    rows.sort(key=lambda r: (not _reference_on_line(txn, r.reference_no),
                             abs((r.posting_date - txn.date).days), r.voucher_no))
    return rows


def _combinations(target: Decimal, vouchers: list[_Voucher], line_date: date) -> list[list[uuid.UUID]]:
    """Up to three sets of 2-4 same-direction vouchers within 45 days adding up to the line."""
    pool = [v for v in vouchers
            if _same_direction(v.open_amount, target) and abs((v.posting_date - line_date).days) <= 45
            and abs(v.open_amount) < abs(target)]
    pool.sort(key=lambda v: abs((v.posting_date - line_date).days))
    pool = pool[:18]
    found: list[list[uuid.UUID]] = []
    for size in (2, 3, 4):
        for combo in combinations(pool, size):
            if abs(sum((v.open_amount for v in combo), ZERO) - target) <= TOLERANCE:
                found.append([v.voucher_id for v in combo])
                if len(found) >= 3:
                    return found
    return found


async def match_options(db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID) -> MatchOptions:
    """Everything the match panel offers for a line: open vouchers ranked by likelihood,
    combinations that add up to it, and opposite lines it could be paired with."""
    txn = await _get_transaction(db, txn_id, company_id)
    ba = await _get_bank_account(db, txn.bank_account_id, company_id)
    target = _line_open(txn)
    options: list[MatchOption] = []
    combos: list[list[uuid.UUID]] = []
    if ba.gl_account_id is not None:
        vouchers = await _open_vouchers(db, company_id, ba.gl_account_id)
        for v in vouchers:
            options.append(MatchOption(
                voucher_type=v.voucher_type, voucher_id=v.voucher_id, voucher_no=v.voucher_no,
                posting_date=v.posting_date, reference_no=v.reference_no, party_name=v.party_name,
                remarks=v.remarks, open_amount=v.open_amount, voucher_amount=v.amount,
                exact=abs(v.open_amount - target) <= TOLERANCE,
                reference_match=_reference_on_line(txn, v.reference_no),
                days_apart=abs((v.posting_date - txn.date).days),
            ))
        combos = _combinations(target, vouchers, txn.date)
    options.sort(key=lambda o: (
        not (o.exact and o.reference_match), not o.exact, not o.reference_match,
        not _same_direction(o.open_amount, target), abs(abs(o.open_amount) - abs(target)), o.days_apart,
    ))

    opposite = (await db.execute(
        select(BankTransaction).where(
            BankTransaction.company_id == company_id,
            BankTransaction.bank_account_id == txn.bank_account_id,
            BankTransaction.id != txn.id,
            (BankTransaction.deposit == txn.withdrawal) & (BankTransaction.withdrawal == txn.deposit),
        ).order_by(func.abs(BankTransaction.date - txn.date))
    )).scalars().all()
    return MatchOptions(
        line_open_amount=target, options=options[:40], combinations=combos,
        opposite_lines=[BankTransactionResponse.model_validate(o) for o in opposite[:10]],
    )


# --- match to vouchers already in the books -----------------------------------------------------


async def _post_line_journal(
    db: AsyncSession, txn: BankTransaction, bank_gl: uuid.UUID, account_id: uuid.UUID,
    signed_amount: Decimal, remarks: str | None, cost_center_id: uuid.UUID | None, user: CurrentUser,
) -> JournalEntry:
    """A journal entry for part of a line: money in debits the bank, money out credits it.
    Submitted and cleared on the line's date."""
    if account_id == bank_gl:
        raise ValidationError("Pick a different account than the bank account itself", field="account_id")
    amount = abs(signed_amount)
    if signed_amount > ZERO:  # money in: Dr bank, Cr contra
        accounts = [
            JournalEntryAccountIn(account_id=bank_gl, debit=amount, cost_center_id=cost_center_id),
            JournalEntryAccountIn(account_id=account_id, credit=amount, cost_center_id=cost_center_id),
        ]
    else:  # money out: Dr contra, Cr bank
        accounts = [
            JournalEntryAccountIn(account_id=account_id, debit=amount, cost_center_id=cost_center_id),
            JournalEntryAccountIn(account_id=bank_gl, credit=amount, cost_center_id=cost_center_id),
        ]
    je = await je_service.create_journal_entry(
        db,
        JournalEntryCreate(
            posting_date=txn.date,
            remarks=remarks or txn.description or f"Bank reconciliation — {txn.name}",
            accounts=accounts,
        ),
        user,
    )
    await je_service.submit_journal_entry(db, je.id, user)
    return await je_service.set_clearance_date(db, je.id, txn.date, user)


async def reconcile(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID,
    payload: BankTransactionMatchIn, user: CurrentUser,
) -> BankTransaction:
    """Match a line to one or more open vouchers on its bank account.

    Each voucher gives all of what is still open on it, unless an amount is given (a
    voucher the bank shows in parts). Together they may not exceed what is open of the line;
    less leaves the line Partially Reconciled. With ``difference_account_id`` the rest of
    the line is posted to that account and the line is fully reconciled."""
    txn = await _get_transaction(db, txn_id, company_id)
    _require_open(txn)
    _ba, bank_gl = await _bank_gl(db, txn, company_id)

    requested = list(payload.vouchers)
    if payload.voucher_type and payload.voucher_id:
        from app.schemas.accounts.payments import VoucherAllocationIn  # noqa: PLC0415

        requested.insert(0, VoucherAllocationIn(voucher_type=payload.voucher_type, voucher_id=payload.voucher_id))
    if not requested and payload.difference_account_id is None:
        raise ValidationError("Pick at least one voucher to match", field="vouchers")

    open_map = {v.key: v for v in await _open_vouchers(db, company_id, bank_gl)}
    line_open = _line_open(txn)
    allocations: list[tuple[_Voucher, Decimal]] = []
    seen: set[tuple[str, uuid.UUID]] = set()
    for req in requested:
        key = (req.voucher_type, req.voucher_id)
        if key in seen:
            raise ValidationError("The same voucher is listed twice", field="vouchers")
        seen.add(key)
        voucher = open_map.get(key)
        if voucher is None:
            raise ValidationError(
                "That voucher is not an open (uncleared) entry on this bank account", field="voucher_id",
            )
        amount = voucher.open_amount
        if req.amount is not None:
            if req.amount > abs(voucher.open_amount) + TOLERANCE:
                raise ValidationError(
                    f"{voucher.voucher_no} has only {abs(voucher.open_amount):,.2f} still open", field="vouchers",
                )
            amount = req.amount if voucher.open_amount > ZERO else -req.amount
        allocations.append((voucher, amount))

    total = sum((a for _, a in allocations), ZERO)
    rest = line_open - total
    if payload.difference_account_id is not None:
        if abs(rest) <= TOLERANCE:
            raise ValidationError("Nothing is left to post as a difference", field="difference_account_id")
    elif abs(rest) > TOLERANCE and not (_same_direction(total, line_open) and abs(total) < abs(line_open)):
        raise ValidationError(
            f"Amount mismatch — the line has {line_open:,.2f} open and the vouchers come to {total:,.2f}. "
            f"Post the difference of {rest:,.2f} to an account (for example Bank Charges), "
            "or match only part of a voucher.",
            field="voucher_id",
        )

    if payload.difference_account_id is not None:
        je = await _post_line_journal(
            db, txn, bank_gl, payload.difference_account_id, rest,
            payload.difference_remarks or f"Difference on {txn.description or txn.name}",
            payload.cost_center_id, user,
        )
        txn = await _get_transaction(db, txn_id, company_id)
        _add_match(txn, "Journal Entry", je.id, je.name, rest, created=True, user_id=user.id)
    for voucher, amount in allocations:
        _add_match(txn, voucher.voucher_type, voucher.voucher_id, voucher.voucher_no, amount, user_id=user.id)
    await db.flush()
    for voucher, _ in allocations:
        await _refresh_clearance(db, company_id, bank_gl, voucher.voucher_type, voucher.voucher_id, user.id)
    return await _finish(db, txn, "RECONCILE", user, company_id)


async def create_voucher(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID,
    payload: BankTransactionCreateVoucherIn, user: CurrentUser,
) -> BankTransaction:
    """A journal entry for what is still open of a line (bank charges, interest, …):
    created, submitted, cleared on the line's date and matched. Removing the match cancels it."""
    txn = await _get_transaction(db, txn_id, company_id)
    _require_open(txn)
    _ba, bank_gl = await _bank_gl(db, txn, company_id)
    rest = _line_open(txn)
    je = await _post_line_journal(db, txn, bank_gl, payload.account_id, rest, payload.remarks,
                                  payload.cost_center_id, user)
    txn = await _get_transaction(db, txn_id, company_id)
    _add_match(txn, "Journal Entry", je.id, je.name, rest, created=True, user_id=user.id)
    return await _finish(db, txn, "CREATE_VOUCHER", user, company_id)


# --- new payments from a line -------------------------------------------------------------------


async def invoice_suggestions(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID, party_id: uuid.UUID | None = None,
) -> list[InvoiceMatchSuggestion]:
    """Open invoices a line could settle — Sales for a deposit, Purchase for a withdrawal.
    The party the line names first, then the amount that agrees, then oldest."""
    txn = await _get_transaction(db, txn_id, company_id)
    is_deposit = Decimal(txn.deposit) > ZERO
    amount = abs(_line_open(txn))
    if is_deposit:
        model, party_model, party_fk, name_col, itype = (
            SalesInvoice, Customer, SalesInvoice.customer_id, Customer.customer_name, "Sales Invoice",
        )
    else:
        model, party_model, party_fk, name_col, itype = (
            PurchaseInvoice, Supplier, PurchaseInvoice.supplier_id, Supplier.supplier_name, "Purchase Invoice",
        )
    q = (
        select(model, name_col)
        .join(party_model, party_model.id == party_fk)
        .where(model.company_id == company_id, model.docstatus == 1,
               model.outstanding_amount > 0, model.is_return.is_(False))
    )
    if party_id is not None:
        q = q.where(party_fk == party_id)
    rows = (await db.execute(q)).all()
    recorded = await match_suggestions(db, company_id, txn.id)
    # What the bank should show for each invoice: a customer that deducts TDS (or GST-TDS)
    # pays the invoice less it, so "agrees" is checked against the net too.
    settings_by_party: dict[uuid.UUID, settlement.PartySettings] = {}
    suggestions = []
    for inv, pname in rows:
        pid = inv.customer_id if is_deposit else inv.supplier_id
        if pid not in settings_by_party:
            settings_by_party[pid] = await settlement.party_settings(
                db, "Customer" if is_deposit else "Supplier", await db.get(Customer if is_deposit else Supplier, pid))
        split = await settlement.split_invoice(db, inv, pname, settings_by_party[pid], txn.date)
        # The line agrees with the invoice once what the party keeps back, an early-payment
        # discount or late interest is taken into account: settle it in the worksheet.
        fit = settlement.fit_line(split, amount, "Receive" if is_deposit else "Pay")
        net_differs = fit.net != split.outstanding_amount
        suggestions.append(InvoiceMatchSuggestion(
            invoice_type=itype, invoice_id=inv.id, name=inv.name, party_id=pid, party_name=pname,
            posting_date=inv.posting_date, due_date=getattr(inv, "due_date", None),
            grand_total=inv.base_grand_total, outstanding_amount=inv.outstanding_amount,
            party_in_line=_line_names(txn, pname, inv.name) or _recorded_for(recorded, txn, pname),
            amount_matches=abs(Decimal(inv.outstanding_amount) - amount) <= TOLERANCE,
            expected_net=fit.net if net_differs else None,
            net_matches=net_differs and fit.matches,
            expected_deductions=fit.label,
            difference_kinds=fit.kinds,
        ))
    if party_id is not None:  # one party's invoices: oldest first, to settle in order
        suggestions.sort(key=lambda s: (s.posting_date, s.name))
        return suggestions
    suggestions.sort(key=lambda s: (not s.party_in_line, not (s.amount_matches or s.net_matches),
                                    abs(s.outstanding_amount - amount), s.posting_date))
    return suggestions[:25]


async def _payment_from_line(
    db: AsyncSession, company_id: uuid.UUID, txn: BankTransaction, bank_gl: uuid.UUID,
    *, party_id: uuid.UUID, allocations: list[tuple[str, uuid.UUID, Decimal]],
    mode_of_payment_id: uuid.UUID | None, remarks: str | None, user: CurrentUser,
    deductions: list | None = None, party_amount: Decimal | None = None,
) -> PaymentEntry:
    """``party_amount``: what settles the party when it differs from the bank amount by the
    ``deductions`` (TDS, discount, charges, interest)."""
    is_deposit = _line_open(txn) > ZERO
    amount = abs(_line_open(txn))
    party = amount if party_amount is None else party_amount
    pe = await pe_service.create_payment_entry(
        db,
        PaymentEntryCreate(
            posting_date=txn.date,
            payment_type="Receive" if is_deposit else "Pay",
            party_type="Customer" if is_deposit else "Supplier",
            party_id=party_id,
            paid_to_id=bank_gl if is_deposit else None,
            paid_from_id=None if is_deposit else bank_gl,
            paid_amount=party if is_deposit else amount,
            received_amount=amount if is_deposit else party,
            deductions=deductions or [],
            reference_no=txn.reference_number,
            reference_date=txn.date,
            mode_of_payment_id=mode_of_payment_id,
            remarks=remarks or txn.description,
            references=[
                PaymentReferenceIn(reference_doctype=itype, reference_id=iid, allocated_amount=amt)
                for itype, iid, amt in allocations
            ],
        ),
        user,
    )
    pe_id = pe.id
    await pe_service.submit_payment_entry(db, pe_id, user)
    return await pe_service.set_clearance_date(db, pe_id, txn.date, user)


async def record_payment(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID,
    payload: BankTransactionRecordPaymentIn, user: CurrentUser,
) -> BankTransaction:
    """A receipt (deposit) or payment (withdrawal) for what is open of the line, settling
    the chosen invoices of one party; the rest stays on account. Removing the match cancels
    the payment and the invoices are due again."""
    txn = await _get_transaction(db, txn_id, company_id)
    _require_open(txn)
    _ba, bank_gl = await _bank_gl(db, txn, company_id)
    is_deposit = _line_open(txn) > ZERO
    amount = abs(_line_open(txn))
    if is_deposit and payload.party_type != "Customer":
        raise ValidationError("Money in comes from a Customer", field="party_type")
    if not is_deposit and payload.party_type != "Supplier":
        raise ValidationError("Money out goes to a Supplier", field="party_type")
    party = await db.get(Customer if is_deposit else Supplier, payload.party_id)
    if party is None or party.company_id != company_id:
        raise NotFoundError("Party not found")
    party_name = party.customer_name if is_deposit else party.supplier_name
    allocated = sum((a.amount for a in payload.allocations), ZERO)
    adjusted = sum((Decimal(a.amount) for a in payload.adjustments), ZERO)
    if allocated > amount + adjusted + TOLERANCE:
        raise ValidationError(
            f"The invoices take {allocated:,.2f} but the line has only {amount:,.2f} open"
            + (f" and the adjustments come to {adjusted:,.2f}" if payload.adjustments else ""),
            field="allocations",
        )
    if not payload.confirm_mismatch:
        recorded = await match_suggestions(db, company_id, txn.id)
        doubts = []
        if duplicate := _already_recorded_doubt(recorded, txn):
            doubts.append(duplicate)
        if not _line_names(txn, party_name, "") and not _recorded_for(recorded, txn, party_name):
            doubts.append(f"the statement line does not name {party_name}")
        if doubts:
            raise ValidationError(
                "Check before recording: " + "; ".join(doubts) + ". Confirm to record it anyway.",
                field="confirm_mismatch",
            )
    allocations = [(a.invoice_type, a.invoice_id, a.amount) for a in payload.allocations]
    deductions, party_amount = None, None
    if payload.adjustments:
        allocations, deductions, party_amount = await settlement.build_settlement(
            db, company_id, user, payment_type="Receive" if is_deposit else "Pay", line=amount,
            line_date=txn.date, party_id=payload.party_id, allocations=allocations,
            adjustments=payload.adjustments,
        )
    pe = await _payment_from_line(
        db, company_id, txn, bank_gl, party_id=payload.party_id, allocations=allocations,
        mode_of_payment_id=payload.mode_of_payment_id, remarks=payload.remarks, user=user,
        deductions=deductions, party_amount=party_amount,
    )
    txn = await _get_transaction(db, txn_id, company_id)
    _add_match(txn, "Payment Entry", pe.id, pe.name, _line_open(txn), created=True, user_id=user.id)
    return await _finish(db, txn, "RECORD_PAYMENT", user, company_id)


async def settlement_proposal(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID, payload: SettlementProposalIn,
) -> SettlementProposal:
    """The party's open invoices taken apart (net, TDS pending, GST), the ones this line
    settles, and the adjustments that explain the difference."""
    txn = await _get_transaction(db, txn_id, company_id)
    is_deposit = _line_open(txn) > ZERO
    party_id = payload.party_id
    if party_id is None:  # the party the line names, if any
        named = [s for s in await invoice_suggestions(db, company_id, txn.id) if s.party_in_line]
        party_id = named[0].party_id if named else None
    return await settlement.propose(
        db, company_id, line=abs(_line_open(txn)), line_date=txn.date, is_deposit=is_deposit,
        party_id=party_id, invoice_ids=payload.invoice_ids,
    )


async def _post_line_rows(
    db: AsyncSession, txn: BankTransaction, bank_gl: uuid.UUID, rows: list[tuple[uuid.UUID, Decimal, str | None]],
    remarks: str, cost_center_id: uuid.UUID | None, user: CurrentUser,
) -> JournalEntry:
    """A journal for what is open of a line, split over several accounts. Each row is
    (account, signed amount Dr + / Cr -, remark); the bank takes the balancing side."""
    accounts = []
    total = ZERO
    for account_id, amt, remark in rows:
        if account_id == bank_gl:
            raise ValidationError("Pick a different account than the bank account itself", field="account_id")
        if not amt:
            continue
        total += amt
        accounts.append(JournalEntryAccountIn(
            account_id=account_id, debit=amt if amt > ZERO else ZERO, credit=-amt if amt < ZERO else ZERO,
            cost_center_id=cost_center_id, user_remark=remark,
        ))
    # money out: Dr the accounts, Cr bank (total > 0); money in: the reverse
    accounts.append(JournalEntryAccountIn(
        account_id=bank_gl, debit=-total if total < ZERO else ZERO, credit=total if total > ZERO else ZERO,
        cost_center_id=cost_center_id,
    ))
    je = await je_service.create_journal_entry(
        db, JournalEntryCreate(posting_date=txn.date, remarks=remarks, accounts=accounts), user,
    )
    await je_service.submit_journal_entry(db, je.id, user)
    return await je_service.set_clearance_date(db, je.id, txn.date, user)


async def record_charges(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID, payload: BankTransactionChargesIn,
    user: CurrentUser,
) -> BankTransaction:
    """A bank-only line split into the account and the GST inside it (₹59 of charges =
    ₹50 + ₹9 input GST), or, for interest credited, grossed up by the TDS the bank kept back
    (₹900 credited = ₹1,000 interest − ₹100 TDS receivable)."""
    txn = await _get_transaction(db, txn_id, company_id)
    _require_open(txn)
    _ba, bank_gl = await _bank_gl(db, txn, company_id)
    rest = _line_open(txn)  # signed
    out = -rest  # > 0 money out
    rows: list[tuple[uuid.UUID, Decimal, str | None]] = []
    gst = ZERO
    if payload.gst_rate and payload.gst_rate > ZERO:
        gst = settlement.q2(abs(out) - abs(out) / (1 + payload.gst_rate / 100)) * (1 if out > ZERO else -1)
        rows.append(((await settlement.input_gst_ledger(db, company_id, user)).id, gst, "Input GST on bank charges"))
    tds = Decimal(payload.tds_amount or 0)
    if tds:
        if out > ZERO:
            raise ValidationError("TDS kept back by the bank goes with money in (interest credited)", field="tds_amount")
        rows.append(((await settlement.ledger_for(db, company_id, "TDS", "Receive", user)).id, tds, "TDS deducted by the bank (194A)"))
    rows.append((payload.account_id, out - gst - tds, payload.remarks))
    je = await _post_line_rows(db, txn, bank_gl, rows, payload.remarks or txn.description or f"Bank reconciliation — {txn.name}",
                               payload.cost_center_id, user)
    txn = await _get_transaction(db, txn_id, company_id)
    _add_match(txn, "Journal Entry", je.id, je.name, rest, created=True, user_id=user.id)
    return await _finish(db, txn, "CREATE_VOUCHER", user, company_id)


async def tax_payment(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID, payload: BankTransactionTaxPaymentIn,
    user: CurrentUser,
) -> BankTransaction:
    """A TDS/TCS challan (281) or a GST deposit (PMT-06) paid from this line: a journal that
    clears the liability heads, matched to the line, and a tax payment that keeps the challan."""
    txn = await _get_transaction(db, txn_id, company_id)
    _require_open(txn)
    _ba, bank_gl = await _bank_gl(db, txn, company_id)
    out = -_line_open(txn)
    if out <= ZERO:
        raise ValidationError("A tax payment is money out of the bank", field="kind")
    total = sum((Decimal(h.amount) for h in payload.heads), ZERO)
    if abs(total - out) > TOLERANCE:
        raise ValidationError(f"The heads come to {total:,.2f} but the line is {out:,.2f}", field="heads")
    label = {"TDS": "TDS deposit (challan 281)", "TCS": "TCS deposit (challan 281)", "GST": "GST deposit (PMT-06)"}[payload.kind]
    ident = " ".join(x for x in (payload.challan_no and f"challan {payload.challan_no}", payload.cin and f"CIN {payload.cin}") if x)
    remarks = payload.remarks or f"{label} for {payload.period_from:%d %b} – {payload.period_to:%d %b %Y}" + (f", {ident}" if ident else "")
    je = await _post_line_rows(db, txn, bank_gl, [(h.account_id, Decimal(h.amount), h.label) for h in payload.heads],
                               remarks, None, user)
    db.add(TaxPayment(
        company_id=company_id, kind=payload.kind, payment_date=txn.date, period_from=payload.period_from,
        period_to=payload.period_to, section_code=payload.section_code, challan_no=payload.challan_no,
        bsr_code=payload.bsr_code, cin=payload.cin, amount=out,
        heads=[{"account_id": str(h.account_id), "label": h.label, "amount": str(h.amount)} for h in payload.heads],
        bank_transaction_id=txn.id, journal_entry_id=je.id, remarks=remarks, docstatus=1, owner=user.id,
    ))
    txn = await _get_transaction(db, txn_id, company_id)
    _add_match(txn, "Journal Entry", je.id, je.name, _line_open(txn), created=True, user_id=user.id)
    return await _finish(db, txn, "TAX_PAYMENT", user, company_id)


async def pay_invoice(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID,
    payload: BankTransactionPayInvoiceIn, user: CurrentUser,
) -> BankTransaction:
    """Settle one open invoice from a bank line (Receive for a deposit/Sales, Pay for a
    withdrawal/Purchase). Any excess over the invoice sits on account."""
    txn = await _get_transaction(db, txn_id, company_id)
    _require_open(txn)
    _ba, bank_gl = await _bank_gl(db, txn, company_id)
    is_deposit = _line_open(txn) > ZERO
    amount = abs(_line_open(txn))
    if is_deposit and payload.invoice_type != "Sales Invoice":
        raise ValidationError("A deposit settles a Sales Invoice", field="invoice_type")
    if not is_deposit and payload.invoice_type != "Purchase Invoice":
        raise ValidationError("A withdrawal settles a Purchase Invoice", field="invoice_type")

    inv = await db.get(SalesInvoice if is_deposit else PurchaseInvoice, payload.invoice_id)
    if inv is None or inv.company_id != company_id:
        raise NotFoundError("Invoice not found")
    outstanding = Decimal(inv.outstanding_amount)
    if outstanding <= ZERO:
        raise ValidationError("That invoice has nothing outstanding to settle", field="invoice_id")
    party_id = inv.customer_id if is_deposit else inv.supplier_id

    # One click settles a real invoice, so a click on the wrong row must not slip
    # through: an invoice the line doesn't name, or an amount that doesn't agree,
    # needs the caller to say it's meant.
    if not payload.confirm_mismatch:
        party = await db.get(Customer if is_deposit else Supplier, party_id)
        party_name = (party.customer_name if is_deposit else party.supplier_name) if party else None
        recorded = await match_suggestions(db, company_id, txn.id)
        doubts = []
        if duplicate := _already_recorded_doubt(recorded, txn):
            doubts.append(duplicate)
        if not _line_names(txn, party_name, inv.name) and not _recorded_for(recorded, txn, party_name):
            doubts.append(f"the statement line does not name {party_name or 'this party'}")
        if amount > outstanding + TOLERANCE:
            doubts.append(f"{amount - outstanding:,.2f} more than the invoice's outstanding would sit on account")
        elif amount < outstanding - TOLERANCE:
            doubts.append(f"it pays only part of the invoice ({outstanding - amount:,.2f} would stay outstanding)")
        if abs(amount - outstanding) > TOLERANCE and party is not None:
            # The gap may be a known difference: settled here it stays open (or on account)
            # instead of being booked as TDS, a discount or interest.
            settings = await settlement.party_settings(db, "Customer" if is_deposit else "Supplier", party)
            split = await settlement.split_invoice(db, inv, party_name, settings, txn.date)
            fit = settlement.fit_line(split, amount, "Receive" if is_deposit else "Pay")
            if fit.matches and fit.parts:
                doubts.append(f"the difference is {fit.label}: settle it with the settlement worksheet "
                              "so the invoice closes")
        if doubts:
            raise ValidationError(
                f"Check before settling {inv.name}: " + "; ".join(doubts) + ". Confirm to settle it anyway.",
                field="confirm_mismatch",
            )

    pe = await _payment_from_line(
        db, company_id, txn, bank_gl, party_id=party_id,
        allocations=[(payload.invoice_type, inv.id, min(amount, outstanding))],
        mode_of_payment_id=payload.mode_of_payment_id, remarks=None, user=user,
    )
    txn = await _get_transaction(db, txn_id, company_id)
    _add_match(txn, "Payment Entry", pe.id, pe.name, _line_open(txn), created=True, user_id=user.id)
    return await _finish(db, txn, "PAY_INVOICE", user, company_id)


async def transfer(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID,
    payload: BankTransactionTransferIn, user: CurrentUser,
) -> BankTransaction:
    """Money moved to (withdrawal) or from (deposit) another of the company's bank or cash
    accounts: an Internal Transfer payment, matched here. The other account's statement line
    then matches the same payment."""
    txn = await _get_transaction(db, txn_id, company_id)
    _require_open(txn)
    _ba, bank_gl = await _bank_gl(db, txn, company_id)
    other = await db.get(Account, payload.account_id)
    if other is None or other.company_id != company_id or other.is_group:
        raise ValidationError("Pick a bank or cash ledger account", field="account_id")
    if other.account_type not in ("Bank", "Cash"):
        raise ValidationError("A transfer goes to a Bank or Cash account", field="account_id")
    if other.id == bank_gl:
        raise ValidationError("Pick the other account, not this bank's own", field="account_id")
    rest = _line_open(txn)
    amount = abs(rest)
    pe = await pe_service.create_payment_entry(
        db,
        PaymentEntryCreate(
            posting_date=txn.date, payment_type="Internal Transfer",
            paid_from_id=other.id if rest > ZERO else bank_gl,
            paid_to_id=bank_gl if rest > ZERO else other.id,
            paid_amount=amount, received_amount=amount,
            reference_no=txn.reference_number, reference_date=txn.date,
            remarks=payload.remarks or txn.description,
        ),
        user,
    )
    pe_id = pe.id
    pe = await pe_service.submit_payment_entry(db, pe_id, user)
    txn = await _get_transaction(db, txn_id, company_id)
    _add_match(txn, "Payment Entry", pe.id, pe.name, rest, created=True, user_id=user.id)
    await db.flush()
    await _refresh_clearance(db, company_id, bank_gl, "Payment Entry", pe.id, user.id)
    return await _finish(db, txn, "TRANSFER", user, company_id)


# --- lines that cancel each other ---------------------------------------------------------------


async def _pair(db: AsyncSession, txn: BankTransaction, other: BankTransaction, user: CurrentUser) -> None:
    a, b = _line_open(txn), _line_open(other)
    if txn.bank_account_id != other.bank_account_id:
        raise ValidationError("Both lines must be on the same bank account", field="other_transaction_id")
    if not a or abs(a + b) > TOLERANCE or _same_direction(a, b):
        raise ValidationError(
            "Only two opposite lines with the same open amount can cancel out", field="other_transaction_id",
        )
    _add_match(txn, PAIR, other.id, other.name, a, user_id=user.id)
    _add_match(other, PAIR, txn.id, txn.name, b, user_id=user.id)
    _refresh_line(other)
    other.modified_by = user.id


async def pair(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID, payload: BankTransactionPairIn, user: CurrentUser,
) -> BankTransaction:
    """Two opposite lines of the same amount cancel out (a debit the bank reversed): both
    are reconciled against each other, nothing is posted."""
    txn = await _get_transaction(db, txn_id, company_id)
    _require_open(txn)
    other = await _get_transaction(db, payload.other_transaction_id, company_id)
    _require_open(other)
    await _pair(db, txn, other, user)
    return await _finish(db, txn, "PAIR", user, company_id)


async def returned_cheque(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID,
    payload: BankTransactionReturnedChequeIn, user: CurrentUser,
) -> BankTransaction:
    """This withdrawal returns a cheque credited on the deposit line. The receipts matched
    to the deposit are cancelled (their invoices are due again), and the two lines are
    paired. Return charges are a separate line (a journal entry to Bank Charges)."""
    txn = await _get_transaction(db, txn_id, company_id)
    _require_open(txn)
    if Decimal(txn.withdrawal) <= ZERO:
        raise ValidationError("A returned cheque is a withdrawal line", field="deposit_transaction_id")
    deposit = await _get_transaction(db, payload.deposit_transaction_id, company_id)
    if deposit.bank_account_id != txn.bank_account_id or Decimal(deposit.deposit) <= ZERO:
        raise ValidationError("Pick the deposit line of the same bank account", field="deposit_transaction_id")
    if abs(Decimal(deposit.deposit) - abs(_line_open(txn))) > TOLERANCE:
        raise ValidationError("The deposit and the return are for different amounts", field="deposit_transaction_id")
    receipts = [m for m in deposit.matches if m.voucher_type == "Payment Entry"]
    others = [m for m in deposit.matches if m.voucher_type != "Payment Entry"]
    if others:
        raise ValidationError(
            "The deposit line is matched to something other than receipts; unmatch it first",
            field="deposit_transaction_id",
        )
    for m in receipts:
        pe = await db.get(PaymentEntry, m.voucher_id)
        if pe is not None and pe.docstatus != DOCSTATUS_CANCELLED:
            if pe.payment_type != "Receive":
                raise ValidationError(f"{pe.name} is not a receipt", field="deposit_transaction_id")
            await pe_service.cancel_payment_entry(db, pe.id, user)  # releases the deposit line too
    txn = await _get_transaction(db, txn_id, company_id)
    deposit = await _get_transaction(db, payload.deposit_transaction_id, company_id)
    await _pair(db, txn, deposit, user)
    return await _finish(db, txn, "RETURNED_CHEQUE", user, company_id)


# --- undo ---------------------------------------------------------------------------------------


async def _remove_match(db: AsyncSession, company_id: uuid.UUID, txn: BankTransaction,
                        match: BankTransactionMatch, user: CurrentUser) -> None:
    """Remove one match. A voucher the tool created is cancelled (which releases every line
    matched to it); a paired line loses its side of the pair too."""
    if match.voucher_type == PAIR:
        other = await db.get(BankTransaction, match.voucher_id)
        if other is not None:
            for om in list(other.matches):
                if om.voucher_type == PAIR and om.voucher_id == txn.id:
                    other.matches.remove(om)
            _refresh_line(other)
            other.modified_by = user.id
        txn.matches.remove(match)
        return
    voucher = await _load_voucher(db, match.voucher_type, match.voucher_id)
    live = voucher is not None and voucher.docstatus != DOCSTATUS_CANCELLED
    if live and match.created_voucher:
        if match.voucher_type == "Journal Entry":
            await je_service.cancel_journal_entry(db, match.voucher_id, user)
            # a tax deposit made from this line is undone with its journal
            await db.execute(update(TaxPayment).where(TaxPayment.journal_entry_id == match.voucher_id)
                             .values(docstatus=DOCSTATUS_CANCELLED))
            await db.commit()
        else:
            await pe_service.cancel_payment_entry(db, match.voucher_id, user)
        return  # cancelling released the match
    txn.matches.remove(match)
    await db.flush()
    ba = await db.get(BankAccount, txn.bank_account_id)
    if live and ba is not None and ba.gl_account_id is not None:
        await _refresh_clearance(db, company_id, ba.gl_account_id, match.voucher_type, match.voucher_id, user.id)


async def unmatch_one(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID, match_id: uuid.UUID, user: CurrentUser,
) -> BankTransaction:
    txn = await _get_transaction(db, txn_id, company_id)
    match = next((m for m in txn.matches if m.id == match_id), None)
    if match is None:
        raise NotFoundError("That match is not on this line")
    await _remove_match(db, company_id, txn, match, user)
    await db.flush()
    txn = await _get_transaction(db, txn_id, company_id)
    # What is left may now overshoot the line (a short receipt without its difference):
    # then the rest is undone too, rather than leave the line matched to more than it is.
    rest = sum((Decimal(m.amount) for m in txn.matches), ZERO)
    if txn.matches and (abs(rest) > abs(_signed(txn)) + TOLERANCE or not _same_direction(rest, _signed(txn))):
        for other_id in [m.id for m in txn.matches]:
            txn = await _get_transaction(db, txn_id, company_id)
            other = next((m for m in txn.matches if m.id == other_id), None)
            if other is not None:
                await _remove_match(db, company_id, txn, other, user)
                await db.flush()
        txn = await _get_transaction(db, txn_id, company_id)
    return await _finish(db, txn, "UNMATCH", user, company_id)


async def unreconcile(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID, user: CurrentUser
) -> BankTransaction:
    """Undo every match of the line. Vouchers the tool created from the line are
    cancelled (reversing their GL; a payment's invoices are due again); vouchers that were
    already in the books are only un-cleared."""
    txn = await _get_transaction(db, txn_id, company_id)
    if not txn.matches:
        raise ValidationError("This statement line is not reconciled")
    for match_id in [m.id for m in txn.matches]:
        txn = await _get_transaction(db, txn_id, company_id)
        match = next((m for m in txn.matches if m.id == match_id), None)
        if match is not None:
            await _remove_match(db, company_id, txn, match, user)
            await db.flush()
    txn = await _get_transaction(db, txn_id, company_id)
    return await _finish(db, txn, "UNRECONCILE", user, company_id)


async def release_matched_transactions(
    db: AsyncSession, voucher_type: str, voucher_id: uuid.UUID, *, user_id: uuid.UUID | None = None
) -> int:
    """Free every bank line matched to a voucher that is being cancelled. Called from
    Payment Entry / Journal Entry cancel so a voucher cancelled from its OWN screen never
    leaves a line reconciled against a cancelled document. The line's other matches stay.
    Does not commit (the caller does)."""
    matches = (await db.execute(
        select(BankTransactionMatch).where(
            BankTransactionMatch.voucher_type == voucher_type,
            BankTransactionMatch.voucher_id == voucher_id,
        )
    )).scalars().all()
    txn_ids = {m.bank_transaction_id for m in matches}
    if not txn_ids:
        return 0
    await db.execute(delete(BankTransactionMatch).where(
        BankTransactionMatch.voucher_type == voucher_type,
        BankTransactionMatch.voucher_id == voucher_id,
    ))
    # The bank no longer clears it: a cancelled voucher must not show "Cleared On".
    model = PaymentEntry if voucher_type == "Payment Entry" else JournalEntry
    await db.execute(update(model).where(model.id == voucher_id).values(clearance_date=None))
    for txn in (await db.execute(
        select(BankTransaction).where(BankTransaction.id.in_(txn_ids))
        .execution_options(populate_existing=True)
    )).scalars().all():
        await db.refresh(txn, attribute_names=["matches"])
        _refresh_line(txn)
        if user_id is not None:
            txn.modified_by = user_id
    await db.flush()
    return len(txn_ids)


async def delete_transaction(
    db: AsyncSession, company_id: uuid.UUID, txn_id: uuid.UUID, user: CurrentUser
) -> None:
    """Remove a mis-imported line (it must have no matches — unmatch first)."""
    txn = await _get_transaction(db, txn_id, company_id)
    if txn.matches:
        raise ValidationError("Unmatch this line before deleting it")
    await db.delete(txn)
    await log_audit(db, doctype="Bank Transaction", document_id=txn.id, action="DELETE",
                    user_id=user.id, company_id=company_id)
    await db.commit()


# --- auto-match ---------------------------------------------------------------------------------


async def auto_match(
    db: AsyncSession, company_id: uuid.UUID, bank_account_id: uuid.UUID, user: CurrentUser
) -> list[BankTransaction]:
    """Match every unmatched line that has one obvious voucher: exactly one open voucher of
    the line's amount, and either its reference is on the line, or no other line or voucher
    of that amount within 15 days competes for it."""
    ba = await _get_bank_account(db, bank_account_id, company_id)
    if ba.gl_account_id is None:
        raise ValidationError("This bank account has no ledger account set", field="bank_account_id")
    lines = (await db.execute(
        select(BankTransaction).where(
            BankTransaction.company_id == company_id,
            BankTransaction.bank_account_id == bank_account_id,
            BankTransaction.status == "Unreconciled",
        ).order_by(BankTransaction.date, BankTransaction.name)
    )).scalars().all()
    vouchers = await _open_vouchers(db, company_id, ba.gl_account_id)
    used: set[tuple[str, uuid.UUID]] = set()
    plan: list[tuple[uuid.UUID, _Voucher]] = []
    for txn in lines:
        target = _signed(txn)
        exact = [v for v in vouchers if v.key not in used and abs(v.open_amount - target) <= TOLERANCE]
        if not exact:
            continue
        by_ref = [v for v in exact if _reference_on_line(txn, v.reference_no)]
        pick = None
        if len(by_ref) == 1:
            pick = by_ref[0]
        else:
            near = [v for v in exact if abs((v.posting_date - txn.date).days) <= 15]
            rivals = [o for o in lines if o is not txn and abs(_signed(o) - target) <= TOLERANCE
                      and abs((o.date - txn.date).days) <= 15]
            if len(exact) == 1 and len(near) == 1 and not rivals:
                pick = near[0]
        if pick is not None:
            used.add(pick.key)
            plan.append((txn.id, pick))
    matched: list[BankTransaction] = []
    for txn_id, voucher in plan:
        txn = await _get_transaction(db, txn_id, company_id)
        _add_match(txn, voucher.voucher_type, voucher.voucher_id, voucher.voucher_no, voucher.open_amount,
                   user_id=user.id)
        _refresh_line(txn)
        txn.modified_by = user.id
        await db.flush()
        await _refresh_clearance(db, company_id, ba.gl_account_id, voucher.voucher_type, voucher.voucher_id,
                                 user.id)
        matched.append(txn)
    if matched:
        await log_audit(db, doctype="Bank Transaction", document_id=ba.id, action="AUTO_MATCH",
                        user_id=user.id, company_id=company_id)
    await db.commit()
    return [await _get_transaction(db, t.id, company_id) for t in matched]


# --- summary and the reconciliation statement ---------------------------------------------------


async def _latest_statement(db: AsyncSession, company_id: uuid.UUID, bank_account_id: uuid.UUID,
                            as_of: date | None = None) -> BankStatementImport | None:
    q = select(BankStatementImport).where(
        BankStatementImport.company_id == company_id,
        BankStatementImport.bank_account_id == bank_account_id,
        BankStatementImport.closing_balance.is_not(None),
        BankStatementImport.period_to.is_not(None),
    )
    if as_of is not None:
        q = q.where(BankStatementImport.period_to <= as_of)
    return await db.scalar(q.order_by(BankStatementImport.period_to.desc(),
                                      BankStatementImport.creation.desc()).limit(1))


def _money(value: Decimal | None) -> Decimal | None:
    """Rounded to the paisa for the screen and the PDF (sums of Numeric(21,6) columns and
    the pro-rated open amounts otherwise come back as 9841.000000000000000 or 0E-15)."""
    return None if value is None else Decimal(value).quantize(Decimal("0.01"))


async def reconciliation_statement(
    db: AsyncSession, company_id: uuid.UUID, bank_account_id: uuid.UUID, as_of: date | None = None,
) -> BankReconciliationStatement:
    """The bank reconciliation statement (BRS) on a date: the books' balance, adjusted for
    what only one side has, against the closing balance the statement printed.

    Without a date it is drawn up on the latest statement's closing date (today when no
    statement gives a closing balance)."""
    ba = await _get_bank_account(db, bank_account_id, company_id)
    if ba.gl_account_id is None:
        raise ValidationError("This bank account has no ledger account set", field="bank_account_id")
    statement = await _latest_statement(db, company_id, bank_account_id, as_of)
    if as_of is None:
        as_of = statement.period_to if statement is not None else date.today()
    gl = ba.gl_account_id
    books = await _books_balance(db, company_id, gl, as_of)

    not_presented: list[ReconStatementLine] = []
    not_credited: list[ReconStatementLine] = []
    for v in await _open_vouchers(db, company_id, gl, as_of):
        row = ReconStatementLine(
            kind=v.voucher_type, id=v.voucher_id, number=v.voucher_no, date=v.posting_date,
            reference=v.reference_no, description=v.party_name or v.remarks, amount=_money(abs(v.open_amount)),
        )
        (not_credited if v.open_amount > ZERO else not_presented).append(row)

    credits: list[ReconStatementLine] = []
    debits: list[ReconStatementLine] = []
    lines = (await db.execute(
        select(BankTransaction).where(
            BankTransaction.company_id == company_id,
            BankTransaction.bank_account_id == bank_account_id,
            BankTransaction.date <= as_of,
            BankTransaction.status != "Reconciled",
        ).order_by(BankTransaction.date, BankTransaction.name)
    )).scalars().all()
    for txn in lines:
        # Matches made by lines dated after as_of don't count yet; a line's own matches do.
        open_part = _line_open(txn)
        if abs(open_part) <= Decimal("0.005"):
            continue
        row = ReconStatementLine(
            kind=PAIR, id=txn.id, number=txn.name, date=txn.date, reference=txn.reference_number,
            description=txn.description, amount=_money(abs(open_part)),
        )
        (credits if open_part > ZERO else debits).append(row)

    def total(rows: list[ReconStatementLine]) -> Decimal:
        return _money(sum((r.amount for r in rows), ZERO))

    books = _money(books)
    expected = books + total(not_presented) - total(not_credited) + total(credits) - total(debits)
    closing = (_money(Decimal(statement.closing_balance))
               if statement is not None and statement.period_to == as_of else None)
    return BankReconciliationStatement(
        bank_account_id=bank_account_id, account_name=ba.account_name, gl_account_id=gl, as_of=as_of,
        balance_per_books=books,
        payments_not_presented=not_presented, receipts_not_credited=not_credited,
        credits_not_in_books=credits, debits_not_in_books=debits,
        total_payments_not_presented=total(not_presented), total_receipts_not_credited=total(not_credited),
        total_credits_not_in_books=total(credits), total_debits_not_in_books=total(debits),
        expected_closing_balance=expected,
        statement_date=statement.period_to if closing is not None else None,
        statement_closing_balance=closing,
        difference=(closing - expected) if closing is not None else None,
    )


async def summary(
    db: AsyncSession, company_id: uuid.UUID, bank_account_id: uuid.UUID
) -> BankReconciliationSummary:
    """The screen's cards, all on one date (see :class:`BankReconciliationSummary`).

    They are read off the reconciliation statement for that date, so the cards and the BRS
    can never disagree: cleared balance = books - (receipts not credited - payments not
    presented); unmatched lines = credits - debits not in the books; difference = statement
    - cleared balance. (The cards used to mix today's books with the statement date's BRS,
    and showed the BRS residual as "Difference": that is zero by construction whenever the
    statement is complete, so it read ₹0.00 with nothing matched.)"""
    ba = await _get_bank_account(db, bank_account_id, company_id)
    counts = (
        await db.execute(
            select(BankTransaction.status, func.count())
            .where(BankTransaction.company_id == company_id, BankTransaction.bank_account_id == bank_account_id)
            .group_by(BankTransaction.status)
        )
    ).all()
    total = reconciled = partial = unreconciled = 0
    for status, n in counts:
        total += n
        if status == "Reconciled":
            reconciled += n
        elif status == "Partially Reconciled":
            partial += n
        else:
            unreconciled += n

    if ba.gl_account_id is None:
        return BankReconciliationSummary(
            bank_account_id=bank_account_id, gl_account_id=None,
            total=total, reconciled=reconciled, partially_reconciled=partial, unreconciled=unreconciled,
            unreconciled_amount=ZERO, balance_per_books=ZERO, cleared_balance=ZERO, balance_per_bank=ZERO,
        )

    brs = await reconciliation_statement(db, company_id, bank_account_id)
    uncleared = brs.total_receipts_not_credited - brs.total_payments_not_presented
    cleared = brs.balance_per_books - uncleared
    unmatched = brs.total_credits_not_in_books - brs.total_debits_not_in_books
    closing = brs.statement_closing_balance
    today = date.today()
    books_today = (brs.balance_per_books if brs.as_of == today
                   else _money(await _books_balance(db, company_id, ba.gl_account_id)))
    return BankReconciliationSummary(
        bank_account_id=bank_account_id, gl_account_id=ba.gl_account_id, as_of=brs.as_of,
        total=total, reconciled=reconciled, partially_reconciled=partial, unreconciled=unreconciled,
        unmatched_lines=len(brs.credits_not_in_books) + len(brs.debits_not_in_books),
        unmatched_deposits=brs.total_credits_not_in_books, unmatched_withdrawals=brs.total_debits_not_in_books,
        unreconciled_amount=unmatched,
        balance_per_books=brs.balance_per_books, balance_per_books_today=books_today,
        uncleared_vouchers=len(brs.receipts_not_credited) + len(brs.payments_not_presented),
        uncleared_amount=uncleared, cleared_balance=cleared, balance_per_bank=cleared,
        statement_date=brs.statement_date, statement_closing_balance=closing,
        expected_closing_balance=brs.expected_closing_balance,
        difference=(closing - cleared) if closing is not None else None,
        unexplained_difference=brs.difference,
    )
