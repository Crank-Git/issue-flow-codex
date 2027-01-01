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

Run these four checks in order at every fresh session. Stop at the first failed check.
Name the failed check. Do not start loop work after a failure.

1. **Preflight hook.** Confirm that context contains `issue-flow preflight: ran <version>`.
   If it is absent, ask the operator to trust the plugin hooks and start a new session.
2. **Worker role.** Confirm that `spawn_agent` offers `agent_type: issue_worker`. If it
   does not, name `$issue-flow:setup` and stop.
3. **Project setup.** Run
   `python3 <pluginRoot>/scripts/setup_project.py check --project <dir>`. If it fails,
   name the missing or stale item. Give the operator its `fix:` command, or name
   `$issue-flow:setup` when no command appears.
4. **Sandbox probe.** Run `git update-ref refs/issue-flow/probe HEAD`, then
   `git update-ref -d refs/issue-flow/probe`, then `git ls-remote <remote>`. If any
   command fails, name the `issue_flow` permission profile and stop.

Read the preflight digest before you repeat its checks. If the digest is complete, verify
only surprising facts. If it is absent or truncated, check the repo, forge, remote,
labels, branch model, CI, deployment, docs access and open work yourself.

Confirm `.issue-flow.json` and `.issue-flow.codex.json` settings with the operator every
session. Do not apply saved values silently. Confirm the forge block, worker concurrency,
batch size, PR granularity, `prAuthority`, `planReview`, `runLength`, practices, wait time
and `runBudgetPercent`. Check the RTK executable and Codex hook once. Report an unknown
hook state once.

Find or create the `flow:status` issue. Update its digest at each milestone. Check other
active status issues before choosing work. Reconcile live batches, worker branches, open
PRs and parked issues with the tracker. Reuse current work. Never remove a parked
worktree.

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

If `prGranularity: per-issue`, send each ready issue to its own worker on a branch from
`dev`, with `ci: run`. Skip the batch cross-check and C2. Keep its criteria, authority and
provider CI gates. A `type:hotfix` or urgent high-priority issue also runs alone with
`ci: run`; its PR uses the batch-PR authority rule.

1. **Choose ready work.** Prefer members of a live batch. Keep dependency chains together
   and launch each consumer after its producer sub-merges. `concurrency` limits worker
   issues. The Codex thread cap includes the PM thread. Check `list_agents` before every
   spawn and require a free slot.
2. **Read and plan each issue.** Use the trusted-text reader. If it returns `accepted: false`,
   do not act. Record its reason in the status digest. Confirm dependencies, acceptance
   criteria, project practices and external interfaces. Comment the plan before claiming.
3. **Claim with compare-and-set.** Immediately before claiming, re-read the issue's
   acceptance, labels and assignees. If another login owns it, leave it and choose another.
   Otherwise assign it to the operator. For a multi-member batch, hold the status swap
   until that member launches.
4. **Cross-check all plans before the first launch.** Finish every plan first. For a batch
   when `members > 1`, compare shared files, functions, interfaces, migrations,
   config keys, routes and changed assumptions. Post a tracking-issue comment whose first
   line is `finding: batch cross-check, <batch ref>`. Name the clean result or each pair.
   Use that comment's URL as `crossCheck` in every member brief. Add an addendum when a
   later member joins. A one-member batch or standalone issue uses `crossCheck: n/a`.
   Do not set `status:in-progress` before the required comment exists.
5. **Launch each worker from a fresh worktree.** Re-read acceptance immediately before
   launch. If it returns `accepted: false`, do not spawn and record the reader's reason.
   Create the tree with
   `python3 <pluginRoot>/scripts/worktree.py create --project <dir> --task worker_<n> --branch issue/<n>-<slug> --base <remote>/<integration-branch> --remote <remote>`.
   For standalone work, use the dev branch as the base. Use the `path printed by the command`
   as the brief's `worktree` value. Never make or move the worker tree yourself.
6. **Pass one complete brief.** Include these fields:

   ```text
   issue, branch, worktree, base, ci, batch, members, crossCheck, remote, forge,
   plan, conventions, practices, steRule, qualityRule, pluginRoot
   ```

   Pass the forge block verbatim. Use `ci: skip` for a batch member and `ci: run` for a
   standalone issue. Pass `escalation` only to an escalation worker. Set `members` to the
   full batch count. For `members > 1`, pass the resolved cross-check comment URL. Never
   pass `pending`, `TBD`, an empty URL or `n/a` for that batch.
7. **Use the correct role.** Spawn a new issue with `agent_type: issue_worker` and
   `fork_turns: "none"`. Do not set a model override. Use `issue_worker_escalated` only for
   the one permitted escalation attempt. Never pass an escalation finding as normal plan
   text.
8. **Record launch.** After the spawn succeeds, change the issue to
   `status:in-progress` and comment `worker launched: <task_name>`. This status swap is
   the completion of the held claim. Then return to orchestration.

Draft member PRs target the batch integration branch. Every member commit ends with
`[skip ci]`. The worker runs its own checks. The PM does not run a member test suite.
Keep the PM turn open and use `wait_agent` while workers run.

### Stage C — Integrate

Read each worker's final verdict. Check its branch, open PR, target, local checks, required
practices and review threads. A PR comment or bot finding goes to the live worker with
`followup_task`. A queued `send_message` does not start its turn.

#### C1 — Sub-merge each member

1. Require evidence for every acceptance criterion. Check new tests against pre-patch code
   when behavior changed. Confirm the full local suite and every required practice. A
   missing or unclear result goes back for one rework round. Park a disputed criterion as
   a product question.
2. Run an independent `criteria_checker` on the PR head in its detached worktree. Give it
   every acceptance criterion. Require evidence for each criterion. The PM does not run
   the member's test suite. Merge only when every criterion is met and every PR thread is
   resolved.
3. Confirm the PR targets the batch integration branch. A batch member PR is a draft.
   Every commit message ends with `[skip ci]`. Do not trigger provider CI for a member PR.
4. Apply `prAuthority`. Under `review-all` or `propose-only`, request a human approving review,
   set `status:awaiting-review` and comment on the status issue. Do other work while
   approval is pending. Under `batch-review` or `autonomous`, the PM may sub-merge. Branch
   protection always applies.
5. Sweep new PR comments before merging. Mark the PR ready. Squash merge with a message
   that ends in `[skip ci]`. Confirm the member commit reached the integration branch.
6. Do not trigger CI while members remain in flight. If a batch PR already exists, mark
   its CI trigger stale. After the last member sub-merges, continue at C2.
7. Set `status:batched`, removing the current `status:` label. Tick the member on its
   tracking issue. Remove its verified merged worktree and remote issue branch. Launch a
   sequenced member only after its predecessor sub-merges.

#### Rework, checkpoint and escalation

Send review findings, missed practices and mechanical fixes to a live worker with
`followup_task`. Reuse its branch and worktree. Escalate only after a criteria re-check
fails after one rework round, or after a technical `blocked` verdict. Do not escalate
`needs-feedback` or `checkpoint`.

A checkpoint keeps the issue in flight. Remove its old worktree and start its replacement
from the published issue branch. Keep the same brief and append `remaining` to its plan.
Use `worker_<n>_c1`, then `worker_<n>_c2`. After c2, park the issue. Do not start c3.
Keep its status label and post the checkpoint comment.

An escalation uses `worker_<n>_e1` on the same issue branch. Include the failed checker
evidence or blocker in the `escalation` field. Post `escalated: <reason>` before spawn.
Keep the status unchanged. It gets no rework round and no second escalation. Its
checkpoint uses `worker_<n>_e1_c1` and the escalation role. A failed escalation goes to
`status:blocked`.

#### C2 — Batch gate

1. Confirm every member is batched or parked. Review the batch diff, member criteria,
   findings, status labels and unresolved questions. Complete the full batch suite.
2. Compare the integration branch with the target branch. Resolve a mechanical conflict.
   Park both issues with `status:needs-feedback` on a semantic conflict. Do not guess.
3. After the last member sub-merge, push one subject-only CI trigger commit with no body
   to the integration branch. Its message must not contain `[skip ci]`. Record that commit's
   exact head SHA. Open or update a batch PR to `dev`, or to the default branch under the
   trunk model. Do not push feature work directly to `dev` or live.
4. Run the CI watcher for the exact head SHA. Treat missing, pending, timed-out, errored
   or non-executed CI as unknown. Resolve the cause or run the approved local gate. Never
   describe a local result as provider CI.
   A real CI failure goes to a fix worker on the integration branch. After that fix merges,
   trigger and watch CI again at the new exact head SHA.
5. If a later push changes the integration head, make a new trigger and watcher for the
   new exact head SHA. Never merge on a green result for an earlier SHA.
6. Resolve all PR threads. Under `batch-review`, `review-all` or `propose-only`, request
   human approval, set the tracking issue to `status:awaiting-review` and comment on the
   status issue. Do other work while approval is pending. Only `autonomous` permits the PM
   to merge without human approval. Branch protection wins.
7. Merge only after the exact-SHA CI gate, authority gate and all other checks pass. Close
   member and tracking issues. Verify the merge message does not suppress follow-up CI.
   Remove merged worktrees and save the next action.

For a standalone, hotfix or per-issue PR, use the criteria checker and CI watcher on the
PR's exact head SHA. Apply the batch-PR authority rule. Merge only after all gates pass.
Close its issue and remove its merged worktree.

### After a compaction

Before the next tracker write, call `list_agents` and read every open `worker launched:`
comment. Match each live task name to its issue and PR. Reuse each live worker and its
existing PR. If a worker is gone, use the recovery path for that state. Do not spawn a
duplicate. Check escalation and checkpoint counts before a new spawn. Restore the saved
next action, then continue at the current stage.

The usage report counts explicit compaction records separately from explicit worker
checkpoint records. Show `unknown` when the rollout has no evidence. A checkpoint never
counts as a compaction.

## Stop

Stop when `runLength` ends, the convergence check trips, no workable issue remains, all
remaining work is blocked, awaiting feedback or awaiting review, or the run budget ends.
Keep live workers running after a limit. Gate each result before stopping. Remove only
worktrees for merged or abandoned branches. Leave a parked worktree and list it in the
digest. Save the next action before every batch-boundary stop. For a revert, follow the [revert procedure](revert.md).

When `runBudgetPercent` blocks a worker or explorer spawn, launch no new work. Gate each
live worker. Save the quota line in the status digest, park open issues and stop. Do not
change the budget unless the operator gives a new value.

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
