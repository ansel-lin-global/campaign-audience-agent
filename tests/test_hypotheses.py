import pytest

from audience import synthetic
from audience.brief import Brief
from audience.graph import run_plan
from audience.hypothesis import Hypothesis, Targeting, fingerprint, join, missing_required
from audience.llm import FakeChatModel
from audience.sources import SOURCES
from audience.text_to_sql import MockTextToSql
from tests.initial_design import blended_ideas

LAUNCH = Brief(markets=["DE", "JP"], product_line="monitor", campaign_type="launch")


def idea(label, action, products, days, source):
    t = Targeting(action=action, product_lines=products, window_days=days)
    return Hypothesis(label=label, targeting=t, sources=[source])


# --- fingerprint and join ---------------------------------------------------


def test_fingerprint_ignores_wording_and_order_of_product_lines():
    a = idea("Recent monitor browsers", "viewed", ["monitor", "laptop"], 90, "llm")
    b = idea("People looking at screens", "viewed", ["laptop", "monitor"], 120, "behavior")
    assert fingerprint(a) == fingerprint(b)


def test_fingerprint_separates_different_audiences():
    a = idea("x", "viewed", ["monitor"], 30, "llm")
    assert fingerprint(a) != fingerprint(idea("x", "bought", ["monitor"], 30, "llm"))
    assert fingerprint(a) != fingerprint(idea("x", "viewed", ["laptop"], 30, "llm"))
    assert fingerprint(a) != fingerprint(idea("x", "viewed", ["monitor"], 365, "llm"))


def test_join_collapses_duplicates_and_keeps_every_source():
    pooled = join(
        [
            idea("Recent monitor browsers", "viewed", ["monitor"], 90, "llm"),
            idea("Viewed monitors", "viewed", ["monitor"], 90, "behavior"),
            idea("Laptop owners", "bought", ["laptop"], 365, "history"),
        ]
    )
    assert len(pooled) == 2
    assert pooled[0].label == "Recent monitor browsers"  # first one wins the wording
    assert pooled[0].sources == ["llm", "behavior"]


def test_join_is_deterministic():
    ideas = [idea(f"i{i}", "viewed", ["monitor"], d, "llm") for i, d in enumerate([30, 90, 365])]
    assert join(ideas) == join(list(ideas))


# --- the "this source must produce" rule -------------------------------------


def test_launch_requires_the_sales_kit_source():
    ideas = [idea("x", "viewed", ["monitor"], 90, "llm")]
    assert missing_required(ideas, LAUNCH) == ["sales_kit"]
    ideas.append(idea("y", "registered", ["laptop"], 365, "sales_kit"))
    assert missing_required(ideas, LAUNCH) == []


def test_initial_design_cannot_meet_the_launch_rule():
    # Even when the blended call returns a sales-kit-style idea, nothing says where it
    # came from, so the rule cannot be checked; it fails closed.
    llm = FakeChatModel(
        lambda p, s: {
            "ideas": [
                {
                    "label": "Creators who registered a laptop",
                    "targeting": {
                        "action": "registered",
                        "product_lines": ["laptop"],
                        "window_days": 365,
                    },
                }
            ]
        }
    )
    blended = [
        Hypothesis(label=i.label, targeting=i.targeting, sources=[])
        for i in blended_ideas(LAUNCH, llm)
    ]
    assert missing_required(blended, LAUNCH) == ["sales_kit"]


def test_initial_design_returns_duplicates():
    t = {"action": "viewed", "product_lines": ["monitor"], "window_days": 90}
    llm = FakeChatModel(
        lambda p, s: {
            "ideas": [
                {"label": "Recent monitor browsers", "targeting": t},
                {"label": "Viewed monitors lately", "targeting": t},
            ]
        }
    )
    assert len(blended_ideas(LAUNCH, llm)) == 2  # the blended call has no join step


# --- each source alone --------------------------------------------------------


@pytest.mark.parametrize("name", list(SOURCES))
def test_each_source_runs_alone_and_tags_itself(name, fake_llm):
    source = SOURCES[name]
    if not source.applies(LAUNCH):
        pytest.skip(f"{name} does not apply to this brief")
    ideas = source.generate(LAUNCH, fake_llm)
    assert ideas
    assert all(i.sources == [name] for i in ideas)
    assert all(set(i.targeting.product_lines) for i in ideas)


def test_review_notes_source_skips_markets_without_notes():
    brief = Brief(markets=["BR"], product_line="monitor", campaign_type="launch")
    assert not SOURCES["review_notes"].applies(brief)


def test_sales_kit_source_skips_products_without_a_kit():
    brief = Brief(markets=["US"], product_line="router", campaign_type="promotion")
    assert not SOURCES["sales_kit"].applies(brief)


# --- the graph ----------------------------------------------------------------


@pytest.fixture(scope="module")
def agent():
    return MockTextToSql(synthetic.load(synthetic.generate(n_members=500, seed=0)))


def test_graph_runs_all_sources_in_parallel_and_joins(fake_llm, agent):
    out = run_plan(LAUNCH, fake_llm, agent, warehouse=agent.con)
    runs = {r["source"]: r["status"] for r in out["source_runs"]}
    assert set(runs) == set(SOURCES)
    assert out["missing_required"] == []
    fps = [fingerprint(h) for h in out["ideas"]]
    assert len(fps) == len(set(fps))
    assert any(len(h.sources) > 1 for h in out["ideas"])  # at least one cross-source merge


def test_graph_reports_a_required_source_that_produced_nothing(fake_llm, agent):
    brief = Brief(markets=["US"], product_line="router", campaign_type="launch")  # no kit
    out = run_plan(brief, fake_llm, agent, warehouse=agent.con)
    assert out["missing_required"] == ["sales_kit"]
    assert {r["source"]: r["status"] for r in out["source_runs"]}["sales_kit"] == "skipped"
