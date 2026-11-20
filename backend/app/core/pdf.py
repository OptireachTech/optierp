"""Print format rendering (Section 4.5).

Jinja2 templates live in backend/print_formats/ and are loaded once into an
Environment. WeasyPrint converts the rendered HTML to PDF; it is an optional
dependency (``pip install .[pdf]``) so environments without its native libs
can still run everything else — the endpoint then returns 501.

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


def html_to_pdf(html: str) -> bytes:
    try:
        from weasyprint import HTML  # noqa: PLC0415 — optional heavy import
    except (ImportError, OSError) as exc:  # OSError: WeasyPrint is installed but its native libraries are not
        raise PDFEngineUnavailable(
            "PDF generation requires WeasyPrint: pip install 'optireach-erp-backend[pdf]'"
        ) from exc
    return HTML(string=html, url_fetcher=safe_url_fetcher).write_pdf()
