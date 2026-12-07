"""Read a bank statement file into lines (docs/PAYMENTS_AND_BANK_RECONCILIATION_COMPLETION_PLAN.md §3.1).

Pure functions, no database: bytes in, :class:`ParsedStatement` out.

* **CSV** (comma, semicolon, tab or pipe; UTF-8 or Windows-1252) and **Excel** ``.xlsx``.
  Bank exports open with a preamble (account holder, period, branch), so the header row is
  looked for in the first 40 rows: the row that names a date column and an amount column.
  Columns are mapped by name: separate withdrawal/deposit (or debit/credit) columns, or one
  amount with a Dr/Cr column, or one signed amount. Rows without a date (the preamble, page
  footers, "Opening Balance" lines, totals) are skipped.
* **MT940** (SWIFT): ``:60F:`` opening, ``:61:`` lines with ``:86:`` narration, ``:62F:``
  closing.

Dates are read day first, as Indian banks print them. When the statement has a running
balance, the opening and closing balance come from it, and every line is checked against
the previous balance: a break means lines are missing in between.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

ZERO = Decimal("0")
CENT = Decimal("0.01")

# field -> header names that mean it (lower case, punctuation folded to spaces)
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "date": (
        "date", "txn date", "transaction date", "tran date", "trans date", "posting date",
        "value date", "value dt", "book date", "entry date",
    ),
    "description": (
        "narration", "description", "particulars", "transaction remarks", "remarks", "details",
        "transaction details", "transaction description", "transaction particulars",
    ),
    "reference_number": (
        "chq ref no", "chq no", "cheque no", "cheque number", "ref no", "reference", "reference no",
        "reference number", "utr", "utr no", "chq ref number", "ref no cheque no", "cheque ref no",
        "instrument no", "chqno", "chq no ref no", "cheque reference no", "ref cheque no",
        "transaction id", "chq ref", "cheque ref",
    ),
    "withdrawal": (
        "withdrawal", "withdrawals", "withdrawal amt", "withdrawal amount", "withdrawal amount inr",
        "debit", "debits", "debit amount", "debit amt", "dr", "dr amount", "debit inr", "paid out",
        "money out",
    ),
    "deposit": (
        "deposit", "deposits", "deposit amt", "deposit amount", "deposit amount inr", "credit",
        "credits", "credit amount", "credit amt", "cr", "cr amount", "credit inr", "paid in",
        "money in",
    ),
    "amount": ("amount", "transaction amount", "amount inr", "txn amount"),
    "dr_cr": ("dr cr", "cr dr", "type", "debit credit", "dr cr indicator", "transaction type", "d c"),
    "balance": (
        "balance", "closing balance", "running balance", "balance inr", "available balance", "bal",
        "balance amt", "balance amount",
    ),
}
# Value dates are a second date column; the transaction date wins when both exist.
_DATE_PRIORITY = ("txn date", "transaction date", "tran date", "trans date", "date", "posting date",
                  "book date", "entry date", "value date", "value dt")
FIELDS = ("date", "description", "reference_number", "withdrawal", "deposit", "amount", "dr_cr", "balance")

# Header signatures of common Indian bank exports (just to name the layout on screen).
_LAYOUTS: tuple[tuple[str, frozenset[str]], ...] = (
    ("HDFC Bank", frozenset({"narration", "chq ref no", "value dt", "withdrawal amt", "deposit amt"})),
    ("ICICI Bank", frozenset({"transaction remarks", "withdrawal amount inr", "deposit amount inr"})),
    ("State Bank of India", frozenset({"txn date", "value date", "description", "debit", "credit"})),
    ("Axis Bank", frozenset({"tran date", "chqno", "particulars", "dr", "cr"})),
    ("Kotak Mahindra Bank", frozenset({"transaction date", "description", "chq ref no", "dr cr"})),
    ("OptiERP template", frozenset({"date", "description", "reference number", "deposit", "withdrawal"})),
)

_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}


class StatementParseError(ValueError):
    """The file cannot be read as a bank statement; the message says why, for the user."""


@dataclass
class ParsedLine:
    row_no: int  # 1-based row in the file (or line in MT940), for messages
    date: date | None
    description: str | None
    reference_number: str | None
    deposit: Decimal
    withdrawal: Decimal
    balance: Decimal | None = None
    error: str | None = None

    @property
    def signed(self) -> Decimal:
        return self.deposit - self.withdrawal


@dataclass
class BalanceBreak:
    row_no: int
    expected: Decimal  # previous balance + this line
    found: Decimal  # the balance the statement printed


@dataclass
class ParsedStatement:
    source_format: str  # CSV | Excel | MT940
    layout: str | None
    headers: list[str]
    mapping: dict[str, str | None]  # field -> header used
    lines: list[ParsedLine]
    opening_balance: Decimal | None = None
    closing_balance: Decimal | None = None
    balance_breaks: list[BalanceBreak] = field(default_factory=list)
    skipped_rows: int = 0  # rows with no date or no amount (preamble, totals, footers)
    reversed_order: bool = False  # the file listed newest first

    @property
    def period_from(self) -> date | None:
        dates = [ln.date for ln in self.lines if ln.date]
        return min(dates) if dates else None

    @property
    def period_to(self) -> date | None:
        dates = [ln.date for ln in self.lines if ln.date]
        return max(dates) if dates else None


# --- small parsers ------------------------------------------------------------------------


def _norm_header(text: object) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).split())


def parse_amount(value: object) -> Decimal | None:
    """'1,23,456.78', '₹ 500', '(250.00)', '250.00 Dr', '-', '' -> Decimal or None (blank)."""
    if value is None:
        return None
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return Decimal(str(value))
    text = str(value).strip()
    if not text or text in {"-", "--", "—", "nil", "NIL"}:
        return None
    negative = False
    lowered = text.lower()
    if lowered.endswith("dr"):
        negative, text = True, text[:-2]
    elif lowered.endswith("cr"):
        text = text[:-2]
    text = text.strip()
    if text.startswith("(") and text.endswith(")"):
        negative, text = True, text[1:-1]
    text = re.sub(r"(?i)inr|rs\.?|₹|\s|,", "", text)
    if text.startswith("-"):
        negative, text = not negative, text[1:]
    elif text.startswith("+"):
        text = text[1:]
    if not text:
        return None
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    return -amount if negative else amount


def parse_date(value: object) -> date | None:
    """Day-first: 05/11/2026, 05-11-26, 05.11.2026, 05-Nov-2026, 5 Nov 26, 2026-11-05, Excel dates."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 20000 < value < 80000:
        return date(1899, 12, 30) + timedelta(days=int(value))  # Excel serial date
    text = str(value).strip()
    if not text:
        return None
    text = text.split(" ")[0] if re.match(r"^\d{4}-\d{2}-\d{2}[ T]", text) else text
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$", text)
    if m:
        y, mo, d = (int(x) for x in m.groups())
        return _safe_date(y, mo, d)
    m = re.match(r"^(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{2}|\d{4})$", text)
    if m:
        d, mo, y = (int(x) for x in m.groups())
        return _safe_date(_year(y), mo, d)
    m = re.match(r"^(\d{1,2})[-/. ]?([A-Za-z]{3})[A-Za-z]*[-/., ]*(\d{2}|\d{4})$", text)
    if m:
        d, mon, y = m.groups()
        mo = _MONTHS.get(mon.lower())
        return _safe_date(_year(int(y)), mo, int(d)) if mo else None
    return None


def _year(y: int) -> int:
    return 2000 + y if y < 100 else y


def _safe_date(y: int, mo: int, d: int) -> date | None:
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def _clean(value: object) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    if text.endswith(".0") and text[:-2].isdigit():  # Excel turned a cheque number into a float
        text = text[:-2]
    return text or None


# --- tabular files ------------------------------------------------------------------------


def _read_csv(data: bytes) -> list[list[object]]:
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ","
    return [row for row in csv.reader(io.StringIO(text), delimiter=delimiter)]


def _read_xlsx(data: bytes) -> list[list[object]]:
    from openpyxl import load_workbook  # noqa: PLC0415 — only for Excel uploads

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 — openpyxl raises many types for a bad file
        raise StatementParseError("This Excel file could not be opened. Save it as .xlsx or CSV.") from exc
    ws = wb.worksheets[0]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    wb.close()
    return rows


def _match_field(header: str) -> str | None:
    for fld, names in _SYNONYMS.items():
        if header in names:
            return fld
    return None


def detect_mapping(headers: list[str]) -> dict[str, str | None]:
    """Field -> the header that carries it, by name."""
    normalised = [_norm_header(h) for h in headers]
    mapping: dict[str, str | None] = dict.fromkeys(FIELDS)
    dates = [(i, h) for i, h in enumerate(normalised) if _match_field(h) == "date"]
    if dates:
        dates.sort(key=lambda ih: _DATE_PRIORITY.index(ih[1]) if ih[1] in _DATE_PRIORITY else 99)
        mapping["date"] = headers[dates[0][0]]
    for i, h in enumerate(normalised):
        fld = _match_field(h)
        if fld and fld != "date" and mapping[fld] is None:
            mapping[fld] = headers[i]
    if mapping["description"] is None:  # a header like "Narration / Description" still counts
        for i, h in enumerate(normalised):
            if any(word in h.split() for word in ("narration", "description", "particulars", "remarks")):
                mapping["description"] = headers[i]
                break
    return mapping


def _header_score(row: list[object]) -> int:
    fields = {_match_field(_norm_header(c)) for c in row if c not in (None, "")}
    has_amount = bool(fields & {"withdrawal", "deposit", "amount"})
    return (len(fields - {None}) + 2) if ("date" in fields and has_amount) else 0


def _find_header(rows: list[list[object]]) -> int:
    best, best_row = 0, -1
    for i, row in enumerate(rows[:40]):
        score = _header_score(row)
        if score > best:
            best, best_row = score, i
    if best_row < 0:
        raise StatementParseError(
            "No header row found. The file needs a date column and an amount column "
            "(withdrawal/deposit, debit/credit, or amount with Dr/Cr)."
        )
    return best_row


def _layout(headers: list[str]) -> str | None:
    names = {_norm_header(h) for h in headers}
    for label, signature in _LAYOUTS:
        if signature <= names:
            return label
    return None


def parse_tabular(rows: list[list[object]], source_format: str,
                  mapping: dict[str, str | None] | None = None) -> ParsedStatement:
    header_idx = _find_header(rows)
    headers = [str(c).strip() if c is not None else "" for c in rows[header_idx]]
    detected = detect_mapping(headers)
    if mapping:  # the user's choice in the preview wins, field by field
        for fld, header in mapping.items():
            if fld in detected:
                detected[fld] = header or None
    mapping = detected
    if not mapping["date"]:
        raise StatementParseError("Pick the column that holds the date.")
    if not (mapping["withdrawal"] or mapping["deposit"] or mapping["amount"]):
        raise StatementParseError("Pick the columns that hold the amounts.")
    col = {fld: (headers.index(h) if h in headers else None) for fld, h in mapping.items()}

    def cell(row: list[object], fld: str) -> object:
        i = col.get(fld)
        return row[i] if i is not None and i < len(row) else None

    lines: list[ParsedLine] = []
    skipped = 0
    for offset, row in enumerate(rows[header_idx + 1:], start=header_idx + 2):
        if not any(c not in (None, "") for c in row):
            continue
        when = parse_date(cell(row, "date"))
        description = _clean(cell(row, "description"))
        balance = parse_amount(cell(row, "balance"))
        if when is None:
            skipped += 1
            continue
        deposit = withdrawal = ZERO
        error = None
        if mapping["withdrawal"] or mapping["deposit"]:
            wd = parse_amount(cell(row, "withdrawal")) or ZERO
            dp = parse_amount(cell(row, "deposit")) or ZERO
            # a debit column printed with a minus sign is still a withdrawal
            withdrawal, deposit = abs(wd), abs(dp)
        else:
            amount = parse_amount(cell(row, "amount")) or ZERO
            marker = _norm_header(cell(row, "dr_cr"))
            if marker in ("dr", "d", "debit", "withdrawal", "w"):
                withdrawal = abs(amount)
            elif marker in ("cr", "c", "credit", "deposit"):
                deposit = abs(amount)
            elif amount < ZERO:
                withdrawal = -amount
            else:
                deposit = amount
        if deposit and withdrawal:
            error = "Both a deposit and a withdrawal on one line"
        elif not deposit and not withdrawal:
            text = (description or "").lower()
            if "opening" in text or "closing" in text or "balance" in text or "total" in text:
                skipped += 1  # "Opening Balance" / "Closing Balance" / totals rows
                continue
            error = "No amount"
        lines.append(ParsedLine(
            row_no=offset, date=when, description=description,
            reference_number=_clean(cell(row, "reference_number")),
            deposit=deposit, withdrawal=withdrawal, balance=balance, error=error,
        ))
    if not lines:
        raise StatementParseError("No statement lines found under the header row.")
    stmt = ParsedStatement(
        source_format=source_format, layout=_layout(headers), headers=[h for h in headers if h],
        mapping=mapping, lines=lines, skipped_rows=skipped,
    )
    _order_and_balances(stmt)
    return stmt


def _order_and_balances(stmt: ParsedStatement) -> None:
    """Oldest first; opening/closing from the running balance; list the breaks."""
    lines = stmt.lines
    dated = [ln for ln in lines if ln.date]
    if len(dated) >= 2 and dated[0].date > dated[-1].date:
        lines.reverse()
        stmt.reversed_order = True
    with_balance = [ln for ln in lines if ln.balance is not None and not ln.error]
    if not with_balance:
        return
    first, last = with_balance[0], with_balance[-1]
    stmt.opening_balance = first.balance - first.signed
    stmt.closing_balance = last.balance
    previous: Decimal | None = None
    for ln in lines:
        if ln.error or ln.balance is None:
            continue
        if previous is not None:
            expected = previous + ln.signed
            if abs(expected - ln.balance) > CENT:
                stmt.balance_breaks.append(BalanceBreak(ln.row_no, expected, ln.balance))
        previous = ln.balance


# --- MT940 ----------------------------------------------------------------------------------


def _mt940_amount(text: str) -> Decimal:
    return Decimal(text.replace(",", "."))


def parse_mt940(text: str) -> ParsedStatement:
    """SWIFT MT940: :60F:/:60M: opening, :61: lines (+ :86: narration), :62F:/:62M: closing."""
    tags: list[tuple[str, str, int]] = []  # (tag, value, line number)
    for no, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip()
        m = re.match(r"^:(\d{2}[A-Z]?):(.*)$", line)
        if m:
            tags.append((m.group(1), m.group(2), no))
        elif tags and line and not line.startswith("-}") and line not in ("-", "}"):
            tag, value, n = tags[-1]
            tags[-1] = (tag, f"{value}\n{line}", n)
    opening = closing = None
    lines: list[ParsedLine] = []
    for tag, value, no in tags:
        if tag in ("60F", "60M") and opening is None:
            m = re.match(r"^([CD])(\d{6})[A-Z]{3}([\d,]+)", value)
            if m:
                opening = _mt940_amount(m.group(3)) * (-1 if m.group(1) == "D" else 1)
        elif tag in ("62F", "62M"):
            m = re.match(r"^([CD])(\d{6})[A-Z]{3}([\d,]+)", value)
            if m:
                closing = _mt940_amount(m.group(3)) * (-1 if m.group(1) == "D" else 1)
        elif tag == "61":
            first = value.split("\n")[0]
            m = re.match(r"^(\d{6})(\d{4})?(R?[CD])[A-Z]?([\d,]+)([A-Z]\w{3})?([^/]*)(?://(.*))?", first)
            if not m:
                lines.append(ParsedLine(no, None, None, None, ZERO, ZERO, error="Unreadable :61: line"))
                continue
            yymmdd, _, mark, amount_text, _, customer_ref, bank_ref = m.groups()
            amount = _mt940_amount(amount_text)
            when = _safe_date(2000 + int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:6]))
            is_credit = mark in ("C", "RD")  # RD = reversal of a debit, i.e. money in
            ref = (customer_ref or "").strip()
            ref = None if ref in ("", "NONREF") else ref
            lines.append(ParsedLine(
                row_no=no, date=when, description=None,
                reference_number=ref or ((bank_ref or "").strip() or None),
                deposit=amount if is_credit else ZERO, withdrawal=ZERO if is_credit else amount,
            ))
        elif tag == "86" and lines:
            narration = " ".join(value.split())
            narration = re.sub(r"\?\d{2}", " ", narration).strip()  # German-style ?20 subfields
            lines[-1].description = " ".join(narration.split())[:500] or None
    if not lines:
        raise StatementParseError("No :61: statement lines found in this MT940 file.")
    stmt = ParsedStatement(
        source_format="MT940", layout="SWIFT MT940", headers=[], mapping={}, lines=lines,
        opening_balance=opening, closing_balance=closing,
    )
    if opening is not None:  # rebuild the running balance so breaks show the same way
        running = opening
        for ln in lines:
            if not ln.error:
                running += ln.signed
                ln.balance = running
        if closing is not None and abs(running - closing) > CENT:
            last = next((ln for ln in reversed(lines) if not ln.error), lines[-1])
            stmt.balance_breaks.append(BalanceBreak(last.row_no, running, closing))
    return stmt


# --- entry point ----------------------------------------------------------------------------


def parse_statement(data: bytes, filename: str,
                    mapping: dict[str, str | None] | None = None) -> ParsedStatement:
    if not data:
        raise StatementParseError("The file is empty.")
    name = (filename or "").lower()
    if name.endswith(".xls"):
        raise StatementParseError("Old Excel .xls files are not supported: save it as .xlsx or CSV.")
    if name.endswith((".xlsx", ".xlsm")) or data[:4] == b"PK\x03\x04":
        return parse_tabular(_read_xlsx(data), "Excel", mapping)
    head = data[:2048].decode("utf-8", errors="ignore")
    if name.endswith((".sta", ".mt940", ".940")) or re.search(r"^:20:", head, re.M) and ":61:" in data.decode(
        "utf-8", errors="ignore"
    ):
        return parse_mt940(data.decode("utf-8", errors="ignore"))
    return parse_tabular(_read_csv(data), "CSV", mapping)


def file_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _norm_text(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def line_fingerprint(bank_account_id: object, when: date, deposit: Decimal, withdrawal: Decimal,
                     reference: str | None, description: str | None) -> str:
    """The same statement line, exported twice, gives the same fingerprint."""
    key = "|".join((
        str(bank_account_id), when.isoformat(),
        f"{Decimal(deposit).quantize(CENT)}", f"{Decimal(withdrawal).quantize(CENT)}",
        _norm_text(reference), _norm_text(description),
    ))
    return hashlib.sha256(key.encode()).hexdigest()
