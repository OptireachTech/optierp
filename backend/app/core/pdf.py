"""Print format rendering (Section 4.5).

Jinja2 templates live in backend/print_formats/ and are loaded once into an
Environment. WeasyPrint converts the rendered HTML to PDF where its native
libraries exist (the Docker image). Elsewhere (a plain Windows/macOS install)
xhtml2pdf, pure Python, renders it instead, so PDFs and emailed attachments work
without Docker. With neither installed the endpoint returns 501.

MANUAL_REVIEW: WeasyPrint assumed as PDF engine (vs. wkhtmltopdf).
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.core.exceptions import AppError, NotFoundError

PRINT_FORMATS_DIR = Path(__file__).resolve().parent.parent.parent / "print_formats"

_env = Environment(
    loader=FileSystemLoader(str(PRINT_FORMATS_DIR)),
    autoescape=select_autoescape(["html"]),
)


class PDFEngineUnavailable(AppError):
    status_code = 501
    code = "ERR_PDF_ENGINE_UNAVAILABLE"


class BlockedResourceError(ValueError):
    """Raised by :func:`safe_url_fetcher`. WeasyPrint logs it and skips the resource."""


def _delegate_fetch(url: str, *args: Any, **kwargs: Any) -> Any:
    """Decode an already-vetted ``data:`` URL with WeasyPrint's own machinery.

    WeasyPrint 69 replaced ``default_url_fetcher`` with ``URLFetcher``; where it exists it
    is also told to allow only ``data``, so the refusal holds even if the check in
    :func:`safe_url_fetcher` were ever loosened.
    """
    try:
        from weasyprint.urls import URLFetcher  # noqa: PLC0415 — optional heavy import
    except ImportError:  # WeasyPrint < 69
        from weasyprint import default_url_fetcher  # noqa: PLC0415

        return default_url_fetcher(url, *args, **kwargs)
    return URLFetcher(allowed_protocols={"data"}, allow_redirects=False).fetch(url)


def safe_url_fetcher(url: str, *args: Any, **kwargs: Any) -> Any:
    """The only URL fetcher WeasyPrint gets: ``data:`` URLs and nothing else.

    WeasyPrint's default fetcher follows ``http(s)://`` and ``file://``, so any URL that
    reaches a template — a logo, a stylesheet, an image in a secretarial document — would
    make the server request internal hosts or read local files on every render
    (docs/SECURITY_AUDIT_2026-11-13.md H1). Every template here is self-contained, so
    refusing the rest costs nothing. A refused resource is skipped; the PDF still renders.
    """
    if not url.strip().lower().startswith("data:"):
        raise BlockedResourceError(f"Refusing to fetch non-data URL in PDF rendering: {url[:80]!r}")
    return _delegate_fetch(url, *args, **kwargs)


def render_print_format(template_name: str, context: dict[str, Any]) -> str:
    """Render a print-format template to HTML."""
    if not (PRINT_FORMATS_DIR / template_name).exists():
        raise NotFoundError(f"Print format '{template_name}' not found")
    template = _env.get_template(template_name)
    return template.render(generated_on=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"), **context)


def _weasyprint_pdf(html: str) -> bytes:
    from weasyprint import HTML  # noqa: PLC0415 — optional heavy import

    return HTML(string=html, url_fetcher=safe_url_fetcher).write_pdf()


def _xhtml2pdf_link_callback(uri: str, rel: str) -> str:
    """xhtml2pdf's resource hook, held to the same rule as WeasyPrint's: ``data:`` only."""
    if not (uri or "").strip().lower().startswith("data:"):
        raise BlockedResourceError(f"Refusing to fetch non-data URL in PDF rendering: {uri[:80]!r}")
    return uri


def _xhtml2pdf_pdf(html: str) -> bytes:
    """Pure-Python fallback (xhtml2pdf + ReportLab) for machines without WeasyPrint's native
    libraries (Pango/Cairo — a plain Windows or macOS install). It understands less CSS, so
    the layout is simpler, but every document still prints."""
    import io  # noqa: PLC0415

    from xhtml2pdf import pisa  # noqa: PLC0415 — optional import

    out = io.BytesIO()
    result = pisa.CreatePDF(src=html, dest=out, encoding="utf-8", link_callback=_xhtml2pdf_link_callback)
    if result.err:
        raise PDFEngineUnavailable("The PDF could not be rendered by the fallback engine (xhtml2pdf)")
    return out.getvalue()


def pdf_engine() -> str | None:
    """Which engine will render PDFs here: 'weasyprint', 'xhtml2pdf', or None."""
    try:
        import weasyprint  # noqa: F401, PLC0415

        return "weasyprint"
    except (ImportError, OSError):
        pass
    try:
        import xhtml2pdf  # noqa: F401, PLC0415

        return "xhtml2pdf"
    except ImportError:
        return None


def html_to_pdf(html: str) -> bytes:
    """WeasyPrint when its native libraries are present (the Docker image), else xhtml2pdf."""
    try:
        return _weasyprint_pdf(html)
    except (ImportError, OSError):  # OSError: WeasyPrint is installed but its native libraries are not
        pass
    try:
        return _xhtml2pdf_pdf(html)
    except ImportError as exc:
        raise PDFEngineUnavailable(
            "PDF generation needs WeasyPrint (with its native libraries) or the pure-Python "
            "fallback: pip install xhtml2pdf"
        ) from exc
