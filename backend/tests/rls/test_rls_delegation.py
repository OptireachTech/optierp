"""The delegation suite, re-run under real row-level security.

Not a copy: the test bodies are imported from tests/integration/test_engagements.py and
run against the ``ctx`` in this directory's conftest, which connects as the restricted
application role to a database built by ``alembic upgrade head``. Everything that suite
asserts about who can see what must hold when Postgres is actually enforcing the
policies -- and several of the mechanisms it exercises (the engagement's two-sided
policy, the invitation table's unscoped lookup, the entity-access allow-list) only
exist as policies, so a green integration run says nothing about them.
"""

from tests.integration.test_engagements import *  # noqa: F401,F403
from tests.integration.test_engagements import _delegated_roles_seeded  # noqa: F401 (autouse)
