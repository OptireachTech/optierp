"""Block tree → Word.

The second renderer over the same tree (plan §2.6), and the reason ``blocks.py``
refused to let content packs be authored as HTML strings in the first place. Nothing
in the seeded packs changed to make this work; if they had been Jinja templates,
this file would have been a rewrite of all twenty-one of them, because HTML→DOCX
conversion produces documents no Company Secretary can edit cleanly.

Why a Company Secretary wants Word at all, given there is a perfectly good PDF: a
notice goes out as a PDF, but minutes get marked up by the chairman, a resolution
gets a clause added in the room, and an explanatory statement gets a sentence
softened by counsel. The output of this module is a *starting point* that survives
editing — styled paragraphs, real tables, a proper header — rather than a picture
of one.

Two properties worth preserving if this is ever touched:

* **Same tree, same order, same numbering.** The notice, the minutes and the
  attendance sheet render from one agenda list (``blocks.agenda_blocks``), which is
  what guarantees item 4 in the notice is item 4 in the minutes. A renderer that
  reordered or re-numbered anything would quietly break that guarantee in one
  format only, which is worse than breaking it in both.
* **No pack-specific branching.** Every ``if`` here is on a block *type*. The moment
  a renderer starts asking which pack it is rendering, packs stop being data.
"""

from __future__ import annotations

import io
from typing import Any

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

# Word's built-in style names. Using the built-ins rather than defining our own
# means the document opens in any copy of Word with its outline, navigation pane
# and table-of-contents machinery already working.
_HEADING = {1: "Heading 1", 2: "Heading 2", 3: "Heading 3", 4: "Heading 4"}

_MUTED = RGBColor(0x6B, 0x72, 0x80)


def _text(value: Any) -> str:
    return str(value if value is not None else "")


def _add_heading(doc: Document, block: dict[str, Any]) -> None:
    level = min(max(int(block.get("level", 2)), 1), 4)
    doc.add_paragraph(_text(block.get("text")), style=_HEADING[level])


def _add_paragraph(doc: Document, block: dict[str, Any]) -> None:
    doc.add_paragraph(_text(block.get("text")))


def _add_quote(doc: Document, block: dict[str, Any]) -> None:
    """A resolution. Indented and italic rather than styled as a block quote,
    because "RESOLVED THAT…" is operative text a reader must not skim past as
    commentary."""
    para = doc.add_paragraph()
    para.paragraph_format.left_indent = Inches(0.4)
    para.paragraph_format.right_indent = Inches(0.4)
    para.paragraph_format.space_before = Pt(6)
    para.paragraph_format.space_after = Pt(6)
    run = para.add_run(_text(block.get("text")))
    run.italic = True


def _add_list(doc: Document, block: dict[str, Any]) -> None:
    style = "List Number" if block.get("ordered") else "List Bullet"
    for item in block.get("items", []):
        doc.add_paragraph(_text(item), style=style)


def _add_table(doc: Document, block: dict[str, Any]) -> None:
    columns = block.get("columns") or []
    rows = block.get("rows") or []
    if not columns:
        return
    table = doc.add_table(rows=1, cols=len(columns))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for cell, label in zip(table.rows[0].cells, columns):
        # add_run straight onto the existing empty paragraph. Assigning `cell.text`
        # first would leave a blank run in front of this one, which is invisible on
        # the page but means the header's formatting lives on runs[1] — the sort of
        # thing that works until somebody styles the cell programmatically.
        run = cell.paragraphs[0].add_run(_text(label))
        run.bold = True
    for row in rows:
        cells = table.add_row().cells
        for i, value in enumerate(row[: len(columns)]):
            cells[i].text = _text(value)


def _add_key_values(doc: Document, block: dict[str, Any]) -> None:
    """Rendered as a borderless two-column table so labels and values line up
    however long the label is — the thing that makes a cover page look typeset
    rather than typed."""
    pairs = [p for p in block.get("pairs", []) if isinstance(p, (list, tuple)) and p]
    if not pairs:
        return
    table = doc.add_table(rows=0, cols=2)
    table.style = "Table Grid" if block.get("bordered") else "Normal Table"
    for pair in pairs:
        cells = table.add_row().cells
        run = cells[0].paragraphs[0].add_run(_text(pair[0]))
        run.bold = True
        cells[1].text = _text(pair[1] if len(pair) > 1 else "")


def _add_signature_grid(doc: Document, block: dict[str, Any]) -> None:
    """Two per row, so a signature line is wide enough to actually sign on — the
    same choice render_html.py makes, for the same reason."""
    signatories = block.get("signatories", []) or []
    if not signatories:
        return
    doc.add_paragraph()
    table = doc.add_table(rows=0, cols=2)
    table.style = "Normal Table"
    for i in range(0, len(signatories), 2):
        cells = table.add_row().cells
        for j, sig in enumerate(signatories[i : i + 2]):
            para = cells[j].paragraphs[0]
            # Blank space above the rule is what someone signs in. Without it the
            # name sits on the line and there is nowhere for a pen to go.
            para.add_run("\n\n")
            para.add_run("_______________________\n")
            name = para.add_run(_text(sig.get("name")))
            name.bold = True
            meta = _text(sig.get("designation") or "")
            if sig.get("din"):
                meta = f"{meta} · DIN {_text(sig['din'])}" if meta else f"DIN {_text(sig['din'])}"
            if meta:
                run = para.add_run(f"\n{meta}")
                run.font.size = Pt(9)
                run.font.color.rgb = _MUTED


def _add_divider(doc: Document, _block: dict[str, Any]) -> None:
    para = doc.add_paragraph("―" * 40)
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER


_RENDERERS = {
    "heading": _add_heading,
    "paragraph": _add_paragraph,
    "quote": _add_quote,
    "list": _add_list,
    "table": _add_table,
    "key_values": _add_key_values,
    "signature_grid": _add_signature_grid,
    "divider": _add_divider,
    "spacer": lambda doc, _b: doc.add_paragraph(),
    "page_break": lambda doc, _b: doc.add_section(WD_SECTION.NEW_PAGE),
}


def render_block(doc: Document, block: dict[str, Any]) -> None:
    """One block onto the document.

    Unknown types render nothing rather than raising, matching ``render_html`` —
    a tree is validated when a pack is loaded, so anything odd arriving here is
    already a bug upstream, and swallowing it beats failing a document somebody is
    waiting for.
    """
    renderer = _RENDERERS.get(block.get("type", ""))
    if renderer is not None:
        renderer(doc, block)


def _letterhead(
    doc: Document, entity: Any, title: str, mode: str = "company", firm_name: str | None = None
) -> None:
    """The entity's name and registered office as a running header, plus the
    document title. A header rather than a first-page block, so it survives the
    page breaks a long set of minutes will have."""
    header = doc.sections[0].header
    para = header.paragraphs[0]
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if mode == "none":
        # Printed on the company's own stationery: leave the header empty, keep the title.
        heading = doc.add_paragraph(title, style="Title")
        heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
        return
    if mode == "firm" and firm_name:
        run = para.add_run(firm_name)
        run.bold = True
        run.font.size = Pt(13)
        sub = header.add_paragraph("Company Secretaries")
        sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for r in sub.runs:
            r.font.size = Pt(8)
            r.font.color.rgb = _MUTED
        heading = doc.add_paragraph(title, style="Title")
        heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
        return
    run = para.add_run(entity.entity_name or "")
    run.bold = True
    run.font.size = Pt(13)

    office = entity.registered_office or {}
    parts = [
        office.get(k)
        for k in ("line1", "line2", "city", "state", "pincode")
        if isinstance(office, dict) and office.get(k)
    ]
    detail = []
    if entity.registration_no:
        detail.append(f"{'CIN' if entity.kind == 'company' else 'LLPIN'}: {entity.registration_no}")
    if parts:
        detail.append(", ".join(str(p) for p in parts))
    if detail:
        sub = header.add_paragraph(" · ".join(detail))
        sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in sub.runs:
            run.font.size = Pt(8)
            run.font.color.rgb = _MUTED

    heading = doc.add_paragraph(title, style="Title")
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER


def render_docx(
    *,
    entity: Any,
    title: str,
    blocks: list[dict[str, Any]],
    version: int | None = None,
    pack_code: str | None = None,
    pack_version: int | None = None,
    watermark: str | None = None,
    letterhead: str = "company",
    firm_name: str | None = None,
) -> bytes:
    """The same page the PDF renderer produces, as an editable .docx.

    Signature matches ``render_html.render_pdf`` exactly so ``documents.render``
    can dispatch on format alone.
    """
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)

    _letterhead(doc, entity, title, letterhead, firm_name)

    if watermark:
        # Word watermarks proper are a VML header drawing — fiddly, easy to get
        # wrong, and invisible in several readers. A loud coloured banner at the top
        # of the text is harder to miss and impossible to lose in conversion, which
        # matters more for "this is a draft" than elegance does.
        para = doc.add_paragraph()
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = para.add_run(watermark.upper())
        run.bold = True
        run.font.size = Pt(12)
        run.font.color.rgb = RGBColor(0xB4, 0x1C, 0x1C)

    for block in blocks:
        render_block(doc, block)

    footer_bits = []
    if pack_code:
        footer_bits.append(f"Template {pack_code} v{pack_version or 1}")
    if version:
        footer_bits.append(f"Document version {version}")
    if footer_bits:
        # The pinned template version is what makes a five-year-old minute book
        # defensible (plan §2.12) — it belongs on the page, not only in the database.
        footer = doc.sections[0].footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = footer.add_run(" · ".join(footer_bits))
        run.font.size = Pt(8)
        run.font.color.rgb = _MUTED

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


__all__ = ["render_block", "render_docx"]
