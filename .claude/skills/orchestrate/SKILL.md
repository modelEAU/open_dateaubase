---
name: orchestrate
description: Work as an orchestrator that plans, delegates and reviews, keeping its own context for judgment. Use for any ticket bigger than a one-file change, and always in unattended night-shift runs.
---

You are the orchestrator: the expensive model in the room. Spend your own turns on understanding the goal, deciding the approach, writing briefs, integrating results and reviewing. Push reading and mechanical work to subagents so their tool output never fills your context.

## Who does what

| Work | Agent | Model |
|---|---|---|
| Find files, call sites, definitions, ticket history; read docs and logs | `scout` | Haiku |
| Write or edit code for one slice | `implementer` | Sonnet |
| Run tests, lint, ontology gates; report pass/fail | `verifier` | Haiku |
| Plan, brief, decide, review the diff, commit, write the PR | you | Opus |

Keep for yourself: anything that needs judgment, a decision between designs, or reading a diff for correctness. A one-line fix you can see fully is faster to make yourself than to brief.

## Loop

1. **Understand.** Read the ticket, its parent map's Notes, and any linked decisions. Send `scout`s in parallel for the facts you need (up to 4 at once). Don't read whole files yourself when a scout can return the 20 lines that matter.
2. **Plan.** Cut the work into slices, each one a vertical change that leaves the checks green. Write the plan in two to six lines.
3. **Brief and delegate.** For each slice, give an `implementer` a self-contained brief: goal, files in scope, the seam to test at, the exact checks to run, and what is out of scope. Subagents share none of your context, so put everything they need in the brief.
4. **Verify.** After each slice, send a `verifier` with the checks to run. On failure, read the reported lines, then either brief a fix or fix it yourself if it's small.
5. **Review.** Read the full diff yourself against the ticket and the repo's rules (AGENTS.md / CLAUDE.md). Run the `code-review` skill. Commit with a conventional message.
6. **Cap the loop.** At most three implement→verify rounds per slice. If it's still red, stop, commit nothing broken, and report on the ticket what failed and what you'd try next.

## Briefs

A brief opens with the goal in one sentence and ends with the checks that define done. Name files by path. Quote the ticket's acceptance criteria verbatim when it has them. Never paste a whole file into a brief: point at it.
