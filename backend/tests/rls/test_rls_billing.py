"""Time and fees re-run under real RLS (workbench plan 3.3).

The invoice is made by the selling module, which commits part-way; the fees are then linked in a new
transaction. Only real RLS shows that the second transaction still runs as the firm."""

from tests.integration.test_secretarial_billing import *  # noqa: F401,F403
from tests.integration.test_secretarial_billing import _schema  # noqa: F401 (autouse)
