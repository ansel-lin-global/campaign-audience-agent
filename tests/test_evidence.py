import threading
import time

import pytest

from audience import synthetic
from audience.brief import Brief
from audience.evidence import fetch_evidence, question, settle
from audience.graph import run_plan
from audience.hypothesis import Hypothesis, Targeting, fingerprint
from audience.llm import FakeChatModel
from audience.negotiator import negotiate
from audience.text_to_sql import ClarifyingQuestion, MockTextToSql
from tests import initial_design

BRIEF = Brief(markets=["DE", "JP"], product_line="monitor", campaign_type="launch")


@pytest.fixture(scope="module")
def con():
    return synthetic.load(synthetic.generate(n_members=3000, seed=5))


@pytest.fixture
def agent(con):
    return MockTextToSql(con)


def idea(action="bought", products=("monitor",), days=365, qualifier=None):
    t = Targeting(
        action=action, product_lines=list(products), window_days=days, qualifier=qualifier
    )
    return Hypothesis(label="x", targeting=t, sources=["llm"])


# --- the agent answers clarifying questions itself ---------------------------------


def test_clarification_is_negotiated_not_forwarded(agent, fake_llm):
    h = idea(days=None)
    ev = fetch_evidence(BRIEF, h, agent, fake_llm)
    assert ev.status == "retrieved"
    assert ev.count > 0
    assert [(c.id, c.value) for c in ev.conditions] == [("window", "365")]
    assert ev.conditions[0].basis


def test_initial_design_hands_the_question_to_the_marketer(agent):
    reply = agent.ask(question(idea(days=None), BRIEF.markets))
    assert initial_design.forward_to_marketer(reply).startswith("Please answer")


# --- regression: breakdown answers are never summed -------------------------------


def test_breakdown_is_reasked_as_one_distinct_total(agent, fake_llm):
    h = idea(products=("monitor", "keyboard"))
    ev = fetch_evidence(BRIEF, h, agent, fake_llm)
    assert ev.status == "retrieved"

    breakdown = agent.ask(question(h, BRIEF.markets))
    summed = initial_design.sum_breakdown(breakdown)
    assert summed > ev.count  # members who bought both lines are counted twice


def test_breakdown_twice_is_unretrieved_never_summed(con, fake_llm):
    agent = MockTextToSql(con, always_breakdown=True)
    ev = fetch_evidence(BRIEF, idea(products=("monitor", "keyboard")), agent, fake_llm)
    assert ev.status == "unretrieved"
    assert ev.count is None
    assert ev.reason == "breakdown_answer"


# --- regression: answering an undefined term keeps settled values ------------------


def test_answering_an_undefined_term_keeps_the_settled_window(agent, fake_llm):
    ev = fetch_evidence(BRIEF, idea(days=None, qualifier="high-value"), agent, fake_llm)
    assert ev.status == "retrieved"
    assert {c.id: c.value for c in ev.conditions} == {"window": "365", "term:high-value": "300"}


def test_initial_settle_drops_the_window():
    settled = {"window": "365"}
    assert "window" not in initial_design.settle(settled, {"term:high-value": "300"})
    assert settle(settled, {"term:high-value": "300"}) == {
        "window": "365",
        "term:high-value": "300",
    }


def test_settle_never_overwrites_a_settled_value():
    assert settle({"window": "365"}, {"window": "30"}) == {"window": "365"}


# --- negotiator rules ----------------------------------------------------------------


def _llm(answers, give_up=False):
    return FakeChatModel(lambda p, s: {"answers": answers, "give_up": give_up, "reason": ""})


MARKETS_Q = [ClarifyingQuestion(id="markets", text="Which markets?")]


def test_negotiator_never_adds_a_market_outside_the_brief():
    llm = _llm([{"id": "markets", "value": "DE,JP,US", "basis": "similar markets"}])
    out = negotiate(BRIEF, idea(), MARKETS_Q, llm)
    assert out.give_up
    assert "market" in out.reason


def test_negotiator_accepts_a_subset_of_the_brief_markets():
    llm = _llm([{"id": "markets", "value": "DE", "basis": "brief"}])
    assert not negotiate(BRIEF, idea(), MARKETS_Q, llm).give_up


def test_negotiator_drops_answers_to_questions_not_asked_this_round():
    llm = _llm(
        [
            {"id": "markets", "value": "DE", "basis": "brief"},
            {"id": "window", "value": "30", "basis": "guess"},
        ]
    )
    out = negotiate(BRIEF, idea(), MARKETS_Q, llm)
    assert [a.id for a in out.answers] == ["markets"]


def test_negotiator_gives_up_when_a_question_is_left_unanswered():
    out = negotiate(BRIEF, idea(), MARKETS_Q, _llm([]))
    assert out.give_up


def test_giving_up_cancels_and_marks_unretrieved(agent):
    llm = _llm([], give_up=True)
    ev = fetch_evidence(BRIEF, idea(days=None), agent, llm)
    assert ev.status == "unretrieved"
    assert ev.reason.startswith("negotiator_gave_up")
    assert agent.cancelled  # the open task was cancelled


# --- the fan-out ---------------------------------------------------------------------


def test_one_failing_branch_does_not_fail_the_run(con, fake_llm):
    agent = MockTextToSql(con, fail_on="add_to_cart")
    out = run_plan(BRIEF, fake_llm, agent, warehouse=con)
    status = {e.status for e in out["evidence"]}
    assert "error" in status
    assert "retrieved" in status
    assert len(out["evidence"]) == len(out["ideas"])


def test_evidence_comes_back_in_idea_order(con, fake_llm):
    out = run_plan(BRIEF, fake_llm, MockTextToSql(con), warehouse=con)
    assert [e.fingerprint for e in out["evidence"]] == [fingerprint(h) for h in out["ideas"]]


class _SlowAgent(MockTextToSql):
    def __init__(self, con):
        super().__init__(con)
        self.active = 0
        self.peak = 0
        self.lock = threading.Lock()

    def ask(self, q):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        time.sleep(0.05)
        with self.lock:
            self.active -= 1
        return super().ask(q)


def test_fan_out_respects_the_concurrency_cap(con, fake_llm):
    agent = _SlowAgent(con)
    run_plan(BRIEF, fake_llm, agent, warehouse=con, max_concurrency=2)
    assert agent.peak <= 2


def test_parallel_branches_can_share_one_agent(con, fake_llm):
    # Found while testing: a shared DuckDB connection is not thread-safe, so parallel
    # branches failed at random. Run several times to make a race likely to show.
    for _ in range(5):
        out = run_plan(BRIEF, fake_llm, MockTextToSql(con), warehouse=con, max_concurrency=5)
        assert [e.reason for e in out["evidence"] if e.status == "error"] == []
