"""Excel and PDF files built from a report result, so a download shows exactly what the screen shows.

Both formats carry the title, company, period, headline figures, the table, the formula notes and a guide that
explains every column (the same text as the info icons).
"""

import io
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.core.pdf import html_to_pdf, render_print_format
from app.schemas.report_envelope import Column, ReportResult

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_TYPE = "application/pdf"
FORMATS = {"xlsx": XLSX_TYPE, "pdf": PDF_TYPE}

_NUMERIC = {"money", "percent", "qty", "int"}
_XLSX_FORMATS = {
    "money": "#,##0.00",
    "percent": '0.00"%"',
    "qty": "#,##0.##",
    "int": "0",
    "date": "DD-MM-YYYY",
}


# --- values and formats ----------------------------------------------------------------------


def indian_grouping(value: Decimal, places: int = 2) -> str:
    """1234567.5 -> '12,34,567.50' (lakhs and crores), the way the screen shows rupees."""
    sign = "-" if value < 0 else ""
    whole, _, frac = f"{abs(value):.{places}f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    return f"{sign}{whole}" + (f".{frac}" if places else "")


def _decimal(value) -> Decimal | None:
    try:
        return Decimal(str(value))
    except Exception:  # noqa: BLE001 — anything that is not a number is shown as text
        return None


def column_type(column: Column, row: dict) -> str:
    own = row.get(column.type_key) if column.type_key else None
    return own if isinstance(own, str) else column.type


def display(kind: str, value) -> str:
    """The cell as text, formatted as the screen formats it. Empty values show as an em dash."""
    if value is None or value == "":
        return "—"
    if kind == "date":
        return value.strftime("%d-%m-%Y") if isinstance(value, date) else str(value)
    number = _decimal(value)
    if kind in _NUMERIC and number is not None:
        if kind == "money":
            return f"₹{indian_grouping(number)}"
        if kind == "percent":
            return f"{indian_grouping(number)}%"
        if kind == "qty":
            return str(int(number)) if number == number.to_integral_value() else f"{number:.2f}"
        return str(int(number))
    return str(value)


def _cell_value(kind: str, value):
    """The value written into a spreadsheet cell: a real number or date where there is one."""
    if value is None or value == "":
        return None
    if kind == "date":
        if isinstance(value, date):
            return value
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return str(value)
    if kind in _NUMERIC:
        number = _decimal(value)
        if number is not None:
            return int(number) if kind == "int" else float(number)
    return value if isinstance(value, (int, float, Decimal)) else str(value)


@dataclass(frozen=True)
class Figure:
    label: str
    kind: str
    value: object


def figures(result: ReportResult) -> list[Figure]:
    """The headline totals with the label and format the screen gives them."""
    by_key = {c.key: c.type for c in result.columns}
    out = []
    for key, value in result.totals.items():
        kind = result.total_types.get(key) or by_key.get(key) or ("int" if isinstance(value, int) else "money")
        out.append(Figure(key.replace("_", " ").capitalize(), kind, value))
    return out


def period_text(result: ReportResult) -> str | None:
    if result.from_date and result.to_date:
        return f"{result.from_date:%d-%m-%Y} to {result.to_date:%d-%m-%Y}"
    if result.as_of:
        return f"as on {result.as_of:%d-%m-%Y}"
    return None


def file_name(result: ReportResult, extension: str) -> str:
    stamp = result.as_of or result.to_date
    base = f"{result.id}-{stamp:%Y-%m-%d}" if stamp else result.id
    return re.sub(r"[^A-Za-z0-9._-]", "_", base) + f".{extension}"


def _guide(result: ReportResult) -> list[tuple[str, str]]:
    return [(c.label, c.help) for c in result.columns if c.help]


# --- Excel -----------------------------------------------------------------------------------


def to_xlsx(result: ReportResult, company_name: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"
    bold = Font(bold=True)

    def put(row: int, col: int, value, *, font=None, fmt=None, wrap=False, align=None):
        cell = ws.cell(row=row, column=col)
        cell.value = value
        if isinstance(value, str):
            cell.data_type = "s"  # text that starts with "=" must stay text, not become a formula
        if font:
            cell.font = font
        if fmt:
            cell.number_format = fmt
        if wrap or align:
            cell.alignment = Alignment(wrap_text=wrap, horizontal=align, vertical="top")
        return cell

    r = 1
    put(r, 1, result.title, font=Font(bold=True, size=14))
    r += 1
    put(r, 1, company_name)
    period = period_text(result)
    if period:
        r += 1
        put(r, 1, f"Showing: {period}")
    r += 2

    header_row = r
    fill = PatternFill("solid", fgColor="E5E7EB")
    for i, column in enumerate(result.columns, start=1):
        cell = put(r, i, column.label, font=bold, wrap=True, align="right" if column.type in _NUMERIC else "left")
        cell.fill = fill
    for row in result.rows:
        r += 1
        for i, column in enumerate(result.columns, start=1):
            kind = column_type(column, row)
            put(r, i, _cell_value(kind, row.get(column.key)), fmt=_XLSX_FORMATS.get(kind),
                align="right" if kind in _NUMERIC else None)
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)

    totals = figures(result)
    if totals:
        r += 2
        put(r, 1, "Totals", font=bold)
        for f in totals:
            r += 1
            put(r, 1, f.label)
            put(r, 2, _cell_value(f.kind, f.value), fmt=_XLSX_FORMATS.get(f.kind), align="right")
    if result.notes:
        r += 2
        put(r, 1, "Notes", font=bold)
        for note in result.notes:
            r += 1
            put(r, 1, note)

    for i, column in enumerate(result.columns, start=1):
        longest = max(
            [len(column.label)] + [len(display(column_type(column, row), row.get(column.key))) for row in result.rows[:200]]
        )
        ws.column_dimensions[get_column_letter(i)].width = min(max(longest + 2, 12), 42)

    guide = wb.create_sheet("Column guide")
    guide.cell(row=1, column=1, value="Column").font = bold
    guide.cell(row=1, column=2, value="What it means").font = bold
    for i, (label, text) in enumerate(_guide(result), start=2):
        a, b = guide.cell(row=i, column=1, value=label), guide.cell(row=i, column=2, value=text)
        a.data_type = b.data_type = "s"
        b.alignment = Alignment(wrap_text=True, vertical="top")
    guide.column_dimensions["A"].width = 28
    guide.column_dimensions["B"].width = 100

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


# --- PDF -------------------------------------------------------------------------------------


def to_html(result: ReportResult, company_name: str) -> str:
    table_rows = [
        [
            {"text": display(column_type(c, row), row.get(c.key)), "num": column_type(c, row) in _NUMERIC}
            for c in result.columns
        ]
        for row in result.rows
    ]
    return render_print_format(
        "analytics_report.html",
        {
            "company_name": company_name,
            "title": result.title,
            "period": period_text(result),
            "columns": [{"label": c.label, "num": c.type in _NUMERIC} for c in result.columns],
            "rows": table_rows,
            "figures": [{"label": f.label, "text": display(f.kind, f.value)} for f in figures(result)],
            "notes": result.notes,
            "guide": [{"label": label, "text": text} for label, text in _guide(result)],
        },
    )


def to_pdf(result: ReportResult, company_name: str) -> bytes:
    return html_to_pdf(to_html(result, company_name))
