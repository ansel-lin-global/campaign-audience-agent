import pytest

from audience import synthetic
from audience.brief import Brief
from audience.evaluation import (
    GRADUATE_KAPPA,
    MIN_LABELS,
    Feedback,
    check_report,
    cohen_kappa,
    fidelity_input,
    marketer_view,
    rubric_input,
    structural_check,
    to_label,
)
from audience.graph import PlanSession
from audience.hypothesis import fingerprint
from audience.text_to_sql import MockTextToSql
from tests import initial_design

BRIEF_TEXT = "Launch our new monitor in DE and JP"
BRIEF = Brief(markets=["DE", "JP"], product_line="monitor", campaign_type="launch")


@pytest.fixture(scope="module")
def con():
    return synthetic.load(synthetic.generate(n_members=5000, seed=0))


@pytest.fixture
def plan(con, fake_llm):
    session = PlanSession(fake_llm, MockTextToSql(con), con)
    first = session.start(BRIEF)
    card = first["cards"][0]
    after = session.send(
        {"action": "adjust", "idea": fingerprint(card.idea), "instruction": "only the last 30 days"}
    )
    return first["cards"], after["cards"]


# --- feedback is the label --------------------------------------------------------------


def test_marketer_feedback_is_the_label_as_given():
    fb = Feedback(card="fp", check="rubric", thumbs_up=False, notes="Too broad for a launch")
    assert to_label(fb) is False


def test_noise_is_filtered_not_rescored():
    assert to_label(Feedback(card="fp", check="rubric", thumbs_up=True, notes="test")) is None
    assert to_label(Feedback(card="fp", check="rubric", thumbs_up=True, notes="asdf")) is None
    assert to_label(Feedback(card="fp", check="rubric", thumbs_up=True, notes="")) is True


def test_initial_design_lets_the_curator_override_the_marketer():
    fb = Feedback(card="fp", check="rubric", thumbs_up=False, notes="Too broad for a launch")
    assert initial_design.curator_rescore(fb, curator_opinion=True) != to_label(fb)


def test_faithfulness_is_not_labelled_by_marketers():
    # A marketer cannot see the evidence, so their feedback never labels faithfulness.
    with pytest.raises(ValueError):
        Feedback(card="fp", check="faithfulness", thumbs_up=True, notes="looks right")


# --- regression: the judge sees only what the labeler saw --------------------------------

HIDDEN = {"sql", "fingerprint", "targeting", "window_days", "product_lines", "task_id"}


def _keys(obj) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in _keys(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in _keys(v)}
    return set()


def test_rubric_input_holds_only_the_brief_and_the_card_view(plan):
    cards, _ = plan
    payload = rubric_input(BRIEF_TEXT, marketer_view(cards[1]))
    assert not _keys(payload) & HIDDEN
    assert payload["brief"] == BRIEF_TEXT


def test_fidelity_input_holds_the_request_and_both_views(plan):
    before, after = plan
    payload = fidelity_input(
        after[0].adjustments[0].request, marketer_view(before[0]), marketer_view(after[0])
    )
    assert not _keys(payload) & HIDDEN
    assert payload["request"] == "only the last 30 days"


def test_marketer_view_matches_what_the_card_shows(plan):
    cards, _ = plan
    view = marketer_view(cards[1])
    assert view.label == cards[1].idea.label
    assert view.reachable == cards[1].sizing.reachable
    assert [c.basis for c in view.conditions] == [c.basis for c in cards[1].evidence.conditions]


# --- structural check (code, no judge) ----------------------------------------------------


def test_structural_check_passes_on_real_cards(plan):
    cards, after = plan
    assert all(structural_check(c) for c in cards + after)


def test_structural_check_catches_reachable_above_matched(plan):
    cards, _ = plan
    broken = cards[0].model_copy(deep=True)
    broken.sizing.reachable = broken.sizing.matched + 1
    assert not structural_check(broken)


# --- agreement and graduation --------------------------------------------------------------


def test_kappa_is_one_for_perfect_agreement_and_zero_for_a_constant_judge():
    human = [True] * 9 + [False]
    assert cohen_kappa(human, human) == pytest.approx(1.0)
    assert cohen_kappa(human, [True] * 10) == pytest.approx(0.0)


def test_kappa_is_undefined_when_both_sides_are_constant():
    assert cohen_kappa([True] * 40, [True] * 40) is None
    r = check_report("instruction_fidelity", [True] * 40, [True] * 40)
    assert r.raw_agreement == 1.0
    assert r.status == "shadow"


def test_a_constant_judge_with_high_raw_agreement_stays_in_shadow():
    human = [True] * 45 + [False] * 5
    r = check_report("rubric", human, [True] * 50)
    assert r.raw_agreement == pytest.approx(0.9)
    assert r.status == "shadow"


def test_a_good_judge_with_enough_labels_graduates():
    human = [True] * 30 + [False] * 20
    judge = list(human)
    judge[0] = False  # one disagreement
    r = check_report("rubric", human, judge)
    assert r.kappa >= GRADUATE_KAPPA
    assert r.status == "graduated"


def test_too_few_labels_stays_in_shadow_even_with_perfect_agreement():
    human = [True, False] * ((MIN_LABELS - 1) // 2)
    r = check_report("faithfulness", human, list(human))
    assert r.n < MIN_LABELS
    assert r.status == "shadow"
