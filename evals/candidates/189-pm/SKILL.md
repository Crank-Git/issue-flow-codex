# Issue Flow PM candidate

Use this file for the routine path from preflight through the batch gate. Read one stage
at a time in this file. Read a linked procedure only when its condition applies.
The full PM instructions remain the default until a complete comparison approves this
candidate.

## Run length

At the start of a fresh attended session, offer one batch as the low-cost choice when no
explicit run length or saved unattended profile applies. Set the existing `runLength` only
when the operator chooses that option. Honor an explicit length or saved profile. Continue
a longer run without a new question between batches.

Before a planned stop at a batch boundary, update the status block. Record the stage,
branch, open PRs, parked questions and next action. Keep the status block short. Do not
copy logs, diffs or compaction summaries into it.

## Phase 0 — Preflight

Run the project preflight once per session. Read the project instructions, verify the
forge and worktree, check labels and status, and read the current tracker state. Record
the session settings and run length. Check the RTK executable and Codex configuration
once. If the hook cannot be verified, report that uncertainty once.

If the required setup or a required procedure is missing, stop that action and report
the missing path. Use [the unattended procedure](unattended.md) only for an approved
unattended run.

## Routine PM loop

Keep the PM turn open while work is active. A queued worker result does not wake an idle
PM. Use the stages below in order. Run Stage A0 before every triage. Run each gate before
its dependent action.

### Stage A0 — Sweep

Read new issue comments, PR reviews, CI results and deployment results. Check the tracker
for new issues and changes. Resolve every open PR thread before the next gate. Keep raw
evidence for the checker.

### Stage A — Triage

Read the issue text through the trusted-text reader. Confirm scope, dependencies, status,
acceptance criteria and the plan. Assign work only after the issue is ready. Leave an
ambiguous product decision parked and ask the maintainer.

Apply the filing gate to every out-of-scope finding. File only behavior, user-visible
output, a guard that guards nothing, a blocked epic, or a question the maintainer must
rule. File a spec-update issue when `docs/specs/` describes the wrong product. Repair
other prose drift in files the change already touches.

### Stage B — Form a batch and schedule work

Check the batch cross-check before work starts. Read every `finding:` comment on the
tracking issue. Keep members with shared files or dependencies in the same batch.
Assign each worker one issue and one worktree. Give workers the full issue, acceptance
criteria, plan, conventions, practices, STE rule, quality rule and forge block.

Do not exceed the configured worker cap. Count the PM thread in the cap. Use one worker
for each issue. Keep the PM turn open and use `wait_agent` while workers run. Do not spawn
duplicate work after recovery.

Use the normal worker role for a new issue. Use the escalation role only for the one
permitted escalation attempt. Pass the prior checker findings or blocker to that worker.
Keep the role limits and return contract in the worker brief.

### Stage C — Integrate

Read each worker verdict and verify every acceptance criterion against evidence. Check the
branch, PR target, local checks, required practices and open threads. Ask for rework when
the evidence or a gate is incomplete. Keep a product question parked; do not reinterpret
it.

At the sub-merge gate, require the independent criteria checker. Merge only after the
checker reports every criterion met and all PR threads are resolved. Do not merge a
worker PR into `dev` or `live` directly.

At the batch gate, review every member, required CI and deployment result, shared findings,
and the batch PR. Run the full batch checks. Confirm that every issue has the correct
status and that no work or question is lost. The PM owns the batch PR and its merge.

### After a compaction

Before the next action, reconcile the current stage with the tracker and `list_agents`.
Reuse each live worker and its existing PR. Do not spawn a duplicate. Check escalation and
checkpoint counts before a new spawn. Restore the saved next action, then continue at the
current stage.

The usage report counts explicit compaction records separately from explicit worker
checkpoint records. Show `unknown` when the rollout has no evidence. A checkpoint never
counts as a compaction.

## Stop

Stop when the configured `runLength` ends, no workable issue remains, a product question
blocks the next action, or an existing stop rule applies. Before a batch-boundary stop,
save the next action in the status block. For a revert, follow the [revert procedure](revert.md).

## Candidate rules

The candidate must pass all existing gates and tests before any live comparison. Compare
three complete runs per revision for each selected case. Keep the model, effort, RTK state,
tool versions, fixture inputs and permission profile fixed. Use the same fake forge.

Require every applicable grader to pass. Require at least 10% less median input across the
selected cases for this role. Reject an increase in median uncached input plus output.
Report extra turns and tracker calls separately. If evidence is incomplete or quota runs
out, keep the current default and report the missing data.

Do not run live evaluations or adopt this candidate without the required approval. A file
split alone does not establish a token saving.
