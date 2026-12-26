"""AOC-4 figures: the balance sheet and the statement of profit and loss, in the heads of Schedule III.

Workbench plan 2.3. AOC-4 asks for the financial statements line by line, in the heads of Schedule
III (Division I for a company that does not follow Ind AS). Two sources, one answer:

* **The ledger**, when the company's books are kept here. Each account is placed under a head from its
  account type, the group it sits in, or its name, and the reason is shown. An account that cannot be
  placed safely (a loan, which may be long-term or short-term; an investment, current or not) is left
  unplaced and listed, never guessed. The CS can place, move or leave out any account; that choice is
  kept and carried to later years.
* **An upload**, for a company whose books are kept elsewhere: a sheet of heads and amounts, for the
  year and the preceding year, in the template this module gives.

The figures are checked, not trusted: the balance sheet must balance, and the profit in the statement
of profit and loss must be the movement in the surplus. A difference is shown with its amount.

Not done: Division II (Ind AS) and the NBFC layouts, the notes to accounts, and XBRL. Cost of materials,
purchases of stock-in-trade and changes in inventories come out of the books as one figure
(perpetual inventory books them as cost of goods sold), so the sheet says they are to be split.
"""

from __future__ import annotations

import csv
import io
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError
from app.core.security import CurrentUser
from app.models.accounts import Account, GLEntry
from app.models.secretarial import SecretarialAoc4Statement, SecretarialEntity
from app.services.audit import log_audit
from app.services.secretarial.common import fy_period

ZERO = Decimal(0)
EXCLUDE = "exclude"


@dataclass(frozen=True)
class Head:
    code: str
    label: str
    part: str  # equity_liabilities | assets | income | expenses | tax
    group: str


HEADS: tuple[Head, ...] = (
    Head("share_capital", "Share capital", "equity_liabilities", "Shareholders' funds"),
    Head("reserves_surplus", "Reserves and surplus", "equity_liabilities", "Shareholders' funds"),
    Head("share_warrants", "Money received against share warrants", "equity_liabilities", "Shareholders' funds"),
    Head("share_application", "Share application money pending allotment", "equity_liabilities", "Share application money"),
    Head("long_term_borrowings", "Long-term borrowings", "equity_liabilities", "Non-current liabilities"),
    Head("deferred_tax_liabilities", "Deferred tax liabilities (net)", "equity_liabilities", "Non-current liabilities"),
    Head("other_long_term_liabilities", "Other long-term liabilities", "equity_liabilities", "Non-current liabilities"),
    Head("long_term_provisions", "Long-term provisions", "equity_liabilities", "Non-current liabilities"),
    Head("short_term_borrowings", "Short-term borrowings", "equity_liabilities", "Current liabilities"),
    Head("trade_payables", "Trade payables", "equity_liabilities", "Current liabilities"),
    Head("other_current_liabilities", "Other current liabilities", "equity_liabilities", "Current liabilities"),
    Head("short_term_provisions", "Short-term provisions", "equity_liabilities", "Current liabilities"),
    Head("ppe", "Property, plant and equipment", "assets", "Non-current assets"),
    Head("intangible_assets", "Intangible assets", "assets", "Non-current assets"),
    Head("cwip", "Capital work-in-progress", "assets", "Non-current assets"),
    Head("intangibles_under_development", "Intangible assets under development", "assets", "Non-current assets"),
    Head("non_current_investments", "Non-current investments", "assets", "Non-current assets"),
    Head("deferred_tax_assets", "Deferred tax assets (net)", "assets", "Non-current assets"),
    Head("long_term_loans_advances", "Long-term loans and advances", "assets", "Non-current assets"),
    Head("other_non_current_assets", "Other non-current assets", "assets", "Non-current assets"),
    Head("current_investments", "Current investments", "assets", "Current assets"),
    Head("inventories", "Inventories", "assets", "Current assets"),
    Head("trade_receivables", "Trade receivables", "assets", "Current assets"),
    Head("cash", "Cash and cash equivalents", "assets", "Current assets"),
    Head("short_term_loans_advances", "Short-term loans and advances", "assets", "Current assets"),
    Head("other_current_assets", "Other current assets", "assets", "Current assets"),
    Head("revenue", "Revenue from operations", "income", "Income"),
    Head("other_income", "Other income", "income", "Income"),
    Head("materials_and_stock", "Cost of materials consumed, purchases of stock-in-trade and changes in inventories",
         "expenses", "Expenses"),
    Head("employee_benefits", "Employee benefits expense", "expenses", "Expenses"),
    Head("finance_costs", "Finance costs", "expenses", "Expenses"),
    Head("depreciation", "Depreciation and amortisation expense", "expenses", "Expenses"),
    Head("other_expenses", "Other expenses", "expenses", "Expenses"),
    Head("exceptional_items", "Exceptional items", "expenses", "Exceptional items"),
    Head("current_tax", "Current tax", "tax", "Tax expense"),
    Head("deferred_tax", "Deferred tax", "tax", "Tax expense"),
)
BY_CODE = {h.code: h for h in HEADS}
BALANCE_SHEET_PARTS = ("equity_liabilities", "assets")

# Heads a ledger account may leave unplaced, with the question the CS has to answer.
_INTANGIBLE_WORDS = ("software", "goodwill", "patent", "trademark", "trade mark", "copyright", "licence", "license", "intangible")
_EMPLOYEE_WORDS = ("salary", "salaries", "wages", "bonus", "gratuity", "provident", "staff welfare", "employee", "payroll", "esic")


def _ancestors(account: Account, accounts: dict[uuid.UUID, Account]) -> list[str]:
    names, seen, cur = [], set(), accounts.get(account.parent_account_id) if account.parent_account_id else None
    while cur is not None and cur.id not in seen:
        seen.add(cur.id)
        names.append(cur.account_name.strip().lower())
        cur = accounts.get(cur.parent_account_id) if cur.parent_account_id else None
    return names


def auto_head(account: Account, accounts: dict[uuid.UUID, Account]) -> tuple[str | None, str]:
    """The Schedule III head an account goes under, and why; ``None`` when it cannot be told."""
    name = account.account_name.strip().lower()
    groups = _ancestors(account, accounts)
    kind = account.account_type or ""

    def under(*group_names: str) -> str | None:
        return next((g for g in group_names if g in groups), None)

    if account.root_type == "Asset":
        if kind in ("Fixed Asset", "Accumulated Depreciation") or under("fixed assets"):
            if any(w in name for w in _INTANGIBLE_WORDS):
                return "intangible_assets", f"a fixed asset named '{account.account_name}'"
            return "ppe", f"account type {kind}" if kind else "under Fixed Assets"
        if kind == "Capital Work in Progress":
            return "cwip", "account type Capital Work in Progress"
        if kind == "Stock" or under("stock assets"):
            return "inventories", "account type Stock" if kind == "Stock" else "under Stock Assets"
        if kind == "Receivable":
            return "trade_receivables", "account type Receivable"
        if kind in ("Cash", "Bank") or under("bank accounts", "cash in hand"):
            return "cash", f"account type {kind}" if kind else "under Bank Accounts or Cash In Hand"
        if under("investments"):
            return None, "an investment: choose current or non-current investments"
        if kind == "Temporary":
            return None, "a temporary opening account, which should be nil: clear it in the books or leave it out"
        if under("loans and advances (assets)"):
            return "short_term_loans_advances", "under Loans and Advances in current assets"
        if under("current assets"):
            return "other_current_assets", "under Current Assets"
        return None, "an asset outside the groups the module knows"
    if account.root_type in ("Liability", "Equity"):
        if "deferred tax" in name:
            return "deferred_tax_liabilities", f"named '{account.account_name}'"
        if account.root_type == "Equity" or under("capital account"):
            if under("reserves and surplus", "revaluation surplus") or any(
                w in name for w in ("reserve", "surplus", "premium", "retained", "profit and loss")
            ):
                return "reserves_surplus", "under Reserves and Surplus" if under("reserves and surplus", "revaluation surplus") else f"named '{account.account_name}'"
            if under("shareholders funds") or "capital" in name or "share" in name:
                return "share_capital", "under Shareholders Funds" if under("shareholders funds") else f"named '{account.account_name}'"
            return None, "a capital account: choose share capital or reserves and surplus"
        if under("loans (liabilities)") or "loan" in name or "borrowing" in name:
            if "overdraft" in name or "cash credit" in name or under("bank overdraft account"):
                return "short_term_borrowings", "an overdraft or cash credit, repayable on demand"
            return None, "a loan: choose long-term or short-term borrowings (and split the part due within twelve months)"
        if kind == "Payable" or under("accounts payable"):
            if any(w in name for w in _EMPLOYEE_WORDS):
                return "other_current_liabilities", f"named '{account.account_name}'"
            return "trade_payables", "account type Payable" if kind == "Payable" else "under Accounts Payable"
        if "provision" in name:
            return "short_term_provisions", f"named '{account.account_name}'; move it if it is long-term"
        if kind == "Tax" or under("duties and taxes", "current liabilities"):
            return "other_current_liabilities", "account type Tax" if kind == "Tax" else "under Current Liabilities"
        return None, "a liability outside the groups the module knows"
    if account.root_type == "Income":
        if under("indirect income"):
            return "other_income", "under Indirect Income"
        return "revenue", "under Direct Income" if under("direct income") else "an income account"
    if account.root_type == "Expense":
        if kind == "Depreciation" or "depreciation" in name or "amortisation" in name or "amortization" in name:
            return "depreciation", "account type Depreciation" if kind == "Depreciation" else f"named '{account.account_name}'"
        if kind in ("Cost of Goods Sold", "Stock Adjustment", "Expenses Included In Valuation") or under("stock expenses"):
            return "materials_and_stock", f"account type {kind}" if kind else "under Stock Expenses"
        if "income tax" in name or "current tax" in name:
            return "current_tax", f"named '{account.account_name}'"
        if "deferred tax" in name:
            return "deferred_tax", f"named '{account.account_name}'"
        if any(w in name for w in _EMPLOYEE_WORDS):
            return "employee_benefits", f"named '{account.account_name}'"
        if "interest" in name:
            return "finance_costs", f"named '{account.account_name}'"
        return "other_expenses", "an expense not placed under another head"
    return None, "an account with no root type"


# --- reading the ledger -------------------------------------------------------------------------


async def _balances(db: AsyncSession, company_id: uuid.UUID, *, start: date | None, end: date, exclude_closing: bool) -> dict[uuid.UUID, Decimal]:
    from app.services.reports.financials import gl_balances

    return await gl_balances(db, company_id, from_date=start, to_date=end, exclude_closing=exclude_closing)


async def _has_books(db: AsyncSession, company_id: uuid.UUID, end: date) -> bool:
    return bool(await db.scalar(
        select(func.count()).select_from(GLEntry).where(GLEntry.company_id == company_id, GLEntry.posting_date <= end)
    ))


async def _ledger_year(db: AsyncSession, company_id: uuid.UUID, start: date, end: date,
                       accounts: dict[uuid.UUID, Account], chosen: dict[str, str]) -> dict[str, Any]:
    """One year's figures from the ledger: {head: amount}, the accounts behind each, and what was not placed."""
    closing = await _balances(db, company_id, start=None, end=end, exclude_closing=False)
    movement = await _balances(db, company_id, start=start, end=end, exclude_closing=True)
    totals: dict[str, Decimal] = {h.code: ZERO for h in HEADS}
    behind: dict[str, list[dict[str, Any]]] = {h.code: [] for h in HEADS}
    unplaced: list[dict[str, Any]] = []
    left_out: list[dict[str, Any]] = []
    carried_profit = ZERO

    def place(a: Account, amount: Decimal) -> None:
        if amount == 0:
            return
        choice = chosen.get(str(a.id))
        if choice == EXCLUDE:
            left_out.append({"account_id": str(a.id), "account": a.account_name, "amount": float(amount)})
            return
        head, how = (choice, "chosen by you") if choice in BY_CODE else auto_head(a, accounts)
        if head is None:
            unplaced.append({"account_id": str(a.id), "account": a.account_name, "root_type": a.root_type,
                             "amount": float(amount), "reason": how})
            return
        totals[head] += amount
        behind[head].append({"account_id": str(a.id), "account": a.account_name, "amount": float(amount), "how": how})

    for account_id, net in closing.items():
        a = accounts.get(account_id)
        if a is None or a.is_group:
            continue
        if a.root_type == "Asset":
            place(a, net)
        elif a.root_type in ("Liability", "Equity"):
            place(a, -net)
        elif a.root_type in ("Income", "Expense"):
            # Not yet closed to equity: the surplus in the statement of profit and loss.
            carried_profit -= net
    if carried_profit:
        totals["reserves_surplus"] += carried_profit
        behind["reserves_surplus"].append({"account_id": None, "account": "Surplus: profit and loss not yet closed to reserves",
                                           "amount": float(carried_profit), "how": "the income and expense accounts' balance"})
    for account_id, net in movement.items():
        a = accounts.get(account_id)
        if a is None or a.is_group or a.root_type not in ("Income", "Expense"):
            continue
        place(a, -net if a.root_type == "Income" else net)
    return {"totals": totals, "behind": behind, "unplaced": unplaced, "left_out": left_out}


async def _chosen_heads(db: AsyncSession, entity_id: uuid.UUID, fy: str) -> tuple[SecretarialAoc4Statement | None, dict[str, str]]:
    """This year's row, and the account heads in force: this year's, or carried from the latest earlier year."""
    row = await db.scalar(select(SecretarialAoc4Statement).where(
        SecretarialAoc4Statement.entity_id == entity_id, SecretarialAoc4Statement.fy == fy))
    if row is not None and row.account_heads:
        return row, dict(row.account_heads)
    earlier = await db.scalar(
        select(SecretarialAoc4Statement)
        .where(SecretarialAoc4Statement.entity_id == entity_id, SecretarialAoc4Statement.fy < fy,
               SecretarialAoc4Statement.account_heads != {})
        .order_by(SecretarialAoc4Statement.fy.desc())
        .limit(1)
    )
    return row, dict(earlier.account_heads) if earlier is not None else {}


def _previous_fy(fy: str) -> str:
    start = int(fy[:4]) - 1
    return f"{start}-{str(start + 1)[-2:]}"


# --- the statement --------------------------------------------------------------------------------


def _lines(current: dict[str, Decimal] | None, previous: dict[str, Decimal] | None,
           behind: dict[str, list[dict[str, Any]]] | None, parts: tuple[str, ...]) -> list[dict[str, Any]]:
    out = []
    for h in HEADS:
        if h.part not in parts:
            continue
        cur = current.get(h.code) if current is not None else None
        prev = previous.get(h.code) if previous is not None else None
        out.append({
            "code": h.code, "label": h.label, "group": h.group, "part": h.part,
            "current": None if cur is None else float(cur),
            "previous": None if prev is None else float(prev),
            "accounts": (behind or {}).get(h.code, []),
        })
    return out


def _sum(values: dict[str, Decimal] | None, part: str) -> Decimal | None:
    if values is None:
        return None
    return sum((Decimal(str(values.get(h.code) or 0)) for h in HEADS if h.part == part), ZERO)


def _totals(values: dict[str, Decimal] | None) -> dict[str, float | None]:
    if values is None:
        return {k: None for k in ("equity_and_liabilities", "assets", "difference", "total_income", "total_expenses",
                                   "profit_before_tax", "tax", "profit_for_the_year")}
    el, assets = _sum(values, "equity_liabilities"), _sum(values, "assets")
    income, expenses, tax = _sum(values, "income"), _sum(values, "expenses"), _sum(values, "tax")
    pbt = income - expenses
    return {"equity_and_liabilities": float(el), "assets": float(assets), "difference": float(el - assets),
            "total_income": float(income), "total_expenses": float(expenses), "profit_before_tax": float(pbt),
            "tax": float(tax), "profit_for_the_year": float(pbt - tax)}


async def _mse_payables(db: AsyncSession, company_id: uuid.UUID, end: date) -> Decimal:
    from app.services.secretarial.form_data import msme_dues_at

    rows = await msme_dues_at(db, company_id, end, older_than_days=0)
    return sum((r["outstanding_at_half_end"] for r in rows), ZERO)


async def build(db: AsyncSession, entity: SecretarialEntity, fy: str) -> dict[str, Any]:
    """The Schedule III figures for ``fy`` and the preceding year, with where each came from."""
    start, end = fy_period(fy, entity.fy_end_mmdd)
    prev_fy = _previous_fy(fy)
    p_start, p_end = fy_period(prev_fy, entity.fy_end_mmdd)
    row, chosen = await _chosen_heads(db, entity.id, fy)
    base = {
        "entity_id": str(entity.id), "fy": fy, "previous_fy": prev_fy,
        "period_end": end, "previous_period_end": p_end,
        "layout": "Schedule III, Division I (companies not following Ind AS)",
        "heads": [{"code": h.code, "label": h.label, "group": h.group, "part": h.part} for h in HEADS],
        "notes": [
            "A company that follows Ind AS reports under Division II, and an NBFC under Division III: this layout is not theirs.",
            "Cost of materials consumed, purchases of stock-in-trade and changes in inventories are one figure here; "
            "AOC-4 asks for each.",
        ],
    }
    if entity.linked_company_id is not None:
        company_id = entity.linked_company_id
        from app.services.reports.financials import account_map

        accounts = await account_map(db, company_id)
        cur = await _ledger_year(db, company_id, start, end, accounts, chosen)
        prev = await _ledger_year(db, company_id, p_start, p_end, accounts, chosen) if await _has_books(db, company_id, p_end) else None
        mse = await _mse_payables(db, company_id, end)
        payables = cur["totals"]["trade_payables"]
        return {
            **base, "source": "ledger",
            "balance_sheet": _lines(cur["totals"], prev["totals"] if prev else None, cur["behind"], BALANCE_SHEET_PARTS),
            "profit_and_loss": _lines(cur["totals"], prev["totals"] if prev else None, cur["behind"], ("income", "expenses", "tax")),
            "totals": _totals(cur["totals"]), "previous_totals": _totals(prev["totals"] if prev else None),
            "unplaced": cur["unplaced"], "left_out": cur["left_out"],
            "previous_unplaced": prev["unplaced"] if prev else [],
            "trade_payables_split": {
                "micro_and_small": float(mse), "others": float(payables - mse),
                "note": ("Micro and small enterprises: bills of suppliers marked Micro or Small, outstanding at the year "
                         "end. Suppliers with no MSME category are counted with the others."),
            },
            "previous_note": None if prev else f"The books hold nothing up to {p_end:%d %b %Y}: the preceding year's figures are not known.",
            "file_name": None, "uploaded_at": None,
        }
    if row is None or row.figures is None:
        return {
            **base, "source": "none", "balance_sheet": _lines(None, None, None, BALANCE_SHEET_PARTS),
            "profit_and_loss": _lines(None, None, None, ("income", "expenses", "tax")),
            "totals": _totals(None), "previous_totals": _totals(None), "unplaced": [], "left_out": [],
            "previous_unplaced": [], "trade_payables_split": None,
            "previous_note": "This company's books are not kept here. Upload the figures from its audited accounts.",
            "file_name": None, "uploaded_at": None,
        }
    # A head left blank in the upload is nil: the template lists every head, and most companies have none
    # of several (share warrants, intangibles under development).
    cur_v = {h.code: Decimal(str(row.figures.get(h.code, 0))) for h in HEADS}
    prev_v = {h.code: Decimal(str(row.figures_previous.get(h.code, 0))) for h in HEADS} if row.figures_previous else None
    return {
        **base, "source": "upload",
        "balance_sheet": _lines(cur_v, prev_v, None, BALANCE_SHEET_PARTS),
        "profit_and_loss": _lines(cur_v, prev_v, None, ("income", "expenses", "tax")),
        "totals": _totals(cur_v), "previous_totals": _totals(prev_v), "unplaced": [], "left_out": [],
        "previous_unplaced": [], "trade_payables_split": None,
        "previous_note": None if prev_v else "The upload had no preceding-year column.",
        "upload_note": "Heads left blank in the upload are read as nil.",
        "file_name": row.file_name, "uploaded_at": row.uploaded_at,
    }


# --- what the CS changes ----------------------------------------------------------------------------


async def _row(db: AsyncSession, entity: SecretarialEntity, fy: str, user: CurrentUser) -> SecretarialAoc4Statement:
    row = await db.scalar(select(SecretarialAoc4Statement).where(
        SecretarialAoc4Statement.entity_id == entity.id, SecretarialAoc4Statement.fy == fy))
    if row is None:
        row = SecretarialAoc4Statement(company_id=entity.company_id, entity_id=entity.id, fy=fy, account_heads={},
                                       owner=user.id, modified_by=user.id)
        db.add(row)
    return row


async def set_heads(db: AsyncSession, user: CurrentUser, entity: SecretarialEntity, fy: str, heads: dict[str, str | None]) -> None:
    """Place accounts under heads (or leave them out). ``None`` hands an account back to the module's own placing."""
    if entity.linked_company_id is None:
        raise ValidationError("This company's books are not kept here, so there are no accounts to place. Upload its figures.",
                              field="entity_id")
    bad = [h for h in heads.values() if h is not None and h != EXCLUDE and h not in BY_CODE]
    if bad:
        raise ValidationError(f"Not a Schedule III head: {', '.join(sorted(set(map(str, bad))))}", field="account_heads")
    ids = []
    for key in heads:
        try:
            ids.append(uuid.UUID(key))
        except ValueError as exc:
            raise ValidationError(f"Not an account id: {key}", field="account_heads") from exc
    known = set((await db.execute(select(Account.id).where(
        Account.company_id == entity.linked_company_id, Account.id.in_(ids), Account.is_group.is_(False)))).scalars().all())
    unknown = [str(i) for i in ids if i not in known]
    if unknown:
        raise ValidationError("These are not ledger accounts of this company: " + ", ".join(unknown), field="account_heads")
    row = await _row(db, entity, fy, user)
    _, current = await _chosen_heads(db, entity.id, fy)
    merged = dict(row.account_heads or current)
    for key, head in heads.items():
        if head is None:
            merged.pop(key, None)
        else:
            merged[key] = head
    row.account_heads = merged
    row.modified_by = user.id
    await db.flush()
    await log_audit(db, doctype="Secretarial Financial Facts", document_id=row.id, action="UPDATE",
                    user_id=user.id, company_id=entity.company_id, data_after={"fy": fy, "account_heads": heads})


TEMPLATE_COLUMNS = ("code", "head", "current_year", "previous_year")


def template_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(TEMPLATE_COLUMNS)
    for h in HEADS:
        w.writerow([h.code, h.label, "", ""])
    return buf.getvalue()


def _amount(value: Any, where: str) -> Decimal | None:
    if value is None or str(value).strip() in ("", "-"):
        return None
    text = str(value).strip().replace(",", "")
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()")
    try:
        amount = Decimal(text)
    except InvalidOperation as exc:
        raise ValidationError(f"{where}: '{value}' is not an amount", field="content_base64") from exc
    return -amount if negative else amount


def _check_csv_columns(raw: bytes) -> None:
    """An amount like 1,00,000 written without quotes splits into three cells, and the reader would take
    the pieces as the year's and the preceding year's figures. A row longer than its header is refused."""
    text = raw.decode("utf-8-sig", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    width = None
    for n, row in enumerate(rows, start=1):
        cells = [c for c in row]
        if width is None:
            if any(c.strip() for c in cells):
                width = len(cells)
            continue
        if len(cells) > width and any(c.strip() for c in cells[width:]):
            raise ValidationError(
                f"Row {n} has more cells than the header. An amount with commas (1,00,000) must be in quotes, "
                "or written without the commas.",
                field="content_base64",
            )


def parse_upload(raw: bytes, file_name: str | None) -> tuple[dict[str, str], dict[str, str] | None]:
    """{head: amount} for the year and the preceding year, from the module's template or a sheet like it."""
    from app.services.migration.sources import workbook as wb

    if not wb.looks_like_xlsx(raw):
        _check_csv_columns(raw)
    book = wb.read(raw, file_name=file_name)
    by_label = {wb.normalise_header(h.label): h.code for h in HEADS}
    current: dict[str, str] = {}
    previous: dict[str, str] = {}
    unknown: list[str] = []
    has_previous = False
    for sheet in book.sheets:
        if not (sheet.has("current year") and (sheet.has("code") or sheet.has("head"))):
            continue
        has_previous = has_previous or sheet.has("previous year")
        for n, r in enumerate(sheet.rows, start=sheet.header_row + 1):
            code = str(r.get("code") or "").strip()
            if code not in BY_CODE:
                code = by_label.get(wb.normalise_header(r.get("head") or ""), "")
            cur = _amount(r.get("current year"), f"Row {n}")
            prev = _amount(r.get("previous year"), f"Row {n}") if has_previous else None
            if not code:
                if cur is not None or prev is not None:
                    unknown.append(str(r.get("code") or r.get("head") or f"row {n}"))
                continue
            if cur is not None:
                current[code] = str(cur)
            if prev is not None:
                previous[code] = str(prev)
    if unknown:
        raise ValidationError("Not Schedule III heads of the template: " + ", ".join(unknown[:10]), field="content_base64")
    if not current:
        raise ValidationError("No figures found. Use the template: columns code, head, current year, previous year.",
                              field="content_base64")
    return current, previous if has_previous and previous else None


async def upload(db: AsyncSession, user: CurrentUser, entity: SecretarialEntity, fy: str, raw: bytes,
                 file_name: str | None) -> None:
    if entity.linked_company_id is not None:
        raise ValidationError("This company's books are kept here, so its figures come from the ledger. "
                              "Place any account the module could not, instead of uploading.", field="entity_id")
    current, previous = parse_upload(raw, file_name)
    row = await _row(db, entity, fy, user)
    row.figures, row.figures_previous = current, previous
    row.file_name = (file_name or "upload")[:255]
    row.uploaded_at = datetime.now(UTC)
    row.modified_by = user.id
    await db.flush()
    await log_audit(db, doctype="Secretarial Financial Facts", document_id=row.id, action="UPDATE",
                    user_id=user.id, company_id=entity.company_id,
                    data_after={"fy": fy, "file_name": row.file_name, "heads": len(current)})


# --- for the AOC-4 data sheet ---------------------------------------------------------------------


def sheet_sections(statement: dict[str, Any]) -> list[dict[str, Any]]:
    """The AOC-4 data sheet's balance sheet and profit and loss sections, from ``build``."""
    from app.services.secretarial.form_data import _field, _section

    src = {"ledger": "Books: ledger", "upload": f"Uploaded figures ({statement.get('file_name') or 'file'})"}.get(
        statement["source"], "Not entered")

    def rows(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            _field(line["label"], line["current"], src,
                   note=(f"Preceding year: {line['previous']:,.2f}" if line["previous"] is not None else None))
            for line in lines
        ]

    if statement["source"] == "none":
        return [_section("Balance sheet and statement of profit and loss (Schedule III, Division I)", [
            _field("Figures for each head, this year and the preceding year", None, "AOC-4 figures: not uploaded",
                   note="This company's books are not kept here. Upload its figures on the AOC-4 figures screen "
                        "(a template lists every head)."),
        ])]
    t = statement["totals"]
    bs = rows(statement["balance_sheet"])
    if t["difference"] is not None:
        bs.append(_field("Balances (equity and liabilities less assets)", t["difference"], src, required=False,
                         note=None if abs(t["difference"]) < 0.01 else "Does not balance: look at the accounts not placed."))
    if statement["unplaced"]:
        bs.append(_field("Accounts not placed under a head",
                         [f"{u['account']}: {u['amount']:,.2f} ({u['reason']})" for u in statement["unplaced"]],
                         "Books: ledger", note="Place them on the AOC-4 figures screen."))
        bs[-1]["missing"] = True
    pl = rows(statement["profit_and_loss"])
    if t["profit_for_the_year"] is not None:
        pl.append(_field("Profit (loss) for the year", t["profit_for_the_year"], src, required=False))
    return [_section("Balance sheet (Schedule III, Division I)", bs), _section("Statement of profit and loss", pl)]
