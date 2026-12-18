"""Unlocking a password-protected PDF and cutting it into page chunks (used for Clairic documents)."""

import io
import pytest
from pypdf import PdfReader, PdfWriter

from app.core.exceptions import ValidationError
from app.services.statement_pdf import unlock_and_split


def _pdf(pages: int, password: str | None = None) -> bytes:
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    if password:
        w.encrypt(password)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_splits_into_chunks_of_four():
    chunks = unlock_and_split(_pdf(10), None, pages_per_chunk=4, max_pages=50)
    assert [(c.first_page, c.last_page) for c in chunks] == [(1, 4), (5, 8), (9, 10)]
    assert [len(PdfReader(io.BytesIO(c.data)).pages) for c in chunks] == [4, 4, 2]


def test_password_protected_pdf_is_unlocked_and_chunks_are_plain():
    chunks = unlock_and_split(_pdf(5, "s3cret"), "s3cret", pages_per_chunk=4, max_pages=50)
    assert len(chunks) == 2
    assert not PdfReader(io.BytesIO(chunks[0].data)).is_encrypted


def test_missing_and_wrong_password_have_distinct_codes():
    data = _pdf(2, "s3cret")
    with pytest.raises(ValidationError) as e:
        unlock_and_split(data, None, pages_per_chunk=4, max_pages=50)
    assert e.value.code == "statement_pdf_password_required"
    with pytest.raises(ValidationError) as e:
        unlock_and_split(data, "nope", pages_per_chunk=4, max_pages=50)
    assert e.value.code == "statement_pdf_wrong_password"


def test_too_many_pages_refused():
    with pytest.raises(ValidationError) as e:
        unlock_and_split(_pdf(6), None, pages_per_chunk=4, max_pages=5)
    assert e.value.code == "statement_pdf_too_long"
