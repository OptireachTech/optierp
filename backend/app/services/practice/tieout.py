"""Tie-out: compare the old system's trial balance with the client's books, ledger by ledger.

POC (docs/CA_CS_CLIENT_ONBOARDING_PLAN.md §11, §6.3). For a CA, "the migration worked"
means *the books here equal the books there at the cut-off*. The tester uploads the old
system's trial balance (CSV or Excel, as Tally, Busy or Zoho export it) and an as-of date.

Three stages, the first two pure so they are tested without a database:

1. ``parse_trial_balance`` finds the header row, the name column and either debit/credit
   columns or one balance column (preferring *closing* columns when the sheet has opening
   ones too), and reads Indian-format amounts: ``1,23,456.00``, ``(500)``, ``12,000 Dr``.
2. ``match_rows`` resolves each source name to an account — first through the migration's
   own name mappings (so a ledger renamed during import still matches), then by exact
   name, then by the migration's normalised name — and compares balances. Groups compare
   against their rolled-up total, so a summary TB works as well as a detailed one.
3. ``run_tie_out`` reads the client's balances as of the date in a session scoped to the
   client's company, and stores the result in the firm's tenant.

Sign convention everywhere: debit positive, credit negative.
"""

from __future__ import annotations

import base64
import csv
import io
import re
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory, set_company_context
from app.core.exceptions import PermissionDeniedError, ValidationError
from app.core.security import CurrentUser
from app.models.migration import MigrationMapping
from app.models.practice import PracticeClient, PracticeTieOut
from app.services.financial_reports._helpers import _account_map, _balances, _rollup
from app.services.migration.mapping import normalise_name
from app.services.practice.checklist import user_can_open_books

ZERO = Decimal("0")
_NAME_WORDS = ("particulars", "account", "ledger", "name", "head")
_SKIP_NAMES = {"grand total", "total", "totals"}
MAX_ROWS = 5000


@dataclass(frozen=True)
class SourceRow:
    name: str
    balance: Decimal  # debit positive


@dataclass(frozen=True)
class AccountInfo:
    id: uuid.UUID
    name: str
    is_group: bool
    path: str
    balance: Decimal  # rolled up for groups


# --- 1. parsing --------------------------------------------------------------------


def parse_amount(raw: object) -> Decimal | None:
    """``1,23,456.00`` / ``(500)`` / ``-500`` / ``12,000 Dr`` / ``12,000.00 Cr`` → signed Decimal."""
    if raw is None:
        return None
    if isinstance(raw, (int, float, Decimal)):
        return Decimal(str(raw))
    text = str(raw).strip()
    if not text or text in {"-", "--"}:
        return None
    sign = 1
    low = text.lower()
    if low.endswith("cr"):
        sign, text = -1, text[:-2]
    elif low.endswith("dr"):
        text = text[:-2]
    text = text.strip()
    if text.startswith("(") and text.endswith(")"):
        sign, text = -sign, text[1:-1]
    text = re.sub(r"[,\s₹]", "", text)
    if text.startswith("-"):
        sign, text = -sign, text[1:]
    try:
        return sign * Decimal(text)
    except InvalidOperation:
        return None


def _read_grid(file_name: str, content: bytes) -> list[list[object]]:
    if file_name.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook  # noqa: PLC0415

        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        return [list(r) for r in ws.iter_rows(values_only=True)]
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = content.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValidationError("Could not read the file's text encoding")
    dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|") if text.strip() else csv.excel
    return [list(r) for r in csv.reader(io.StringIO(text), dialect)]


def _label(cell: object) -> str:
    return re.sub(r"\s+", " ", str(cell or "")).strip().lower()


def _is_debit(label: str) -> bool:
    return "debit" in label or bool(re.search(r"\bdr\b", label))


def _is_credit(label: str) -> bool:
    return "credit" in label or bool(re.search(r"\bcr\b", label))


def _pick(cols: list[int], labels: list[str]) -> int | None:
    if not cols:
        return None
    closing = [c for c in cols if "closing" in labels[c]]
    return (closing or cols)[-1]  # closing columns sit to the right of opening ones


def parse_trial_balance(file_name: str, content: bytes) -> list[SourceRow]:
    grid = _read_grid(file_name, content)
    header = next(
        (i for i, row in enumerate(grid[:40]) if any(w in _label(c) for c in row for w in _NAME_WORDS)), None
    )
    if header is None:
        raise ValidationError(
            "Could not find the header row. The sheet needs a column called Particulars, Account or "
            "Ledger, and Debit/Credit or Closing Balance columns."
        )
    labels = [_label(c) for c in grid[header]]
    # Stacked headers: "Closing Balance" above "Debit | Credit", and Tally's Excel export
    # puts the company name (and the period) above that again. Merge the label rows down
    # to the one that names Debit/Credit, carrying each upper label across the columns
    # it spans. Rows with amounts are data, so the look-ahead stops at the first one.
    for depth in range(1, 4):
        if header + depth >= len(grid):
            break
        if any(parse_amount(c) is not None for c in grid[header + depth]):
            break
        if any(_is_debit(_label(c)) or _is_credit(_label(c)) for c in grid[header + depth]):
            for row in grid[header + 1:header + depth + 1]:
                below = [_label(c) for c in row]
                carried, merged = "", []
                for i in range(max(len(labels), len(below))):
                    top = labels[i] if i < len(labels) else ""
                    carried = top or carried
                    merged.append(f"{carried} {below[i] if i < len(below) else ''}".strip())
                labels = merged
            header += depth
            break
    name_col = next(i for i, lab in enumerate(labels) if any(w in lab for w in _NAME_WORDS))
    debit_col = _pick([i for i, lab in enumerate(labels) if i != name_col and _is_debit(lab)], labels)
    credit_col = _pick([i for i, lab in enumerate(labels) if i != name_col and _is_credit(lab)], labels)
    balance_col = _pick(
        [i for i, lab in enumerate(labels)
         if i != name_col and ("closing" in lab or "balance" in lab or lab in {"amount", "net"})
         and not _is_debit(lab) and not _is_credit(lab)],
        labels,
    )
    if (debit_col is None or credit_col is None) and balance_col is None:
        raise ValidationError("Found the account column but no Debit/Credit or Closing Balance column")

    rows: list[SourceRow] = []
    for raw in grid[header + 1:]:
        if name_col >= len(raw):
            continue
        name = str(raw[name_col] or "").strip()
        if not name or name.lower() in _SKIP_NAMES:
            continue

        def cell(i: int | None) -> Decimal | None:
            return parse_amount(raw[i]) if i is not None and i < len(raw) else None

        if debit_col is not None and credit_col is not None:
            dr, cr = cell(debit_col), cell(credit_col)
            if dr is None and cr is None:
                continue
            balance = abs(dr or ZERO) - abs(cr or ZERO)
        else:
            value = cell(balance_col)
            if value is None:
                continue
            balance = value
        rows.append(SourceRow(name=name, balance=balance))
        if len(rows) > MAX_ROWS:
            raise ValidationError(f"More than {MAX_ROWS} rows; upload the trial balance, not a ledger")
    if not rows:
        raise ValidationError("No ledger rows with amounts were found under the header")
    return rows


# --- 2. matching -------------------------------------------------------------------


def match_rows(
    source: list[SourceRow],
    accounts: list[AccountInfo],
    mappings: dict[str, uuid.UUID],
    tolerance: Decimal = Decimal("1.00"),
) -> tuple[dict, list[dict]]:
    by_id = {a.id: a for a in accounts}
    by_exact: dict[str, AccountInfo] = {}
    by_norm: dict[str, AccountInfo] = {}
    for a in sorted(accounts, key=lambda a: a.is_group):  # leaves win a name clash
        by_exact.setdefault(a.name.strip().lower(), a)
        by_norm.setdefault(normalise_name(a.name), a)
    mapped = {normalise_name(k): v for k, v in mappings.items()}

    rows: list[dict] = []
    matched_paths: list[str] = []
    for src in source:
        account, method = None, None
        if (aid := mapped.get(normalise_name(src.name))) and aid in by_id:
            account, method = by_id[aid], "migration mapping"
        elif (a := by_exact.get(src.name.strip().lower())) is not None:
            account, method = a, "exact name"
        elif (a := by_norm.get(normalise_name(src.name))) is not None:
            account, method = a, "similar name"
        if account is None:
            rows.append({"source_name": src.name, "source_balance": str(src.balance),
                         "status": "only_in_source"})
            continue
        matched_paths.append(account.path)
        diff = account.balance - src.balance
        rows.append({
            "source_name": src.name, "source_balance": str(src.balance),
            "account_id": str(account.id), "account_name": account.name,
            "optierp_balance": str(account.balance), "difference": str(diff),
            "status": "matched" if abs(diff) <= tolerance else "difference", "match_method": method,
        })

    def covered(path: str) -> bool:
        # A leaf is accounted for if it, or a group above it, appeared in the source.
        return any(path == p or path.startswith(p + ".") for p in matched_paths)

    for a in accounts:
        if not a.is_group and abs(a.balance) > tolerance and not covered(a.path):
            rows.append({"account_id": str(a.id), "account_name": a.name,
                         "optierp_balance": str(a.balance), "status": "only_in_optierp"})

    summary = {s: sum(1 for r in rows if r["status"] == s)
               for s in ("matched", "difference", "only_in_source", "only_in_optierp")}
    summary["source_rows"] = len(source)
    summary["tolerance"] = str(tolerance)
    return summary, rows


# --- 3. orchestration --------------------------------------------------------------


async def _client_accounts(
    db: AsyncSession, company_id: uuid.UUID, as_of: date
) -> tuple[list[AccountInfo], dict[str, uuid.UUID]]:
    accounts = await _account_map(db, company_id)
    leaf_net = {aid: d - c for aid, (d, c) in (await _balances(db, company_id, to_date=as_of)).items()}
    rolled = _rollup(accounts, leaf_net)
    infos = [
        AccountInfo(id=a.id, name=a.account_name, is_group=a.is_group, path=str(a.path),
                    balance=rolled.get(a.id, ZERO))
        for a in accounts.values()
    ]
    mappings = {
        m.source_name: m.target_id
        for m in (
            await db.scalars(
                select(MigrationMapping).where(
                    MigrationMapping.company_id == company_id,
                    MigrationMapping.target_doctype == "Account",
                    MigrationMapping.target_id.is_not(None),
                )
            )
        ).all()
        if m.target_id is not None
    }
    return infos, mappings


async def run_tie_out(
    db: AsyncSession,
    client: PracticeClient,
    *,
    as_of: date,
    file_name: str,
    content_base64: str,
    tolerance: Decimal,
    user: CurrentUser,
) -> PracticeTieOut:
    if client.books_company_id is None:
        raise ValidationError("This client has no books company to compare against")
    if not await user_can_open_books(db, user, client.books_company_id):
        raise PermissionDeniedError("You do not have access to this client's books")
    try:
        content = base64.b64decode(content_base64, validate=True)
    except ValueError as exc:
        raise ValidationError("The file could not be decoded") from exc
    source = parse_trial_balance(file_name, content)

    async with async_session_factory() as books_db:
        await set_company_context(books_db, client.books_company_id)
        accounts, mappings = await _client_accounts(books_db, client.books_company_id, as_of)

    summary, rows = match_rows(source, accounts, mappings, tolerance)
    tie_out = PracticeTieOut(
        company_id=client.company_id, practice_client_id=client.id, as_of_date=as_of,
        file_name=file_name, summary=summary, rows=rows, owner=user.id, modified_by=user.id,
    )
    db.add(tie_out)
    await db.commit()
    await db.refresh(tie_out)
    return tie_out


async def latest_tie_out(db: AsyncSession, client: PracticeClient) -> PracticeTieOut | None:
    return await db.scalar(
        select(PracticeTieOut)
        .where(PracticeTieOut.practice_client_id == client.id)
        .order_by(PracticeTieOut.creation.desc())
        .limit(1)
    )

