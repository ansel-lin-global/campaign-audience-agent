# ADR 005: Marketer feedback is the label; each LLM judge graduates from shadow mode on its own

**Status:** Accepted

## Context
Plan quality needs a measurement, and two common shortcuts each fail in their own way:

1. **Curator re-scoring.** Having a curator (a developer or PM) re-judge each piece of
   marketer feedback before it becomes a label is slow, and it replaces the marketer's
   opinion with someone else's on the questions the marketer is best placed to answer
   ("is this a sensible audience for my campaign?").
2. **An LLM judge from day one.** Cheap, but without evidence that it agrees with
   people it only hides the problem.

## Decision
1. **The marketer's thumbs up/down is the label, as given.** Rules filter out obvious
   noise (notes like `test` or `asdf`); they never change a rating. Notes are kept as
   the rationale. (`to_label` in `src/audience/evaluation.py`)
2. **Marketers label what they can see.** `rubric` (is this a sensible audience for
   the brief?) and `instruction_fidelity` (did an adjustment do what was asked?).
   `faithfulness` (do the card's numbers and conditions match the evidence?) needs the
   evidence, which marketers do not see, so a curator labels it; marketer feedback
   cannot be filed under it.
3. **`structural` is code, not a judge:** reachable never exceeds matched, every
   negotiated condition has a basis, a card without evidence says why.
4. **A judge sees only what the labeller saw.** `rubric` gets the brief and the card as
   the marketer saw it (`MarketerView`: label, sources, sizes, tiers, conditions;
   no SQL, no targeting internals). `instruction_fidelity` gets the request and the
   card before and after. `faithfulness` gets the card and the evidence, because the
   curator reads both. A judge that sees more than the labeller makes agreement look
   better than it is.
5. **Shadow mode, per check.** Every judge runs next to the human labels. A check
   graduates (its judge's verdict is used) only with at least 30 labels and Cohen's
   kappa of at least 0.6; until then the human labels are the score. Each check
   graduates on its own: a good rubric judge says nothing about a fidelity judge.
6. **Kappa, not raw agreement.** When feedback is imbalanced (say, nine thumbs up in
   ten), a judge that always says "pass" scores high raw agreement while knowing
   nothing. Kappa corrects for chance. When both sides are constant it is undefined,
   reported as n/a rather than 0, and the check stays in shadow mode.

The thresholds (30 labels, kappa 0.6, a common reading of "substantial agreement")
are set in advance, not tuned on this data.

## Synthetic run
`just eval` runs plans for a grid of briefs. A simulated marketer labels cards by a
fixed rule (reachable in some market, and about the brief's product or backed by the
sales kit or purchase history) and adjustments by whether the audience changed, with
10% of labels flipped and 5% left as test noise. A simulated curator labels a small
faithfulness set. The judges are the deterministic fakes.

Synthetic labelled set: seed 0, 45 briefs, flip rate 10%, noise rate 5%.

structural (code): 250/250 cards pass

| check | labels | filtered as noise | raw agreement | kappa | status |
|---|---:|---:|---:|---:|---|
| rubric | 206 | 17 | 0.86 | 0.72 | graduated |
| instruction_fidelity | 25 | 2 | 1.00 | n/a | shadow |
| faithfulness | 12 | 0 | 1.00 | n/a | shadow |

How to read it:

- **rubric graduates.** Labels are fairly balanced (117 of 206 thumbs up). The fake
  judge only checks size, not relevance, and 10% of labels are flipped, so agreement is
  well short of perfect, but above the bar.
- **instruction_fidelity stays in shadow mode, and the run says why:** all 25 labels
  are thumbs up. Adjustments that would change nothing are refused before they reach
  a card (ADR 004), so every labelled adjustment changed the audience, and in this
  draw the 10% flip landed on none of them (about a 7% chance). The lenient judge passes
  everything, so agreement is perfect and meaningless; kappa is undefined. The check
  cannot graduate until the label set contains adjustments that went wrong.
- **faithfulness stays in shadow mode** on 12 curator labels, below the minimum.
- These numbers describe the mechanism on simulated labels. They say nothing about
  how a real judge performs on real feedback.

## Consequences
- Labels arrive as fast as marketers give feedback; the curator's time goes to the one
  check only a curator can label.
- The marketer's view is now a contract: anything added to the card must be added to
  `MarketerView`, or the judge stops seeing what the marketer sees.
- A graduated check needs re-checking: agreement can drift when the planner, the
  prompts or the model change. Re-run the shadow comparison on new labels before
  trusting an old graduation.

## Evidence
- `test_marketer_feedback_is_the_label_as_given`, `test_noise_is_filtered_not_rescored`
  and `test_curator_rescoring_overrides_the_marketer`.
- `test_rubric_input_holds_only_the_brief_and_the_card_view` and
  `test_fidelity_input_holds_the_request_and_both_views`: no SQL, fingerprint or
  targeting internals reach a judge.
- `test_a_constant_judge_with_high_raw_agreement_stays_in_shadow`,
  `test_kappa_is_undefined_when_both_sides_are_constant`,
  `test_too_few_labels_stays_in_shadow_even_with_perfect_agreement`,
  `test_a_good_judge_with_enough_labels_graduates`.
