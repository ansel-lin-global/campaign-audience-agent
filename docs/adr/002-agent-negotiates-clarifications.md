# ADR 002: The agent answers the text-to-SQL agent's clarifying questions itself

**Status:** Accepted

## Context
Every audience idea is sized by a separate text-to-SQL agent. A request is a task: the
agent may answer with a number, ask a clarifying question ("which date range?", "what
counts as high-value?"), or answer with a per-segment breakdown instead of one total.

The initial design forwarded clarifying questions to the marketer. Marketers usually
could not answer them (they are about data definitions, not the campaign), and a plan
with several ideas could stall on several questions at once.

Once the agent started answering for itself, two bugs showed up:

1. **A breakdown was summed into an audience size.** Asked about two product lines, the
   text-to-SQL agent replied with one count per line. Adding them double-counts members
   who bought both, so the audience looked larger than it was.
2. **Answering an undefined term overwrote settled values.** The text-to-SQL agent asks
   one question per round. Keeping only the latest round's answers dropped the window
   settled in the round before, so the conditions shown next to the number were
   incomplete.

## Decision
1. **The agent negotiates; the marketer sees outcomes.** One structured LLM call per
   clarification round (`src/audience/negotiator.py`) answers from the brief and the
   idea, with a short basis for each answer. It is a function inside the evidence step,
   not a graph node or a sub-agent: the text-to-SQL seam stays one call per idea.
2. **Code enforces what the LLM must not do.** Answers to questions not asked this
   round are dropped. An answer that adds a market outside the brief makes the
   negotiator give up. A question left unanswered makes it give up. Giving up cancels
   the open task and marks the idea `unretrieved` with the reason.
3. **Settled values never change** (`settle` in `src/audience/evidence.py`). A value
   settled in one round is reused, without another LLM call, when the same question
   comes back, including after a re-ask.
4. **A breakdown is never an audience size.** The agent re-asks once for one distinct
   total. A second breakdown marks the idea `unretrieved` (`breakdown_answer`).
5. **The card shows negotiated conditions, not the transcript.** Each condition carries
   its value and basis, so the number can be read with the assumptions behind it.
6. **One branch per idea with LangGraph `Send`,** capped by `max_concurrency`
   (default 5). A branch that raises is recorded as `error`; the run continues.
   Evidence comes back in idea order, regardless of which branch finished first.

## Consequences
- The marketer is never asked a data-definition question. The cost is that the agent
  can choose a definition the marketer would not have chosen; showing each condition
  with its basis is the mitigation, and the marketer can adjust the idea (#5).
- `unretrieved` is a normal outcome, not a failure: the card says why there is no number
  instead of showing a wrong one.
- `max_concurrency` caps every node in the graph, not only the evidence fan-out. With
  five sources and a cap of five, the effect on the source step is nil; a lower cap
  would also slow down the sources.

## Found while testing
- **A shared DuckDB connection is not thread-safe.** Running the demo after adding the
  fan-out showed two ideas as `error` (`'NoneType' object is not subscriptable`). The
  unit tests passed because each called the agent from one thread, and the error was
  correctly contained to its branch, so nothing crashed. The parallel branches shared
  one connection, which serves one call at a time. Fix: one cursor per request.
  `test_parallel_branches_can_share_one_agent` runs the full plan five times and fails
  without the fix.

## Evidence
- `test_breakdown_is_reasked_as_one_distinct_total`: the initial sum is larger than the
  distinct total on the same data.
- `test_breakdown_twice_is_unretrieved_never_summed`
- `test_answering_an_undefined_term_keeps_the_settled_window` and
  `test_initial_settle_drops_the_window`
- `test_negotiator_never_adds_a_market_outside_the_brief`,
  `test_negotiator_drops_answers_to_questions_not_asked_this_round`
- `test_fan_out_respects_the_concurrency_cap`; measured peak concurrency equals the cap
  for caps of 1, 2 and 5.
