# ADR 004: A conversational refinement loop replaces the single run

**Status:** Accepted

## Context
The initial design ran once, from brief to final list. If one idea was wrong the
marketer's only option was to run the plan again, which threw away the ideas that were
right and, with the same brief, proposed the same ideas again, including the one they
did not want.

## Decision
1. **Pause for the marketer with LangGraph `interrupt()`.** After sizing, a `present`
   node pauses the graph; the marketer's reply resumes it (`Command(resume=...)`). A
   checkpointer keeps the plan between replies, so a reply re-runs nothing upstream:
   no source, LLM or text-to-SQL call is repeated. (`src/audience/graph.py`)
2. **Three replies** (`src/audience/refine.py`):
   - **adjust** one card with an instruction: one structured LLM call rewrites that
     card's targeting ("change only what the request says"), then only that card is
     re-negotiated and re-sized. Every other card keeps its evidence and sizing as is.
   - **want other**: the card is swapped for the next sized idea in reserve. The first
     screen shows up to five cards; the rest of the joined ideas, already sized, wait
     in reserve. With an empty reserve the card is removed and the agent says so.
   - **accept** ends the plan.
3. **A swapped-out idea never comes back in the same plan.** Its fingerprint goes into
   `excluded`. The reserve is filtered by it, and an adjustment that would turn a card
   into an excluded idea (or into another card already on the board) is refused with a
   message.
4. **A revision cap** (`MAX_REVISIONS = 5`). The loop ends with a message saying the
   limit was reached and the plan stands as shown.
5. **Every adjustment is recorded on its card** (request, targeting before and after).
   The card keeps the sources the idea started from and shows that the marketer
   adjusted it. The same record is what the eval in #6 needs to judge whether an
   adjustment did what was asked.

## Consequences
- Refinement is cheap: an adjustment costs one LLM call plus one evidence exchange,
  not a full plan.
- The reserve is fixed at the first join. "Want other" does not ask the sources for
  new ideas, so a plan can run out; the agent says so instead of inventing one.
  Generating more on demand is a possible next step.
- A marketer can swap out the only idea from a required source (for example the sales
  kit's idea in a launch). That is their call; the requirement is checked when ideas
  are proposed, not enforced on the marketer.
- `PlanSession` uses an in-memory checkpointer. A real deployment needs a durable one
  keyed by the user's session, so a plan survives a restart.

## Found while testing
- **An adjusted card kept claiming its original sources.** In the demo, "Recent monitor
  browsers" was adjusted to the last 30 days and still showed `[llm, behavior,
  sales_kit]`, although none of them proposed a 30-day audience. The card now also
  shows "adjusted by the marketer" with the request.
- **The checkpointer read back unregistered types.** Resuming a plan logged a LangGraph
  warning for every pydantic model in the state ("will be blocked in a future
  version"). It went to the log, so tests passed. The types are now registered
  explicitly (`_CHECKPOINT_TYPES`), the demo runs with `LANGGRAPH_STRICT_MSGPACK=true`,
  and `test_checkpointed_types_are_registered` fails without the fix.

## Evidence
- `test_swapped_out_ideas_never_reappear_in_the_same_plan` (three swaps in a row, cards
  and reserve both checked) and `test_initial_design_brings_a_swapped_out_idea_back`.
- `test_adjust_changes_only_the_targeted_card`: the other cards are equal before and
  after, evidence and sizing included.
- `test_adjust_into_a_swapped_out_idea_is_refused`,
  `test_want_other_with_an_empty_reserve_removes_the_card_and_says_so`,
  `test_revision_cap_ends_the_loop_with_a_message`.
- `test_resuming_does_not_rerun_sources_or_evidence`: no extra LLM or text-to-SQL calls
  after a swap and an accept.
