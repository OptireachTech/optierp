"""The shipped CSR-2 rule applies by the s.135 thresholds -- not to every company.

Regression. The catalogue's CSR-2 carried the Phase 1 static filter (``kinds: [company]``) with a
note saying the thresholds would be evaluated from figures in Phase 4. The engine shipped; the data
never moved, so every company, however small, was told it owed a CSR report -- and the headline
"applicability from your figures" feature had no real rule behind it.

These tests run the *shipped* JSON through the *real* engine, so a future edit to either cannot
silently return to "applies to everyone".
"""

import importlib.util
import json
import pathlib
from decimal import Decimal

from app.models.secretarial import SecretarialEntity
from app.services.secretarial.applicability import Verdict, build_context, evaluate

BACKEND = pathlib.Path(__file__).resolve().parents[2]
RULES = json.loads((BACKEND / "data" / "seeds" / "secretarial_compliance_rules.json").read_text(encoding="utf-8"))
CSR = next(r for r in RULES if r["code"] == "CSR-2")

CRORE = 10_000_000


def _verdict(*, kind="company", **facts):
    entity = SecretarialEntity(entity_name="X", kind=kind, entity_class="private", is_listed=False, status="active")
    return evaluate(CSR["applicability"], build_context(entity, {k: Decimal(v) for k, v in facts.items()}))[0]


def test_a_small_company_does_not_owe_a_csr_report():
    assert _verdict(net_worth=10 * CRORE, turnover=50 * CRORE, net_profit=1 * CRORE) == Verdict.NOT_APPLICABLE


def test_each_of_the_three_statutory_thresholds_is_enough_on_its_own():
    assert _verdict(net_profit=5 * CRORE) == Verdict.APPLIES, "net profit of Rs 5 crore"
    assert _verdict(net_worth=500 * CRORE, net_profit=0) == Verdict.APPLIES, "net worth of Rs 500 crore"
    assert _verdict(turnover=1000 * CRORE, net_profit=0) == Verdict.APPLIES, "turnover of Rs 1,000 crore"


def test_just_under_the_thresholds_does_not_apply():
    assert (
        _verdict(net_worth=500 * CRORE - 1, turnover=1000 * CRORE - 1, net_profit=5 * CRORE - 1)
        == Verdict.NOT_APPLICABLE
    )


def test_missing_figures_are_unknown_never_a_silent_exemption():
    """A compliance tool must not tell a company it owes nothing because a number was never entered."""
    assert _verdict() == Verdict.UNKNOWN


def test_one_known_figure_over_the_line_settles_it_despite_missing_others():
    assert _verdict(net_profit=6 * CRORE) == Verdict.APPLIES


def test_an_llp_is_not_subject_to_s135_whatever_its_figures():
    assert _verdict(kind="llp", net_profit=100 * CRORE) == Verdict.NOT_APPLICABLE


def test_migration_0116_sets_exactly_the_predicate_the_catalogue_ships():
    """Existing databases are brought to the same rule fresh ones seed."""
    path = BACKEND / "migrations" / "versions" / "0116_csr2_applicability_from_figures.py"
    spec = importlib.util.spec_from_file_location("m0116", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert json.loads(module._NEW) == CSR["applicability"]
    assert module._NOTE_NEW == CSR["penalty_note"]
