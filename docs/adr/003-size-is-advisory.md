# ADR 003: Audience size is an advisory label; "too small" is a count of reachable members

**Status:** Accepted

## Context
Every idea needs a size, and the marketer needs to know when a size is a problem. Two
things make this harder than a single threshold:

1. **Small is often the point.** A niche launch or a cart-abandonment reminder is
   supposed to be small. A hard size gate that discards such ideas and replans throws
   away what the marketer wanted and spends a replan looking for something broader.
2. **Raw matches are the wrong denominator.** They include members the channel cannot
   reach (opted out, blocked). An audience can look healthy on raw matches and still
   have almost nobody to send to.

A natural way to label size is a share of the market's reachable base, with per-market
overrides. The backtest below tests that against what "too small" is meant to capture.

## Decision
1. **Two-step funnel.** Matched members first, then members reachable on the channel
   (email: opted in and not blocked), per market. (`src/audience/sizing.py`)
2. **Advisory, never a gate.** Every idea stays in the plan with a tier per market:
   `small`, `healthy` or `large`. Nothing is removed and nothing triggers a replan;
   deciding what is too small is left to the marketer, who can see the number.
3. **`small` is a count: fewer than 50 reachable members.** The question behind
   `small` is "can a send to this list be read?", which depends on how many people
   receive it, not on what share of the market they are.
4. **`large` is a share: more than 50% of the market's reachable base.** The question
   behind `large` is "is this still targeting?", which is relative by nature.
5. **Per-market overrides** (`MARKET_OVERRIDES`) for both values; none are set.
6. **The sizing query is owned by the agent,** a fixed query wrapped around the member
   list the text-to-SQL agent returned, never written by an LLM.

## Backtest
`just backtest` runs the full plan for every product line × campaign type × single
market on three synthetic seeds and sizes every retrieved idea. The criterion is an
assumption, not a measured value: a list with fewer than 50 reachable members is too
small to read.

Criterion: fewer than 50 reachable members. Seeds [0, 1, 2], 20,000 members.

| market | mean reachable base | sized ideas | below criterion |
|---|---:|---:|---:|
| US | 3,608 | 255 | 62 |
| DE | 2,672 | 255 | 66 |
| JP | 1,696 | 285 | 131 |
| TW | 1,160 | 285 | 136 |
| BR | 1,432 | 240 | 97 |

F1 of `share of reachable base < cutoff` against the criterion:

| cutoff | US | DE | JP | TW | BR | all |
|---|---:|---:|---:|---:|---:|---:|
| 0.5% | 0.39 | 0.48 | 0.24 | 0.25 | 0.31 | 0.31 |
| 1.0% | 0.94 | 0.86 | 0.58 | 0.56 | 0.68 | 0.69 |
| 2.0% | 0.94 | 0.99 | 0.93 | 0.67 | 0.84 | 0.86 |
| 3.0% | 0.85 | 0.85 | 0.99 | 0.77 | 0.93 | 0.89 |
| 4.0% | 0.76 | 0.80 | 0.94 | 0.90 | 0.98 | 0.89 |
| 5.0% | 0.70 | 0.76 | 0.90 | 0.92 | 0.93 | 0.86 |

A hard gate (raw share of all members in the market outside 1%-75%) would discard 266 of 1320 sized ideas.
At a 1% cutoff, raw vs reachable denominators: 266 vs 262 ideas labelled small; 16 ideas get a different label.
Largest reachable share of any idea: 23.4%

How to read it:

- **No single share cutoff fits every market.** The best overall cutoff (3% or 4%)
  still scores 0.76–0.85 in US, because the same share means three times as many
  people in US as in TW.
- **Each market's best cutoff is close to 50 ÷ its reachable base** (US 1.4%, DE 1.9%,
  JP 2.9%, TW 4.3%, BR 3.5%). A share cutoff with per-market overrides is a count in
  disguise, which has to be re-tuned whenever a market's base grows. Using the count
  directly removes that maintenance.
- This is not proof that 50 is the right number; the count rule matches the criterion
  by construction. What the backtest shows is that a share rule cannot stand in for a
  count rule across markets of different size.
- **A hard gate** (raw share outside 1%–75%, illustrative values) would discard about
  a fifth of the sized ideas.

## Consequences
- The marketer sees every idea with its reachable count and tier per market, and
  decides; no replan is spent on a size rule.
- 50 is an assumption. It should be set from the channel's real response rates (how
  many recipients are needed to read a result) before it is trusted.
- **What the synthetic data cannot show:** opt-in is drawn independently of behavior,
  so raw and reachable denominators disagree on very few ideas here. The mechanism is
  covered by a unit test (`test_tier_uses_reachable_numerator_and_denominator`: an
  audience of opted-out members is `small` although its raw share is healthy); its size
  on real data is not measured.
- **`large` is untested on data:** no synthetic idea reaches even a quarter of its
  market's reachable base. 50% is a judgment call.

## Evidence
- `test_a_hard_gate_discards_a_small_valid_audience` and
  `test_small_audiences_stay_in_the_plan_with_a_label`.
- `test_small_is_a_count_not_a_share`, `test_reachable_is_opted_in_and_not_blocked`.
