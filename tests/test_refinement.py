import pytest

from audience import synthetic
from audience.brief import Brief
from audience.graph import PlanSession, run_plan
from audience.hypothesis import fingerprint
from audience.refine import MAX_REVISIONS, SHOW_MAX
from audience.text_to_sql import MockTextToSql
from tests import initial_design

BRIEF = Brief(markets=["DE", "JP"], product_line="monitor", campaign_type="launch")


@pytest.fixture(scope="module")
def con():
    return synthetic.load(synthetic.generate(n_members=5000, seed=0))


@pytest.fixture
def session(con, fake_llm):
    return PlanSession(fake_llm, MockTextToSql(con), con)


def fps(state):
    return [fingerprint(c.idea) for c in state["cards"]]


def test_first_round_shows_cards_and_waits(session):
    state = session.start(BRIEF)
    assert state["status"] == "awaiting_feedback"
    assert 0 < len(state["cards"]) <= SHOW_MAX
    assert state["reserve"]  # this brief has more ideas than fit on the first screen
    assert session.waiting


def test_accept_ends_the_plan(session):
    session.start(BRIEF)
    state = session.send({"action": "accept"})
    assert state["status"] == "accepted"
    assert not session.waiting


# --- regression: a swapped-out idea never comes back --------------------------------


def test_want_other_replaces_the_card_with_a_new_idea(session):
    first = session.start(BRIEF)
    gone = fps(first)[2]
    state = session.send({"action": "want_other", "idea": gone})
    assert gone not in fps(state)
    assert len(state["cards"]) == len(first["cards"])
    assert gone in state["excluded"]


def test_swapped_out_ideas_never_reappear_in_the_same_plan(session):
    state = session.start(BRIEF)
    gone = []
    for _ in range(3):
        target = fps(state)[0]
        gone.append(target)
        state = session.send({"action": "want_other", "idea": target})
        assert not set(gone) & set(fps(state))
        assert not set(gone) & {fingerprint(c.idea) for c in state["reserve"]}


def test_initial_design_brings_a_swapped_out_idea_back(session, con, fake_llm):
    first = session.start(BRIEF)
    gone = fps(first)[2]
    again = initial_design.run_again(run_plan, BRIEF, fake_llm, MockTextToSql(con), con)
    assert gone in [fingerprint(h) for h in again["ideas"]]


def test_want_other_with_an_empty_reserve_removes_the_card_and_says_so(session):
    state = session.start(BRIEF)
    for _ in range(len(state["reserve"])):
        state = session.send({"action": "want_other", "idea": fps(state)[0]})
    shown = len(state["cards"])
    state = session.send({"action": "want_other", "idea": fps(state)[0]})
    assert len(state["cards"]) == shown - 1
    assert "no other ideas" in state["message"].lower()


# --- adjust changes only the targeted card -------------------------------------------


def test_adjust_changes_only_the_targeted_card(session):
    first = session.start(BRIEF)
    target = fps(first)[0]
    state = session.send(
        {"action": "adjust", "idea": target, "instruction": "only the last 30 days"}
    )
    adjusted = state["cards"][0]
    assert adjusted.idea.targeting.window_days == 30
    assert adjusted.adjustments[0].request == "only the last 30 days"
    assert adjusted.sizing is not None
    for before, after in zip(first["cards"][1:], state["cards"][1:], strict=True):
        assert before == after  # same idea, same evidence, same sizing


def test_adjust_into_a_swapped_out_idea_is_refused(session):
    state = session.start(BRIEF)
    # Card 2 has no qualifier, so the right instruction can turn it into card 0's idea.
    a, b = fps(state)[0], fps(state)[2]
    target = state["cards"][2].idea
    assert target.targeting.qualifier is None
    state = session.send({"action": "want_other", "idea": a})
    # Ask card b to become the idea that was just swapped out (same targeting as a).
    gone = next(h for h in session.history[0]["cards"] if fingerprint(h.idea) == a).idea.targeting
    instruction = f"{gone.action} {' '.join(gone.product_lines)} last {gone.window_days} days"
    state = session.send({"action": "adjust", "idea": b, "instruction": instruction})
    assert a not in fps(state)
    assert "swapped out" in state["message"]
    assert next(c for c in state["cards"] if fingerprint(c.idea) == b).idea == target


# --- the cap ---------------------------------------------------------------------------


def test_revision_cap_ends_the_loop_with_a_message(session):
    state = session.start(BRIEF)
    for _ in range(MAX_REVISIONS):
        state = session.send(
            {"action": "adjust", "idea": fps(state)[0], "instruction": "last 60 days"}
        )
    assert state["status"] == "capped"
    assert "limit" in state["message"].lower()
    assert not session.waiting


def test_resuming_does_not_rerun_sources_or_evidence(con, fake_llm):
    agent = MockTextToSql(con)
    session = PlanSession(fake_llm, agent, con)
    session.start(BRIEF)
    llm_calls, tasks = len(fake_llm.calls), len(agent.tasks)
    session.send({"action": "want_other", "idea": fps(session.history[-1])[0]})
    session.send({"action": "accept"})
    assert (len(fake_llm.calls), len(agent.tasks)) == (llm_calls, tasks)


def test_checkpointed_types_are_registered(con, fake_llm, caplog):
    # Found while testing: LangGraph logs (and will later block) unregistered types it
    # reads back from a checkpoint.
    session = PlanSession(fake_llm, MockTextToSql(con), con)
    session.start(BRIEF)
    session.send(
        {"action": "adjust", "idea": fps(session.history[-1])[0], "instruction": "last 60 days"}
    )
    assert "unregistered type" not in caplog.text


def test_an_adjustment_that_changes_nothing_is_reported_not_applied(session):
    # Found by the eval: the card was relabelled and the agent said "Adjusted" although
    # the audience itself had not changed.
    first = session.start(BRIEF)
    target = fps(first)[0]
    state = session.send(
        {"action": "adjust", "idea": target, "instruction": "make it more premium"}
    )
    assert state["cards"][0] == first["cards"][0]
    assert "could not apply" in state["message"].lower()
