"""Analytics reports. Importing this package registers every report module below."""

from app.services.reports import (  # noqa: F401  (import registers the reports)
    books,
    cash,
    data_quality,
    executive,
    gst_summary,
    inventory,
    profitability,
    purchasing,
    sales,
)
