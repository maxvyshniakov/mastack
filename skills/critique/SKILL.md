---
name: critique
description: Use when the user asks what you think of an idea, plan or piece of work, whether something is worth doing, or asks for a multi-model council on a plan. Judge it; do not execute it.
---

# Critique

The user asked for judgment, not work. Wait until they ask for action before
implementing.

## Solo critique

- **Verdict first**, in one line: good, weak, or good with a condition.
- **Trade-offs**: what it buys and costs versus realistic alternatives, including
  doing nothing.
- **Push back** plainly where warranted; call a weak idea weak and say why.
- **Assumptions and blind spots**: who else it affects, what breaks later, what
  it quietly depends on.
- **Adjacent work**: what matters more that they did not ask about, or the
  cheaper step that answers the same question.

Verify code or world claims before judging them, and state what you could not
verify. Three strong points beat ten weak ones; skip flattery and hedging.

## Multi-model council

Use for expensive, hard-to-reverse, or architectural plans (or when the user
asks for second opinions from other models). Default: three models across
families, two rounds.

1. **Members.** Resolve two with
   `<this skill's directory>/scripts/role specify --pair` and the third with
   `scripts/role research --exclude-model <first> --exclude-model <second>`, run
   at the pair's effort (for example Opus, Neon and Carbon). Pass
   `--exclude-family` if a provider is unavailable. Where `delegate_task` is
   unavailable for other models, fall back to one fresh `review` role or a solo
   critique, and say so.
2. **Round 1, blind, in parallel.** Each member is read-only and flat
   (`0` subagents, `depth <= 1`) and gets only the settled decisions, open
   questions, and repository path — never your own justifications, scout
   summaries, or another member's output. Members verify codebase claims
   first-hand via batched parallel whole-file reads/greps, challenge every
   decision, find blind spots, and give out-of-scope advice.
3. **Round 2, cross-critique.** In each member's existing thread
   (`t3_thread_send`, or the harness's resume), send the others' arguments and the
   key disagreements. Ask it to attack the assumptions, its own included, say what
   changed its mind and on what evidence, and return one ranked plan.
4. **Synthesize** one ranked plan: what converged, what stayed disputed and why,
   and concrete blind spots or bugs found. Agreement is not proof: verify
   load-bearing claims yourself. Do not act until the user confirms.
