"""Read the text layer of a bank statement PDF into table rows (no AI, no OCR).

Net-banking PDFs are text, not pictures, so the words and their positions can be read exactly.
The header row ("Date  Narration  Chq/Ref No  Withdrawal  Deposit  Balance") gives the column
positions; each later line is cut along them. A line that starts with a date is a new row, and
a line without one directly under a row is its narration continued. The rows then go through
the same reader as CSV and Excel (:func:`bank_statement_parser.parse_tabular`), so column
mapping, running-balance checks and duplicate detection are shared.

A scanned statement has no text layer and is refused with a pointer to the bank's own download.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

import pdfplumber

from app.core.exceptions import ValidationError
from app.services.bank_statement_parser import (
    StatementParseError,
    _header_score,
    _match_field,
    _norm_header,
    parse_amount,
    parse_date,
)
from app.services.statement_pdf import unlock

MAX_PDF_BYTES = 20 * 1024 * 1024
MAX_PDF_PAGES = 300
LINE_TOLERANCE = 3.0  # points: words this close vertically are one line
CELL_GAP = 5.0  # points: a bigger gap between header words starts a new column
NUMERIC_FIELDS = {"withdrawal", "deposit", "amount", "balance"}
_AMOUNT = re.compile(r"^[₹]?-?\(?[\d,]+\.\d{1,2}\)?(?:\s?(?:Dr|Cr|DR|CR))?$")
_FOOTER = re.compile(
    r"(?i)^(page\s+\d|statement\s+(summary|of\s+account\s+summary)|this\s+is\s+a\s+computer|"
    r"registered\s+office|generated\s+(on|by)|end\s+of\s+statement|\*+\s)"
)


@dataclass
class _Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float

    @property
    def center(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class _Column:
    label: str
    x0: float
    x1: float
    field: str | None

    @property
    def center(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def numeric(self) -> bool:
        return self.field in NUMERIC_FIELDS


@dataclass
class _Table:
    columns: list[_Column]
    bounds: list[float] = field(default_factory=list)  # x between column i and i+1

    def __post_init__(self) -> None:
        # A text column ends where the next one's content starts (its heading's left edge): a
        # narration runs well past its short heading, so the midpoint between headings would cut it.
        self.bounds = [
            (a.x1 + b.x0) / 2 if b.numeric else b.x0 - CELL_GAP / 2
            for a, b in zip(self.columns, self.columns[1:], strict=False)
        ]

    @property
    def first_numeric_bound(self) -> float | None:
        for i, col in enumerate(self.columns):
            if col.numeric:
                return self.bounds[i - 1] if i > 0 else col.x0 - CELL_GAP
        return None


def _lines(words: list[_Word]) -> list[list[_Word]]:
    lines: list[list[_Word]] = []
    for w in sorted(words, key=lambda w: (w.top, w.x0)):
        if lines and abs(lines[-1][0].top - w.top) <= LINE_TOLERANCE:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(line, key=lambda w: w.x0) for line in lines]


def _cells(line: list[_Word]) -> list[_Column]:
    cells: list[list[_Word]] = []
    for w in line:
        if cells and w.x0 - cells[-1][-1].x1 <= CELL_GAP:
            cells[-1].append(w)
        else:
            cells.append([w])
    cols = [_Column(" ".join(w.text for w in c), c[0].x0, c[-1].x1, None) for c in cells]
    # "Withdrawal" + "Amt." printed with a wide gap: join neighbours when that names a column
    merged: list[_Column] = []
    for col in cols:
        if merged and _match_field(_norm_header(col.label)) is None and _match_field(_norm_header(merged[-1].label)) is None:
            joined = f"{merged[-1].label} {col.label}"
            if _match_field(_norm_header(joined)):
                merged[-1] = _Column(joined, merged[-1].x0, col.x1, None)
                continue
        merged.append(col)
    for col in merged:
        col.field = _match_field(_norm_header(col.label))
    return merged


def _header(line: list[_Word]) -> _Table | None:
    cols = _cells(line)
    if _header_score([c.label for c in cols]) == 0:
        return None
    return _Table(cols)


def _assign(table: _Table, w: _Word) -> int:
    """Index of the column a word belongs to."""
    cols = table.columns
    first_num = table.first_numeric_bound
    if _AMOUNT.match(w.text) and first_num is not None and w.center > first_num:
        numeric = [i for i, c in enumerate(cols) if c.numeric]
        # right-, centre- or left-aligned under its header: take the closest of the three
        return min(numeric, key=lambda i: min(abs(w.x1 - cols[i].x1), abs(w.center - cols[i].center),
                                               abs(w.x0 - cols[i].x0)))
    for i, bound in enumerate(table.bounds):
        if w.center < bound:
            return i
    return len(cols) - 1


def _page_words(page) -> list[_Word]:
    return [
        _Word(w["text"], float(w["x0"]), float(w["x1"]), float(w["top"]), float(w["bottom"]))
        for w in page.extract_words(x_tolerance=1.5, y_tolerance=2, keep_blank_chars=False)
    ]


def _clean_cell(value: object) -> str:
    return " ".join(str(value or "").split())


def _ruled_grid(page) -> list[list[str]]:
    """The page's table when it is drawn with ruling lines: one list per row, cells as text.
    Wrapped text and vertically centred cells stay in their own cell, which is what makes
    this more reliable than guessing rows from text positions."""
    try:
        tables = page.find_tables({"vertical_strategy": "lines", "horizontal_strategy": "lines"})
    except Exception:  # noqa: BLE001 — a malformed page just falls back to the text reader
        return []
    best = max(tables, key=lambda t: len(t.rows), default=None)
    if best is None:
        return []
    grid = [[_clean_cell(c) for c in row] for row in best.extract()]
    width = max((len(r) for r in grid), default=0)
    return [r for r in grid if len(r) == width] if width >= 3 and len(grid) >= 2 else []


def read_pdf_rows(data: bytes, password: str | None = None) -> tuple[list[list[object]], int]:
    """(header row + data rows, page count) of a statement PDF. Raises ValidationError for a
    locked or unreadable file and StatementParseError when no transaction table is found."""
    plain = unlock(data, password)
    try:
        pdf = pdfplumber.open(io.BytesIO(plain))
    except Exception as exc:  # noqa: BLE001 — pdfminer raises many types
        raise ValidationError("This PDF could not be read. Download the statement again.",
                              field="file", code="statement_pdf_unreadable") from exc
    with pdf:
        pages = len(pdf.pages)
        if pages > MAX_PDF_PAGES:
            raise ValidationError(f"This PDF has {pages} pages; the limit is {MAX_PDF_PAGES}.",
                                  field="file", code="statement_pdf_too_long")
        canonical: _Table | None = None
        table: _Table | None = None
        ruled_labels: list[str] | None = None
        rows: list[list[str]] = []
        seen_text = False
        for page in pdf.pages:
            words = _page_words(page)
            seen_text = seen_text or bool(words)
            grid = _ruled_grid(page)
            if grid:
                labels = ruled_labels
                body = grid
                if labels is None:  # the heading is in the grid, or printed just above it
                    for i, row in enumerate(grid):
                        if _header_score(row) > 0:
                            labels, body = row, grid[i + 1:]
                            break
                    else:
                        for line in _lines(words):
                            found = _header(line)
                            if found is not None and len(found.columns) == len(grid[0]):
                                labels = [c.label for c in found.columns]
                                break
                if labels is not None and len(grid[0]) == len(labels):
                    ruled_labels = labels
                    # later pages repeat the heading row (or not): drop any heading rows
                    rows.extend(r for r in body if _header_score(r) == 0)
                    continue
            in_table = table is not None
            prev_bottom: float | None = None
            prev_height = 10.0
            for line in _lines(words):
                found = _header(line)
                if found is not None:
                    if canonical is None:
                        canonical = table = found
                    elif len(found.columns) == len(canonical.columns):
                        table = found  # this page's geometry, the first header's columns
                    in_table, prev_bottom = True, None
                    continue
                if not in_table or table is None:
                    continue
                text = " ".join(w.text for w in line)
                if _FOOTER.match(text):  # "Page 2 of 22" can be the top of a page, not only its foot
                    prev_bottom = None
                    continue
                cells = [""] * len(table.columns)
                for w in line:
                    i = _assign(table, w)
                    cells[i] = f"{cells[i]} {w.text}".strip()
                date_idx = next((i for i, c in enumerate(table.columns) if c.field == "date"), None)
                top, bottom = line[0].top, max(w.bottom for w in line)
                starts_row = date_idx is not None and parse_date(cells[date_idx]) is not None
                if starts_row:
                    rows.append(cells)
                elif (rows and prev_bottom is not None and top - prev_bottom < 1.8 * prev_height
                      and not any(parse_amount(c) is not None and _AMOUNT.match(c) for c in cells)):
                    # narration (or reference) wrapped onto the next line
                    for i, c in enumerate(cells):
                        if c and table.columns[i].field in ("description", "reference_number", None):
                            rows[-1][i] = f"{rows[-1][i]} {c}".strip()
                prev_bottom, prev_height = bottom, max(bottom - top, 6.0)
    if not seen_text:
        raise ValidationError(
            "This PDF is a scan (it has no text to read). Download the statement PDF from net "
            "banking instead of scanning a printout, or use the bank's CSV/Excel export.",
            field="file", code="statement_pdf_scanned",
        )
    if ruled_labels is not None and rows:
        return [ruled_labels, *rows], pages
    if canonical is None:
        raise StatementParseError(
            "No transaction table found in this PDF: it needs a heading row with a date column "
            "and amount columns. Try the bank's CSV or Excel export."
        )
    if not rows:
        raise StatementParseError("No statement lines found under the heading row of this PDF.")
    return [[c.label for c in canonical.columns], *rows], pages
