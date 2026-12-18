"""Bank statement PDFs: unlock a password-protected file and cut it into page chunks.

Banks e-mail statements encrypted with a password (often the customer id or date of birth).
Clairic rejects encrypted PDFs, so the file is unlocked here with the password the user typed
and written back out as plain PDFs of at most ``pages_per_chunk`` pages. The password is used
in memory only: it is not logged, stored or sent anywhere.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError

from app.core.exceptions import ValidationError

PASSWORD_REQUIRED = "statement_pdf_password_required"
WRONG_PASSWORD = "statement_pdf_wrong_password"


@dataclass(frozen=True)
class PdfChunk:
    first_page: int  # 1-based, in the original file
    last_page: int
    data: bytes


def _open(data: bytes, password: str | None) -> PdfReader:
    try:
        reader = PdfReader(io.BytesIO(data))
    except (PdfReadError, ValueError, OSError) as exc:
        raise ValidationError("This PDF could not be read. Download the statement again.",
                              field="file", code="statement_pdf_unreadable") from exc
    if reader.is_encrypted:
        if not password:
            raise ValidationError("This PDF is password protected. Enter its password.",
                                  field="password", code=PASSWORD_REQUIRED)
        try:
            ok = reader.decrypt(password)
        except Exception as exc:  # noqa: BLE001 — pypdf raises several types for odd encryption
            raise ValidationError("This PDF's encryption could not be opened.",
                                  field="file", code="statement_pdf_unreadable") from exc
        if not ok:
            raise ValidationError("That password does not open this PDF.",
                                  field="password", code=WRONG_PASSWORD)
    return reader


def unlock(data: bytes, password: str | None) -> bytes:
    """The same PDF with no password on it (unchanged when it was never locked)."""
    reader = _open(data, password)
    if not reader.is_encrypted:
        return data
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def unlock_and_split(data: bytes, password: str | None, *, pages_per_chunk: int,
                     max_pages: int) -> list[PdfChunk]:
    """Plain-PDF chunks of at most ``pages_per_chunk`` pages, in order."""
    if pages_per_chunk < 1:
        raise ValueError("pages_per_chunk must be at least 1")
    reader = _open(data, password)
    total = len(reader.pages)
    if total == 0:
        raise ValidationError("This PDF has no pages.", field="file", code="statement_pdf_unreadable")
    if total > max_pages:
        raise ValidationError(
            f"This PDF has {total} pages; the limit is {max_pages}. Split the statement by month.",
            field="file", code="statement_pdf_too_long",
        )
    chunks: list[PdfChunk] = []
    for start in range(0, total, pages_per_chunk):
        writer = PdfWriter()
        end = min(start + pages_per_chunk, total)
        for i in range(start, end):
            writer.add_page(reader.pages[i])
        buf = io.BytesIO()
        writer.write(buf)
        chunks.append(PdfChunk(start + 1, end, buf.getvalue()))
    return chunks
