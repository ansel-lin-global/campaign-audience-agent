# Campaign Audience Agent

An agent that turns a marketer's free-text campaign brief ("Launch our new monitor in DE
and JP") into sized, sendable audience ideas, then refines them in conversation with the
marketer until they accept.

It is a rebuild, from scratch and on synthetic data, of a system I worked on. The code is
new; the decisions are the ones that held up. Each one replaced an initial design that
broke in a specific way, and each is reproduced in `tests/initial_design.py` so the
tests show the initial design failing and the current one passing.

Everything runs on a laptop: synthetic data in DuckDB, a local stand-in for the
text-to-SQL service, and a deterministic fake LLM. No cloud credentials.

## What changed, and why

| Initial design | What broke | Current design | |
|---|---|---|---|
| One blended LLM call proposes every audience | No provenance; no way to require a source ("a launch must include the sales kit"); duplicates under different names | Five independent sources in parallel, a deterministic join that removes duplicates by fingerprint and keeps every backing source, required sources checked | [ADR 001](docs/adr/001-five-independent-hypothesis-sources.md) · [#9](https://github.com/ansel-lin-global/campaign-audience-agent/pull/9) |
| The text-to-SQL agent's clarifying questions go to the marketer | Marketers can't answer data-definition questions. Once the agent answered for itself: a per-segment breakdown was summed into the audience size, and settled values were overwritten | The agent negotiates (one structured LLM call per round, rules enforced in code); breakdowns are never summed; settled values never change; the card shows the negotiated conditions | [ADR 002](docs/adr/002-agent-negotiates-clarifications.md) · [#10](https://github.com/ansel-lin-global/campaign-audience-agent/pull/10) |
| A hard size gate discards ideas and replans | Small is often the point (a niche launch); raw matches include people the channel can't reach | Matched → reachable funnel per market; an advisory tier that never removes an idea. A backtest showed no single share cutoff fits markets of different size, so "small" is a count | [ADR 003](docs/adr/003-size-is-advisory.md) · [#11](https://github.com/ansel-lin-global/campaign-audience-agent/pull/11) |
| One run, brief to final list | One wrong idea meant starting over, and the same brief proposed the same unwanted idea again | A refinement loop on LangGraph `interrupt()`: adjust one card, swap it for another, or accept; swapped-out ideas never return; nothing upstream re-runs | [ADR 004](docs/adr/004-conversational-refinement-loop.md) · [#12](https://github.com/ansel-lin-global/campaign-audience-agent/pull/12) |
| A curator re-scores marketer feedback; or an LLM judge from day one | Slow, and replaces the marketer's opinion; a judge nobody checked hides problems | Marketer feedback is the label as given. Each LLM judge runs in shadow mode, sees only what its labeller saw, and graduates on its own on Cohen's kappa | [ADR 005](docs/adr/005-feedback-as-golden-labels.md) · [#13](https://github.com/ansel-lin-global/campaign-audience-agent/pull/13) |

Each PR has a "Found while testing" section with the bugs the slice turned up, among
them a DuckDB connection shared across parallel branches, an adjusted card still
claiming its original sources, and an adjustment that changed nothing but was reported
as applied.

## How it works

```mermaid
flowchart LR
    brief[Brief] --> llm & behavior & history & sales_kit & review_notes
    llm & behavior & history & sales_kit & review_notes --> join["hypothesis_join<br/>fingerprint dedup"]
    join -- "Send, one per idea" --> evidence["evidence_branch<br/>negotiate with text-to-SQL"]
    evidence --> sizing["sizing<br/>matched → reachable, tier"]
    sizing --> present["present<br/>interrupt()"]
    present --> revise{revise}
    revise -- "adjust / want other" --> present
    revise -- "accept / cap" --> done((done))
```

- **Sources** (`sources.py`): an LLM brainstorm, on-site behavior, purchase history,
  the product's sales kit and market review notes. The last two read curated TOML files
  under `src/audience/knowledge/`.
- **Evidence** (`evidence.py`, `negotiator.py`): each idea is a task with the text-to-SQL
  agent, which may answer, ask a clarifying question, or return a breakdown.
- **Sizing** (`sizing.py`): a fixed query the agent owns, never LLM-written, over the
  member list the text-to-SQL agent returned.
- **Refinement** (`refine.py`, `graph.py`): `PlanSession.start(brief)`, then
  `send(reply)` until the plan is accepted or the revision cap is reached.
- **Eval** (`evaluation.py`): structural checks in code; rubric, instruction fidelity
  and faithfulness as shadow-mode judges.

## Quick start

Requires [uv](https://docs.astral.sh/uv/) and [just](https://github.com/casey/just).

```bash
uv sync
just demo      # one brief, then a scripted conversation: swap, adjust, accept
just check     # lint, format check, tests
just backtest  # the size-tier backtest behind ADR 003 (~10 s)
just eval      # the eval on a synthetic labelled set (ADR 005, ~3 s)
```

`just demo --brief "Win back router buyers in US and BR"` plans another brief.

The LLM defaults to a deterministic fake. A Gemini adapter is included
(`uv sync --extra gemini`, then `just demo --llm gemini` with the `google-genai` SDK's
usual credentials); it has not been run against the real API.

## Demo output

From `just demo` (synthetic data, seed 0). The plan pools ten ideas from five sources
into seven, shows five and keeps two in reserve. Ideas backed by more than one source
list them all; the second card shows what the agent negotiated with the text-to-SQL
agent, and why.

<!-- demo-excerpt -->
```text
Audience ideas: 7 after removing duplicates, 5 shown, 2 in reserve
  reachable  (matched)  tier by market
1       523  (    947)  DE healthy, JP healthy
                        Recent monitor browsers  [llm, behavior, sales_kit]
2       101  (    173)  DE healthy, JP small
                        High-value monitor owners ready to upgrade  [llm]
                        negotiated window = 365 (default look-back for a launch campaign)
                        negotiated term:high-value = 300 (store definition: an order of 300 or more)
3        24  (     54)  DE small, JP small
                        Added a monitor to cart  [behavior]
4       552  (    941)  DE healthy, JP healthy
                        Bought a laptop this year  [history, review_notes]
5       251  (    464)  DE healthy, JP healthy
                        Bought a keyboard this year  [history]
```

The marketer swaps out card 3; it is replaced from the reserve and will not come back:

<!-- demo-excerpt -->
```text
Marketer> want other card 3
Agent> Swapped out 'Added a monitor to cart' for 'Laptop owners who registered their device'.
```

Then narrows card 1. Only that card is re-negotiated and re-sized; the others keep their
numbers:

<!-- demo-excerpt -->
```text
Marketer> adjust card 1: 'only the last 30 days'
Agent> Adjusted 'Recent monitor browsers'.
  reachable  (matched)  tier by market
1       133  (    224)  DE healthy, JP healthy
                        Recent monitor browsers (only the last 30 days)  [llm, behavior, sales_kit]
                        adjusted by the marketer: 'only the last 30 days'
```

`tests/test_readme.py` checks that every excerpt above appears verbatim in a fresh run.

## Repository layout

```text
src/audience/
  synthetic.py     seeded members, orders and site events (DuckDB)
  llm.py           chat-model seam: deterministic fake, optional Gemini adapter
  fakes.py         the fake LLM's answers
  text_to_sql.py   text-to-SQL seam and the local mock agent
  brief.py         brief extraction
  hypothesis.py    ideas, fingerprint, join, required sources
  sources.py       the five hypothesis sources
  knowledge/       curated TOML read by the sources
  negotiator.py    answers the text-to-SQL agent's clarifying questions
  evidence.py      one idea's exchange with the text-to-SQL agent
  sizing.py        matched → reachable funnel and the size tier
  refine.py        cards and the marketer's replies
  graph.py         the LangGraph plan and PlanSession
  evaluation.py    labels, checks, judges, agreement
  demo.py          `just demo`
scripts/           backtest_size_tier.py, run_eval.py
tests/             unit and scenario tests; initial_design.py holds the replaced designs
docs/adr/          one decision record per change
```

## Deliberately left out

- **The front end.** The agent is driven from `PlanSession` and the CLI demo.
- **Identity, permissions and the final upload** of an accepted audience to the email
  tool. These sit outside the agent and depend on the systems around it.
- **A durable checkpointer and deployment.** The plan is kept in memory.
- **A real text-to-SQL service and real LLM runs.** The mock agent and the fake LLM keep
  every run reproducible; the Gemini adapter is included but unverified.
- **Production data and numbers.** Every number here comes from synthetic data, a
  test, the backtest or the eval script, and the ADRs say where. Cutoffs such as "50
  reachable members" are stated as assumptions.

## License

MIT
