"""The analytics reports re-run under real row-level security.

The reports read through the same tenant-scoped session as every other endpoint, but nothing
in ``tests/integration`` can prove that: its schema has no policies and it connects as the
table owner. Re-running them here, as the non-owner application role against a migrated
database, shows they still return the right numbers when the policies are enforced -- and
that company isolation holds in the database, not just in the queries' own WHERE clauses.
"""

from tests.integration.test_analytics_access import *  # noqa: F401,F403
from tests.integration.test_analytics_data_quality import *  # noqa: F401,F403
from tests.integration.test_analytics_executive_reports import *  # noqa: F401,F403
from tests.integration.test_analytics_gst_summary import *  # noqa: F401,F403
from tests.integration.test_analytics_inventory_reports import *  # noqa: F401,F403
from tests.integration.test_analytics_ledger_reports import *  # noqa: F401,F403
from tests.integration.test_analytics_purchasing_reports import *  # noqa: F401,F403
from tests.integration.test_analytics_reports import *  # noqa: F401,F403
from tests.integration.test_analytics_sales_reports import *  # noqa: F401,F403
