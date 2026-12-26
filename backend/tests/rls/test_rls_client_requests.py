"""Client request lists re-run under real RLS (workbench plan 2.5).

The client's upload link runs with no tenant context until its token is looked up, and the accepted
file and figure are then written under the tenant the token names. Only real RLS shows both working:
the integration schema has no policies at all."""

from tests.integration.test_secretarial_client_requests import *  # noqa: F401,F403
from tests.integration.test_secretarial_client_requests import _schema  # noqa: F401 (autouse)
