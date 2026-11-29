# ADR 001: Generate audience ideas from five independent sources, joined deterministically

**Status:** Accepted

## Context
The initial design produced every audience idea in one blended LLM call: the prompt
listed all the kinds of evidence (site behavior, purchase history, the product's sales
kit, business review notes) and asked for a list of audiences.

That broke in three ways:

1. **No provenance.** The output did not say which kind of evidence an idea came from,
   so a marketer could not tell a data-backed idea from a brainstorm.
2. **Rules could not be enforced.** Product owners wanted some sources to be mandatory
   in some situations (a launch must include the sales kit's target groups; a win-back
   must include purchase history). With one blended call there is nothing to check
   such a rule against.
3. **Duplicates.** The same audience came back under two names, and nothing removed it.

## Decision
1. **Five independent sources.** `llm` (open brainstorm), `behavior` (on-site signals),
   `history` (purchase history and complementary product lines), `sales_kit` and
   `review_notes` (curated knowledge files). Each decides whether it applies to the
   brief, returns zero or more ideas, and tags every idea with its own name.
   (`src/audience/sources.py`)
2. **Static parallel branches, not a dynamic fan-out.** The five sources are fixed and
   each has different logic, so each is its own LangGraph node fed from `START`. A
   source that does not apply records `skipped` instead of being left out silently.
   (`src/audience/graph.py`)
3. **A deterministic join with no LLM.** Ideas are pooled in a fixed source order and
   de-duplicated by a fingerprint of `(action, sorted product lines, window bucket)`.
   The first idea keeps its wording; later duplicates only add their source, so a
   merged idea shows every source that backed it. (`src/audience/hypothesis.py`)
4. **Required sources are checked after the join** (`REQUIRED_SOURCES`). A required
   source that produced nothing is reported as `missing_required`, not hidden.
5. **Curated material lives in TOML files** under `src/audience/knowledge/`, so it can
   be edited without touching code.
6. **No per-source cap on the number of ideas.** Sources return what they find (one or
   two each in this repo). Throughput is limited where it costs something: the evidence
   fan-out (#3).

## Consequences
- Each source is unit-testable alone with the fake LLM; the graph test checks that all
  five run and that at least one idea is merged across sources.
- Provenance is visible to the marketer: an idea backed by `history` and `review_notes`
  reads differently from one only the brainstorm proposed.
- The window bucket (≤30 days, ≤180 days, longer) is a judgment call. It merges 90 and
  120 days, which is the point, but it also merges 31 and 180 days. If marketers start
  asking for both a one-month and a six-month version of the same audience, the bucket
  is too coarse and should be revisited.
- The fingerprint ignores markets, because every idea in a plan is scoped to the
  brief's markets.

## Evidence
- `tests/initial_design.py` reproduces the blended call.
- `test_initial_design_cannot_meet_the_launch_rule`: the blended output fails the
  launch rule even when it contains a sales-kit-style idea, because nothing records
  where the idea came from. The current design passes the same rule.
- `test_initial_design_returns_duplicates` vs `test_join_collapses_duplicates_and_keeps_every_source`.
