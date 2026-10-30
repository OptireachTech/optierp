"""The analytics reports re-run under real row-level security.

The reports read through the same tenant-scoped session as every other endpoint, but nothing
in ``tests/integration`` can prove that: its schema has no policies and it connects as the
table owner. Re-running them here, as the non-owner application role against a migrated
database, shows they still return the right numbers when the policies are enforced -- and
that company isolation holds in the database, not just in the queries' own WHERE clauses.
"""

from tests.integration.test_analytics_access import *  # noqa: F401,F403
from tests.integration.test_analytics_access_wave2 import *  # noqa: F401,F403
from tests.integration.test_analytics_access_wave3 import *  # noqa: F401,F403
from tests.integration.test_analytics_budget_monthly import *  # noqa: F401,F403
from tests.integration.test_analytics_cash_forecast import *  # noqa: F401,F403
from tests.integration.test_analytics_recurring_commitments import *  # noqa: F401,F403
from tests.integration.test_analytics_receivables_forecast import *  # noqa: F401,F403
from tests.integration.test_analytics_stock_out_risk import *  # noqa: F401,F403
from tests.integration.test_analytics_column_help import *  # noqa: F401,F403
from tests.integration.test_analytics_access_wave4 import *  # noqa: F401,F403
from tests.integration.test_analytics_tax_audit import *  # noqa: F401,F403
from tests.integration.test_analytics_tax_depreciation import *  # noqa: F401,F403
from tests.integration.test_analytics_wip_valuation import *  # noqa: F401,F403
from tests.integration.test_analytics_access_wave4b import *  # noqa: F401,F403
from tests.integration.test_analytics_returns_concentration import *  # noqa: F401,F403
from tests.integration.test_analytics_pricing import *  # noqa: F401,F403
from tests.integration.test_analytics_common_size import *  # noqa: F401,F403
from tests.integration.test_analytics_unallocated_payments import *  # noqa: F401,F403
from tests.integration.test_analytics_stock_analysis import *  # noqa: F401,F403
from tests.integration.test_analytics_access_batch3 import *  # noqa: F401,F403
from tests.integration.test_analytics_sales_flow import *  # noqa: F401,F403
from tests.integration.test_analytics_purchase_flow import *  # noqa: F401,F403
from tests.integration.test_analytics_customers import *  # noqa: F401,F403
from tests.integration.test_analytics_access_batch4 import *  # noqa: F401,F403
from tests.integration.test_analytics_banking import *  # noqa: F401,F403
from tests.integration.test_analytics_costing import *  # noqa: F401,F403
from tests.integration.test_analytics_stock_checks import *  # noqa: F401,F403
from tests.integration.test_analytics_access_batch5 import *  # noqa: F401,F403
from tests.integration.test_analytics_production_ops import *  # noqa: F401,F403
from tests.integration.test_analytics_assets_ops import *  # noqa: F401,F403
from tests.integration.test_analytics_compliance_ops import *  # noqa: F401,F403
from tests.integration.test_analytics_access_batch6 import *  # noqa: F401,F403
from tests.integration.test_analytics_recurring_fx_serials import *  # noqa: F401,F403
from tests.integration.test_analytics_health import *  # noqa: F401,F403
from tests.integration.test_analytics_alerts import *  # noqa: F401,F403
from tests.integration.test_analytics_asset_schedule import *  # noqa: F401,F403
from tests.integration.test_analytics_export import *  # noqa: F401,F403
from tests.integration.test_analytics_financial_statements import *  # noqa: F401,F403
from tests.integration.test_analytics_inventory_turnover import *  # noqa: F401,F403
from tests.integration.test_analytics_msme import *  # noqa: F401,F403
from tests.integration.test_analytics_production_variance import *  # noqa: F401,F403
from tests.integration.test_analytics_scorecard import *  # noqa: F401,F403
from tests.integration.test_analytics_tax_reports import *  # noqa: F401,F403
from tests.integration.test_analytics_trade_analysis import *  # noqa: F401,F403
from tests.integration.test_analytics_data_quality import *  # noqa: F401,F403
from tests.integration.test_analytics_executive_reports import *  # noqa: F401,F403
from tests.integration.test_analytics_gst_summary import *  # noqa: F401,F403
from tests.integration.test_analytics_inventory_reports import *  # noqa: F401,F403
from tests.integration.test_analytics_ledger_reports import *  # noqa: F401,F403
from tests.integration.test_analytics_purchasing_reports import *  # noqa: F401,F403
from tests.integration.test_analytics_reports import *  # noqa: F401,F403
from tests.integration.test_analytics_sales_reports import *  # noqa: F401,F403
