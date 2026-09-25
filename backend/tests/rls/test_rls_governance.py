"""Meetings, circulars, portal acknowledgements and certified copies re-run under real RLS.

The portal is the interesting part: a director's link is resolved with *no* tenant context
(the token is the only thing known), and only then is the session scoped to the token's
company. That unscoped lookup is the kind of thing an RLS policy can break without any
ordinary integration test noticing.
"""

from tests.integration.test_secretarial_governance import *  # noqa: F401,F403
from tests.integration.test_secretarial_governance import _schema  # noqa: F401 (autouse)
