"""The Word renderer, checked against the same block tree the PDF renders.

These assert on the *document object model* rather than on bytes, because "a file
was produced" is not the claim worth testing — a .docx that opens empty is still a
valid zip. What matters is that the agenda numbering, the resolution text and the
signature block that go into the tree come out the other side, in order.
"""

import io

import pytest
from docx import Document

from app.services.secretarial import blocks, render_docx


class _Entity:
    """The handful of attributes the renderer reads. A stub rather than an ORM row
    so this stays a unit test with no database in it, matching the rest of
    tests/unit/test_secretarial.py."""

    entity_name = "Mango Appliances Private Limited"
    kind = "company"
    registration_no = "U29308MH2019PTC123456"
    registered_office = {"line1": "14 Turner Road", "city": "Mumbai", "state": "Maharashtra", "pincode": "400050"}
    email = "board@mango.example"
    phone = None


def _render(tree: list[dict], **kwargs) -> Document:
    data = render_docx.render_docx(entity=_Entity(), title="Notice of Board Meeting", blocks=tree, **kwargs)
    assert data[:2] == b"PK", "a .docx is a zip; anything else is not one"
    return Document(io.BytesIO(data))


def _all_text(doc: Document) -> str:
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    return "\n".join(parts)


def test_headings_paragraphs_and_resolutions_survive_the_round_trip():
    doc = _render(
        [
            {"type": "heading", "level": 2, "text": "NOTICE OF BOARD MEETING"},
            {"type": "paragraph", "text": "Notice is hereby given that a meeting will be held."},
            {"type": "quote", "text": "RESOLVED THAT Ms Priya Sharma be appointed."},
        ]
    )
    text = _all_text(doc)
    assert "NOTICE OF BOARD MEETING" in text
    assert "Notice is hereby given" in text
    assert "RESOLVED THAT Ms Priya Sharma be appointed." in text

    # The resolution is operative text, not commentary, so it is set apart — indented
    # and italic — rather than left to read as another paragraph.
    resolution = next(p for p in doc.paragraphs if p.text.startswith("RESOLVED THAT"))
    assert resolution.runs[0].italic is True
    assert resolution.paragraph_format.left_indent is not None


def test_the_letterhead_carries_the_entity_and_its_registration_number():
    doc = _render([{"type": "paragraph", "text": "Body."}])
    header = "\n".join(p.text for p in doc.sections[0].header.paragraphs)
    assert "Mango Appliances Private Limited" in header
    # A CIN on a statutory notice is not decoration; s.12(3)(c) requires it.
    assert "U29308MH2019PTC123456" in header
    assert "CIN" in header
    assert "Turner Road" in header


def test_an_llp_letterhead_says_llpin_not_cin():
    entity = _Entity()
    entity.kind = "llp"
    entity.registration_no = "AAB-1234"
    data = render_docx.render_docx(entity=entity, title="Partners' Resolution", blocks=[])
    doc = Document(io.BytesIO(data))
    header = "\n".join(p.text for p in doc.sections[0].header.paragraphs)
    assert "LLPIN" in header
    assert "CIN" not in header


def test_an_ordered_list_becomes_real_word_numbering():
    """Not a paragraph beginning "1." — a real List Number style, so a clause
    inserted in the room renumbers the rest instead of leaving 1, 2, 2, 3."""
    doc = _render(
        [{"type": "list", "ordered": True, "items": ["Leave of absence", "Minutes of the last meeting"]}]
    )
    numbered = [p for p in doc.paragraphs if p.style.name == "List Number"]
    assert [p.text for p in numbered] == ["Leave of absence", "Minutes of the last meeting"]


def test_a_table_keeps_its_header_row_and_every_cell():
    doc = _render(
        [
            {
                "type": "table",
                "columns": ["Sr.", "Name", "DIN"],
                "rows": [["1", "Priya Sharma", "01234567"], ["2", "Rahul Mehta", "07654321"]],
            }
        ]
    )
    assert len(doc.tables) == 1
    table = doc.tables[0]
    assert len(table.rows) == 3  # header + two
    assert [c.text for c in table.rows[0].cells] == ["Sr.", "Name", "DIN"]
    assert table.rows[0].cells[0].paragraphs[0].runs[0].bold is True
    assert "07654321" in _all_text(doc)


def test_a_signature_grid_gives_every_signatory_a_line_to_sign_on():
    doc = _render(
        [
            {
                "type": "signature_grid",
                "signatories": [
                    {"name": "Priya Sharma", "designation": "Director", "din": "01234567"},
                    {"name": "Rahul Mehta", "designation": "Director", "din": "07654321"},
                    {"name": "S. Iyer", "designation": "Company Secretary"},
                ],
            }
        ]
    )
    text = _all_text(doc)
    for name in ("Priya Sharma", "Rahul Mehta", "S. Iyer"):
        assert name in text
    assert "DIN 01234567" in text
    # Two per row, so three signatories need two rows and a signature line is wide
    # enough that somebody can actually sign on it.
    assert len(doc.tables[-1].rows) == 2
    assert text.count("_______________________") == 3


def test_a_draft_is_marked_as_one_where_nobody_can_miss_it():
    doc = _render([{"type": "paragraph", "text": "Body."}], watermark="draft")
    assert "DRAFT" in _all_text(doc)


def test_the_pinned_template_version_is_printed_on_the_page():
    """Plan §2.12: pinning the pack version is what makes a five-year-old minute
    book defensible, and it belongs on the paper rather than only in the database."""
    doc = _render(
        [{"type": "paragraph", "text": "Body."}], pack_code="board-meeting", pack_version=3, version=2
    )
    footer = "\n".join(p.text for p in doc.sections[0].footer.paragraphs)
    assert "board-meeting" in footer
    assert "v3" in footer
    assert "version 2" in footer


def test_an_unknown_block_type_is_skipped_rather_than_failing_the_document():
    """A tree is validated when a pack is loaded, so anything odd arriving here is
    already a bug upstream — and swallowing it beats failing a document somebody is
    waiting for. Same choice render_html makes."""
    doc = _render(
        [
            {"type": "paragraph", "text": "Before."},
            {"type": "hologram", "text": "???"},
            {"type": "paragraph", "text": "After."},
        ]
    )
    text = _all_text(doc)
    assert "Before." in text and "After." in text
    assert "???" not in text


@pytest.mark.parametrize("kind", sorted(blocks.BLOCK_TYPES))
def test_every_declared_block_type_has_a_renderer(kind):
    """The interface blocks.py declares is the contract both renderers sign. A type
    added there without a renderer here would silently vanish from Word output only,
    which is exactly the kind of divergence a second format invites."""
    assert kind in render_docx._RENDERERS, f"render_docx has no renderer for {kind!r}"


def test_the_agenda_renders_in_one_order_for_notice_and_minutes():
    """The guarantee the whole block-tree design exists to protect: item 4 in the
    notice is item 4 in the minutes, because both walk the same list."""
    agenda = [
        {"title": "Leave of absence", "body": "", "resolution_text": ""},
        {"title": "Appointment of Ms Sharma", "body": "She consents.", "resolution_text": "RESOLVED THAT…"},
        {"title": "Any other business", "body": "", "resolution_text": ""},
    ]
    notice = _all_text(_render(blocks.agenda_blocks(agenda, style="notice")))
    minutes = _all_text(_render(blocks.agenda_blocks(agenda, style="minutes")))

    for text in (notice, minutes):
        assert text.index("Leave of absence") < text.index("Appointment of Ms Sharma")
        assert text.index("Appointment of Ms Sharma") < text.index("Any other business")
    # The minutes carry the resolution; the notice only announces the business.
    assert "RESOLVED THAT" in minutes
    assert "RESOLVED THAT" not in notice
