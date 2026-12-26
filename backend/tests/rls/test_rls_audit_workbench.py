"""The secretarial audit workbench re-run under real RLS (workbench plan 3.1).

The audit, its checks and its observations are three tables, each with its own company policy; the
cross-company test only means something when the policies are there, which the integration schema lacks."""

from tests.integration.test_secretarial_audit_workbench import *  # noqa: F401,F403
from tests.integration.test_secretarial_audit_workbench import _schema  # noqa: F401 (autouse)
