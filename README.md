# Campaign Audience Agent

An AI agent that turns a marketer's free-text campaign brief into sized, sendable
audience ideas, and refines them with the marketer until they accept.

> "Launch our new monitor in DE and JP"
>
> → seven candidate audiences from five independent sources, each sized against the
> members email can actually reach, with the assumptions behind every number shown,
> then adjusted, swapped or accepted in conversation.

Built with **LangGraph**, **pydantic** structured output, **DuckDB** and **Gemini**
(optional). It runs end to end on a laptop: synthetic data, a local text-to-SQL agent
and a deterministic fake LLM, so every run is reproducible and needs no cloud
credentials.

## Highlights

- **Multi-source idea generation.** Five hypothesis sources (LLM brainstorm, on-site
  behavior, purchase history, product sales kit, market review notes) run as parallel
  LangGraph branches. A deterministic join removes duplicates by a targeting fingerprint
  and keeps every source that backed an idea, so provenance is visible and rules like
  "a launch must include the sales kit" can be enforced.
- **Agent-to-agent negotiation.** Each idea is sized by a separate text-to-SQL agent
  that may ask clarifying questions ("which date range?", "what counts as
  high-value?"). The agent answers them itself, one structured LLM call per round,
  while code enforces the guardrails: never add a market outside the brief, never
  change a settled value, never sum a per-segment breakdown into an audience size,
  give up cleanly when the brief has no answer.
- **Map-reduce with failure isolation.** One `Send` branch per idea, a concurrency cap,
  and results returned in a stable order; a failing branch is marked, not fatal.
- **Reachability-aware sizing.** Matched members, then members the channel can reach
  (opted in, not blocked), per market, through a fixed query the agent owns rather
  than LLM-written SQL. Size is an advisory label, never a gate; a backtest across
  markets of different size decided how "too small" is measured.
- **Human in the loop.** The graph pauses with `interrupt()` and resumes on the
  marketer's reply: adjust one card, swap it for another idea, or accept. A
  checkpointer keeps the plan, so a reply re-runs nothing upstream, and an idea the
  marketer swapped out never comes back.
- **Evaluation built for trust.** Marketer feedback is the label. LLM judges run in
  shadow mode, see only what the labeller saw, and each graduates on its own when its
  Cohen's kappa against human labels clears the bar.

## Architecture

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

| Stage | Module | What it does |
|---|---|---|
| Brief | `brief.py` | Extracts markets, product line and campaign type (structured output) |
| Sources | `sources.py`, `knowledge/` | Five independent generators; curated knowledge lives in TOML, editable without code |
| Join | `hypothesis.py` | Fingerprint dedup, merged provenance, required-source check |
| Evidence | `evidence.py`, `negotiator.py`, `text_to_sql.py` | Multi-turn task with the text-to-SQL agent; negotiated conditions with their basis |
| Sizing | `sizing.py` | Matched → reachable funnel per market; `small` / `healthy` / `large` |
| Refinement | `refine.py`, `graph.py` | `PlanSession.start(brief)`, then `send(reply)` until accepted or capped |
| Eval | `evaluation.py` | Structural checks in code; rubric, instruction fidelity and faithfulness judges |

## Quick start

Requires [uv](https://docs.astral.sh/uv/) and [just](https://github.com/casey/just).

```bash
uv sync
just demo      # plan one brief, then a scripted conversation: swap, adjust, accept
just check     # lint, format check, tests
just backtest  # size-tier backtest (~10 s)
just eval      # eval on a synthetic labelled set (~3 s)
```

Try another brief: `just demo --brief "Win back router buyers in US and BR"`.

The LLM defaults to a deterministic fake. To use Gemini: `uv sync --extra gemini`, set
the `google-genai` SDK's usual credentials, then `just demo --llm gemini` (the adapter
has not been run against the live API).

## Demo

From `just demo` (synthetic data, seed 0). Ten ideas from five sources pool into seven;
five are shown and two wait in reserve. Card 2 shows what the agent negotiated with the
text-to-SQL agent, and why.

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

Then narrows card 1. Only that card is re-negotiated and re-sized:

<!-- demo-excerpt -->
```text
Marketer> adjust card 1: 'only the last 30 days'
Agent> Adjusted 'Recent monitor browsers'.
  reachable  (matched)  tier by market
1       133  (    224)  DE healthy, JP healthy
                        Recent monitor browsers (only the last 30 days)  [llm, behavior, sales_kit]
                        adjusted by the marketer: 'only the last 30 days'
```

## Design decisions

Each decision has a record in [`docs/adr/`](docs/adr/) with its reasoning, trade-offs
and the evidence behind it.

- [Five independent sources, joined deterministically](docs/adr/001-five-independent-hypothesis-sources.md):
  provenance and per-source rules need sources that are separate, not one blended call.
- [The agent answers clarifying questions itself](docs/adr/002-agent-negotiates-clarifications.md):
  marketers think in campaigns, not data definitions; they see the outcome as
  conditions with a basis, not the transcript.
- [Size is an advisory label; "too small" is a count](docs/adr/003-size-is-advisory.md):
  whether a send can be read depends on how many people get it, and a backtest shows a
  single share cutoff cannot capture that across markets of different size.
- [A conversational refinement loop](docs/adr/004-conversational-refinement-loop.md):
  one wrong idea should cost one adjustment, not a new plan.
- [Feedback as golden labels, judges in shadow mode](docs/adr/005-feedback-as-golden-labels.md):
  an LLM judge is used only once it measurably agrees with people, check by check, on
  chance-corrected agreement.

## Engineering

- **Reproducible by construction.** Seeded synthetic data, a mock text-to-SQL agent and
  a fake LLM behind the same interfaces as the real ones; the demo, backtest and eval
  print identical output on every run.
- **Tested at three levels.** Unit tests per module, scenario tests over the full graph
  (concurrency, resume, failure isolation), and regression tests for each failure mode
  the design guards against. `tests/test_readme.py` checks that the demo output quoted
  above matches a fresh run.
- **CI** runs lint, format check, the test suite, the demo (with strict checkpoint
  deserialization) and the eval on every push.

## Project layout

```text
src/audience/      the agent (modules listed in the table above), plus
                   synthetic.py (data), llm.py (Gemini adapter and fake), demo.py
scripts/           backtest_size_tier.py, run_eval.py
tests/             unit, scenario and regression tests
docs/adr/          design decision records
```

## Scope

Not included: a front end, identity and permissions, uploading the accepted audience to
an email tool, a durable checkpointer, and deployment. Every number in this repository
comes from synthetic data, and thresholds such as "50 reachable members" are stated as
assumptions in the ADRs.

## License

MIT
