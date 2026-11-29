# ADR 001: Generate audience ideas from five independent sources, joined deterministically

**Status:** Accepted

## Context
Audience ideas can come from very different evidence: an open brainstorm, on-site
behavior, purchase history, the product's sales kit, and takeaways from each market's
business review. The plan has to meet three requirements:

1. **Provenance.** A marketer should be able to tell a data-backed idea from a
   brainstorm.
2. **Per-source rules.** Some sources are mandatory in some situations: a launch must
   include the sales kit's target groups, a win-back must include purchase history.
3. **No duplicates.** Different sources often propose the same audience under
   different names.

The obvious approach, one LLM call that is told about every kind of evidence and asked
for a list, meets none of them: its output does not say where an idea came from, so
neither provenance nor a per-source rule can be checked, and nothing removes duplicates.

## Decision
1. **Five independent sources.** `llm`, `behavior`, `history`, `sales_kit` and
   `review_notes`. Each decides whether it applies to the brief, returns zero or more
   ideas, and tags every idea with its own name. (`src/audience/sources.py`)
2. **Static parallel branches, not a dynamic fan-out.** The five sources are fixed and
   each has different logic, so each is its own LangGraph node fed from `START`. A
   source that does not apply records `skipped` instead of being left out silently.
   (`src/audience/graph.py`)
3. **A deterministic join with no LLM.** Ideas are pooled in a fixed source order and
   de-duplicated by a fingerprint of `(action, sorted product lines, window bucket,
   qualifier)`. The first idea keeps its wording; later duplicates only add their
   source, so a merged idea shows every source that backed it.
   (`src/audience/hypothesis.py`)
4. **Required sources are checked after the join** (`REQUIRED_SOURCES`). A required
   source that produced nothing is reported as `missing_required`, not hidden.
5. **Curated material lives in TOML files** under `src/audience/knowledge/`, so it can
   be edited without touching code.
6. **No per-source cap on the number of ideas.** Sources return what they find (one or
   two each in this repo). Throughput is limited where it costs something: the evidence
   fan-out (ADR 002).

## Consequences
- Each source is unit-testable alone with the fake LLM.
- Provenance is visible to the marketer: an idea backed by `history` and `review_notes`
  reads differently from one only the brainstorm proposed.
- The window bucket (≤30 days, ≤180 days, longer) is a judgment call. It merges 90 and
  120 days, which is the point, but it also merges 31 and 180 days. If marketers ask
  for both a one-month and a six-month version of the same audience, the bucket is too
  coarse and should be revisited.
- The fingerprint ignores markets, because every idea in a plan is scoped to the
  brief's markets.

## Evidence
- `test_blended_call_cannot_meet_the_launch_rule`: a single blended call fails the
  launch rule even when it returns a sales-kit-style idea, because nothing records
  where the idea came from; the five-source design passes the same rule.
- `test_blended_call_returns_duplicates` and
  `test_join_collapses_duplicates_and_keeps_every_source`.
- `test_graph_runs_all_sources_in_parallel_and_joins`: all five run, at least one idea
  is merged across sources, and no two ideas share a fingerprint.
