"""Bank statement import (docs/PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md §3.1).

Preview a file (parse it, flag lines already imported), then import the lines with the
statement's own period and opening/closing balance. The closing balance is what the
reconciliation statement checks the books against.

Duplicates: a line's fingerprint is its account, date, amounts, reference and description.
The k-th copy of a fingerprint in a file is "already imported" when the account already
holds k lines with that fingerprint — so a statement that genuinely has two identical lines
(two ₹59 SMS charges on one day) imports both, and importing the file again adds neither.
"""

from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationError
from app.core.naming import get_next_name
from app.core.security import CurrentUser
from app.models.accounts import BankAccount, BankStatementImport, BankTransaction, BankTransactionMatch
from app.schemas.accounts.payments import (
    BalanceBreakOut,
    BankTransactionImportRow,
    StatementBalanceIn,
    StatementImportIn,
    StatementImportOut,
    StatementPreview,
    StatementPreviewRow,
)
from app.services.accounts_common import NAMING_SERIES, get_company
from app.services.audit import log_audit
from app.services.bank_statement_parser import (
    StatementParseError,
    file_hash,
    line_fingerprint,
    parse_statement,
    parse_tabular,
)
from app.services.bank_statement_pdf import MAX_PDF_BYTES, read_pdf_rows

ZERO = Decimal("0")
MAX_FILE_BYTES = 5 * 1024 * 1024


async def _bank_account(db: AsyncSession, company_id: uuid.UUID, bank_account_id: uuid.UUID) -> BankAccount:
    ba = await db.get(BankAccount, bank_account_id)
    if ba is None or ba.company_id != company_id:
        raise NotFoundError("Bank account not found")
    return ba


async def _ensure_fingerprints(db: AsyncSession, company_id: uuid.UUID, bank_account_id: uuid.UUID) -> None:
    """Lines from before fingerprints existed (seeded, migrated) get theirs now."""
    rows = (await db.execute(
        select(BankTransaction).where(
            BankTransaction.company_id == company_id,
            BankTransaction.bank_account_id == bank_account_id,
            BankTransaction.fingerprint.is_(None),
        )
    )).scalars().all()
    for txn in rows:
        txn.fingerprint = line_fingerprint(
            bank_account_id, txn.date, txn.deposit, txn.withdrawal, txn.reference_number, txn.description,
        )
    if rows:
        await db.flush()


async def _existing(db: AsyncSession, company_id: uuid.UUID, bank_account_id: uuid.UUID,
                    fingerprints: set[str], dates: set[date]) -> tuple[Counter, set[tuple[date, Decimal]]]:
    """(lines per fingerprint already on the account, (date, signed amount) already there)."""
    await _ensure_fingerprints(db, company_id, bank_account_id)
    have: Counter = Counter()
    if fingerprints:
        for fp, n in (await db.execute(
            select(BankTransaction.fingerprint, func.count()).where(
                BankTransaction.company_id == company_id,
                BankTransaction.bank_account_id == bank_account_id,
                BankTransaction.fingerprint.in_(fingerprints),
            ).group_by(BankTransaction.fingerprint)
        )).all():
            have[fp] = n
    same_day: set[tuple[date, Decimal]] = set()
    if dates:
        for d, dep, wd in (await db.execute(
            select(BankTransaction.date, BankTransaction.deposit, BankTransaction.withdrawal).where(
                BankTransaction.company_id == company_id,
                BankTransaction.bank_account_id == bank_account_id,
                BankTransaction.date.in_(dates),
            )
        )).all():
            same_day.add((d, (Decimal(dep) - Decimal(wd)).quantize(Decimal("0.01"))))
    return have, same_day


def _mark_duplicates(fps: list[str | None], have: Counter) -> list[bool]:
    """The k-th copy of a fingerprint is a duplicate when the account already has k."""
    seen: Counter = Counter()
    out = []
    for fp in fps:
        if fp is None:
            out.append(False)
            continue
        seen[fp] += 1
        out.append(seen[fp] <= have.get(fp, 0))
    return out


async def preview(
    db: AsyncSession, user: CurrentUser, *, bank_account_id: uuid.UUID, data: bytes, filename: str,
    mapping: dict[str, str | None] | None = None, password: str | None = None,
) -> StatementPreview:
    company = await get_company(db, user.company_id)
    await _bank_account(db, company.id, bank_account_id)
    is_pdf = data[:5] == b"%PDF-"
    limit = MAX_PDF_BYTES if is_pdf else MAX_FILE_BYTES
    if len(data) > limit:
        raise ValidationError(f"The file is larger than {limit // (1024 * 1024)} MB", field="file")
    pdf_pages = None
    warnings: list[str] = []
    try:
        if is_pdf:  # text layer, read locally: the file never leaves the server
            rows, pdf_pages = await asyncio.to_thread(read_pdf_rows, data, password)
            parsed = parse_tabular(rows, "PDF", mapping)
            if parsed.opening_balance is None:
                warnings.append("This PDF has no running-balance column, so missing lines cannot be "
                                "detected. Check the count against the statement.")
        else:
            parsed = parse_statement(data, filename, mapping)
    except StatementParseError as exc:
        raise ValidationError(str(exc), field="file") from exc

    fps = [
        line_fingerprint(bank_account_id, ln.date, ln.deposit, ln.withdrawal, ln.reference_number, ln.description)
        if ln.date and not ln.error else None
        for ln in parsed.lines
    ]
    have, same_day = await _existing(
        db, company.id, bank_account_id, {f for f in fps if f}, {ln.date for ln in parsed.lines if ln.date},
    )
    dupes = _mark_duplicates(fps, have)
    rows = []
    for ln, dup in zip(parsed.lines, dupes, strict=True):
        possible = (not dup and ln.date is not None and not ln.error
                    and (ln.date, ln.signed.quantize(Decimal("0.01"))) in same_day)
        rows.append(StatementPreviewRow(
            row_no=ln.row_no, date=ln.date, description=ln.description, reference_number=ln.reference_number,
            deposit=ln.deposit, withdrawal=ln.withdrawal, balance=ln.balance, error=ln.error,
            duplicate=dup, possible_duplicate=possible,
        ))
    digest = file_hash(data)
    previous = await db.scalar(
        select(BankStatementImport).where(
            BankStatementImport.company_id == company.id,
            BankStatementImport.bank_account_id == bank_account_id,
            BankStatementImport.file_hash == digest,
        ).order_by(BankStatementImport.creation.desc()).limit(1)
    )
    errors = sum(1 for r in rows if r.error)
    duplicates = sum(1 for r in rows if r.duplicate)
    return StatementPreview(
        file_name=filename, file_hash=digest, source_format=parsed.source_format,
        detected_layout=parsed.layout, headers=parsed.headers, mapping=parsed.mapping, rows=rows,
        period_from=parsed.period_from, period_to=parsed.period_to,
        opening_balance=parsed.opening_balance, closing_balance=parsed.closing_balance,
        balance_breaks=[BalanceBreakOut(row_no=b.row_no, expected=b.expected, found=b.found)
                        for b in parsed.balance_breaks],
        skipped_rows=parsed.skipped_rows, reversed_order=parsed.reversed_order,
        new_lines=len(rows) - errors - duplicates, duplicate_lines=duplicates, error_lines=errors,
        previous_import_name=previous.file_name if previous else None,
        previous_import_on=previous.creation.date() if previous else None,
        pdf_pages=pdf_pages, warnings=warnings,
    )


@dataclass
class CreatedLines:
    created: list[BankTransaction] = field(default_factory=list)
    skipped: int = 0


async def create_lines(
    db: AsyncSession, user: CurrentUser, *, bank_account_id: uuid.UUID, rows: list[BankTransactionImportRow],
    skip_duplicates: bool, statement: BankStatementImport | None,
) -> CreatedLines:
    """Add statement lines (deposit OR withdrawal each), skipping ones already imported.
    Does not commit."""
    company = await get_company(db, user.company_id)
    ba = await _bank_account(db, company.id, bank_account_id)
    for row in rows:
        deposit, withdrawal = Decimal(row.deposit or 0), Decimal(row.withdrawal or 0)
        if deposit and withdrawal:
            raise ValidationError("A statement line is either a deposit or a withdrawal, not both")
        if not deposit and not withdrawal:
            raise ValidationError("A statement line needs a deposit or a withdrawal amount")
    fps = [line_fingerprint(ba.id, r.date, r.deposit, r.withdrawal, r.reference_number, r.description) for r in rows]
    dupes = [False] * len(rows)
    if skip_duplicates:
        have, _ = await _existing(db, company.id, ba.id, set(fps), set())
        dupes = _mark_duplicates(fps, have)
    out = CreatedLines()
    for row, fp, dup in zip(rows, fps, dupes, strict=True):
        if dup:
            out.skipped += 1
            continue
        amount = Decimal(row.deposit or 0) + Decimal(row.withdrawal or 0)
        name = await get_next_name(db, NAMING_SERIES["Bank Transaction"], company.id, on_date=row.date)
        txn = BankTransaction(
            id=uuid.uuid4(), company_id=company.id, name=name, bank_account_id=ba.id,
            statement_import_id=statement.id if statement else None,
            date=row.date, description=row.description, reference_number=row.reference_number,
            deposit=Decimal(row.deposit or 0), withdrawal=Decimal(row.withdrawal or 0), balance=row.balance,
            fingerprint=fp, allocated_amount=ZERO, unallocated_amount=amount, status="Unreconciled", matches=[],
            owner=user.id, modified_by=user.id,
        )
        db.add(txn)
        out.created.append(txn)
    await db.flush()
    await log_audit(db, doctype="Bank Transaction", document_id=ba.id, action="IMPORT",
                    user_id=user.id, company_id=company.id)
    return out


async def import_statement(db: AsyncSession, payload: StatementImportIn, user: CurrentUser):
    """Create the statement record and its lines. Returns (statement, created lines, skipped)."""
    company = await get_company(db, user.company_id)
    await _bank_account(db, company.id, payload.bank_account_id)
    dates = [r.date for r in payload.rows]
    statement = BankStatementImport(
        id=uuid.uuid4(), company_id=company.id, bank_account_id=payload.bank_account_id,
        file_name=payload.file_name, file_hash=payload.file_hash, source_format=payload.source_format,
        detected_layout=payload.detected_layout, period_from=min(dates), period_to=max(dates),
        opening_balance=payload.opening_balance, closing_balance=payload.closing_balance,
        owner=user.id, modified_by=user.id,
    )
    db.add(statement)
    await db.flush()
    result = await create_lines(
        db, user, bank_account_id=payload.bank_account_id, rows=payload.rows,
        skip_duplicates=payload.skip_duplicates, statement=statement,
    )
    statement.lines_imported = len(result.created)
    statement.lines_skipped = result.skipped
    await db.commit()
    return statement, result


async def set_balance(db: AsyncSession, payload: StatementBalanceIn, user: CurrentUser) -> BankStatementImport:
    """A closing balance read off a statement (a paper one, or one imported without a
    balance column)."""
    company = await get_company(db, user.company_id)
    await _bank_account(db, company.id, payload.bank_account_id)
    statement = BankStatementImport(
        id=uuid.uuid4(), company_id=company.id, bank_account_id=payload.bank_account_id,
        source_format="Balance", period_to=payload.as_of, closing_balance=payload.closing_balance,
        owner=user.id, modified_by=user.id,
    )
    db.add(statement)
    await db.flush()
    await log_audit(db, doctype="Bank Transaction", document_id=payload.bank_account_id, action="STATEMENT_BALANCE",
                    user_id=user.id, company_id=company.id)
    await db.commit()
    return statement


async def list_imports(db: AsyncSession, company_id: uuid.UUID, bank_account_id: uuid.UUID) -> list[StatementImportOut]:
    statements = (await db.execute(
        select(BankStatementImport).where(
            BankStatementImport.company_id == company_id,
            BankStatementImport.bank_account_id == bank_account_id,
        ).order_by(BankStatementImport.creation.desc())
    )).scalars().all()
    matched = dict((await db.execute(
        select(BankTransaction.statement_import_id, func.count(func.distinct(BankTransaction.id)))
        .join(BankTransactionMatch, BankTransactionMatch.bank_transaction_id == BankTransaction.id)
        .where(BankTransaction.company_id == company_id, BankTransaction.bank_account_id == bank_account_id)
        .group_by(BankTransaction.statement_import_id)
    )).all())
    out = []
    for s in statements:
        item = StatementImportOut.model_validate(s)
        item.matched_lines = matched.get(s.id, 0)
        out.append(item)
    return out


async def delete_import(db: AsyncSession, company_id: uuid.UUID, statement_id: uuid.UUID, user: CurrentUser) -> int:
    """Take an import back: its lines go too, which is allowed only while none is matched."""
    statement = await db.get(BankStatementImport, statement_id)
    if statement is None or statement.company_id != company_id:
        raise NotFoundError("Statement not found")
    lines = (await db.execute(
        select(BankTransaction).where(BankTransaction.statement_import_id == statement_id)
    )).scalars().all()
    if any(t.matches for t in lines):
        raise ValidationError(
            "Some lines of this statement are matched. Unmatch them first, then delete the statement."
        )
    for t in lines:
        await db.delete(t)
    await db.delete(statement)
    await log_audit(db, doctype="Bank Transaction", document_id=statement.bank_account_id,
                    action="DELETE_STATEMENT", user_id=user.id, company_id=company_id)
    await db.commit()
    return len(lines)
