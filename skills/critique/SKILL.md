---
name: critique
description: Use when the user asks what you think of an idea, plan or piece of work, whether something is worth doing, or asks for a council or other models' opinions; also on your own at a hard-to-reverse architecture or process fork. Judge it; do not execute it.
---

# Critique

The user asked for judgment, not work. Wait until they ask for action before
implementing.

Pick the mode first:

- **[Council](#council)**: the default for a non-trivial plan or idea. An
  orchestrator may convene it unasked at a hard-to-reverse architecture or
  process fork, since it only reads; genuine owner trade-offs still go to the
  owner.
- **[Solo](#solo-critique)**: a quick or trivial check, a delegated agent (it
  launches nobody), or fewer than two models available (say so).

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

## Council

Several models judge the same question. Resolve the seats with
`<this skill's directory>/scripts/role architect --panel` (three by default;
`--pair` for an explicit two-seat check; `--exclude-family` when a provider is
down). A `degraded` answer still makes a council: name the missing seat.

1. **Round 1, blind, in parallel.** Each seat is read-only and flat (`0` child
   subagents, `depth <= 1`) and gets only the question, settled decisions, open
   questions and repository path: never your own preference, a scout summary or
   another seat's output. It verifies claims first-hand in batched whole-file
   reads, cites primary sources (`file:line`, command output, official docs),
   and answers in four sections: `Diagnosis`, `Ranked proposals`,
   `What NOT to do`, `Least sure`.
2. **Check facts before arguing.** Settle the cheap checkable claims yourself in
   `<= 3` direct reads or commands, including claims every seat shares:
   agreement is not evidence.
3. **Round 2 only for a crux**: a surviving disagreement that could change the
   recommendation, the core mechanism or the execution order. Skip it when the
   seats converge, the facts settled the split, or what is left is the owner's
   preference. Run it once; two rounds are the hard cap.

   Send one digest to each seat's existing thread (`t3_thread_send`, or the
   harness's resume): `<= 40` lines, each crux with the strongest argument per
   side and your checked facts, which seats may dispute. Leave out model names,
   vote counts, full essays and your own preference. Include verbatim:

   ```text
   Change your mind only on primary evidence you verified yourself or a flaw you can name; say which. Otherwise keep your position.
   Don't split the difference. A hybrid must be simpler than both parents, or fix a verified defect in each; state its added cost.
   ```

4. **Synthesize** one ranked plan: the recommendation, what converged, what stays
   disputed and on what evidence, blind spots or bugs found, and the decisions
   only the owner can make. Where you broke a split the seats left open, tell the
   user so and why. Act only once the user confirms.
