"""Get an upload into a shape the vision provider accepts.

Phone photos are routinely 4-12 MB, over Clairic's 4 MiB per image, and arrive rotated by an EXIF
flag the provider may not read. PDFs are cut into runs of at most N pages (the per-request cap).
CPU-bound, so callers run :func:`prepare_pages` in a thread.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from app.core.exceptions import ValidationError

# Large enough to read small print on a visiting card or an invoice table; larger only costs tokens.
_MAX_SIDE = 2400
_MIN_SIDE = 800
_PROVIDER_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
_MAX_PIXELS = 80_000_000  # refuse decompression bombs


@dataclass(frozen=True, slots=True)
class Page:
    """One provider request's worth of media: an image, or a PDF of ``page_count`` pages."""

    content_type: str
    data: bytes
    page_count: int = 1

    @property
    def is_pdf(self) -> bool:
        return self.content_type == "application/pdf"


def shrink_image(raw: bytes, content_type: str, *, max_bytes: int) -> tuple[bytes, str]:
    """Upright, at most ``_MAX_SIDE`` on the long edge and under ``max_bytes``; unchanged when it
    already is, so a clean scan is not recompressed."""
    from PIL import Image, ImageOps, UnidentifiedImageError  # noqa: PLC0415

    try:
        image = Image.open(io.BytesIO(raw))
        if image.width * image.height > _MAX_PIXELS:
            raise ValidationError("That image is too large to process.", code="capture_image_too_large")
        image.load()
    except UnidentifiedImageError as exc:
        raise ValidationError("That file is not an image we can read.", code="capture_bad_image") from exc
    except OSError as exc:
        raise ValidationError("That image is damaged or incomplete.", code="capture_bad_image") from exc

    needs_rotation = image.getexif().get(0x0112, 1) != 1  # EXIF orientation
    if (
        not needs_rotation
        and content_type in _PROVIDER_IMAGE_TYPES
        and len(raw) <= max_bytes
        and max(image.size) <= _MAX_SIDE
    ):
        return raw, content_type
    oriented = ImageOps.exif_transpose(image)

    img = oriented.convert("RGB") if oriented.mode not in ("RGB", "L") else oriented
    side = min(max(img.size), _MAX_SIDE)
    quality = 85
    while True:
        work = img
        if max(img.size) > side:
            scale = side / max(img.size)
            work = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.LANCZOS)
        out = io.BytesIO()
        work.save(out, format="JPEG", quality=quality, optimize=True)
        if out.tell() <= max_bytes:
            return out.getvalue(), "image/jpeg"
        if quality > 60:
            quality -= 10
        elif side > _MIN_SIDE:
            side = int(side * 0.8)
        else:
            raise ValidationError("That image is too large to send for reading.", code="capture_image_too_large")


def split_pdf(raw: bytes, *, pages_per_request: int, max_pages: int, max_bytes: int) -> list[Page]:
    from pypdf import PdfReader, PdfWriter  # noqa: PLC0415
    from pypdf.errors import PyPdfError  # noqa: PLC0415

    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            raise ValidationError("That PDF is password-protected. Remove the password and upload again.",
                                  code="capture_pdf_encrypted")
        total = len(reader.pages)
    except PyPdfError as exc:
        raise ValidationError("That PDF could not be read.", code="capture_bad_pdf") from exc
    if total == 0:
        raise ValidationError("That PDF has no pages.", code="capture_bad_pdf")
    if total > max_pages:
        raise ValidationError(f"That PDF has {total} pages; the limit is {max_pages}.", code="capture_pdf_too_long")
    if total <= pages_per_request and len(raw) <= max_bytes:
        return [Page("application/pdf", raw, total)]
    chunks: list[Page] = []
    for start in range(0, total, pages_per_request):
        writer = PdfWriter()
        for index in range(start, min(start + pages_per_request, total)):
            writer.add_page(reader.pages[index])
        out = io.BytesIO()
        writer.write(out)
        if out.tell() > max_bytes:
            raise ValidationError(
                "Those PDF pages are too large to send for reading. Upload photos of the pages instead.",
                code="capture_pdf_too_large",
            )
        chunks.append(Page("application/pdf", out.getvalue(), min(pages_per_request, total - start)))
    return chunks


def prepare_pages(raw: bytes, content_type: str, *, pages_per_request: int, max_pdf_pages: int, max_bytes: int) -> list[Page]:
    if content_type == "application/pdf":
        return split_pdf(raw, pages_per_request=pages_per_request, max_pages=max_pdf_pages, max_bytes=max_bytes)
    data, ctype = shrink_image(raw, content_type, max_bytes=max_bytes)
    return [Page(ctype, data, 1)]
