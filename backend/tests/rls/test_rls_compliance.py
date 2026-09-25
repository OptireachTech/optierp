"""The compliance calendar and the nightly reminder job re-run under real RLS.

The nightly job is the interesting part: it runs with no request at all, walking every
tenant and setting the RLS context per tenant itself. Get that wrong and it reads nothing
-- and reports success.
"""

from tests.integration.test_secretarial_compliance import *  # noqa: F401,F403
from tests.integration.test_secretarial_compliance import _schema  # noqa: F401 (autouse)
