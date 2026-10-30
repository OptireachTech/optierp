"""Analytics reports. Importing this package registers every report module below."""

from app.services.reports import (  # noqa: F401  (import registers the reports)
    alerts,
    analysis,
    assets,
    books,
    cash,
    comparative,
    data_quality,
    executive,
    gst_summary,
    inventory,
    itc,
    msme,
    production,
    profitability,
    purchasing,
    ratios,
    sales,
    scorecard,
    tds,
)
