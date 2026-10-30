"""The client portal re-run under real RLS.

The portal is the one surface that runs with NO tenant context until a token has been
looked up, so it depends entirely on the token table's policy letting an unscoped
session find a row by its hash. Only real RLS can show that working."""

from tests.integration.test_client_portal import *  # noqa: F401,F403
from tests.integration.test_client_portal import _schema  # noqa: F401 (autouse)
