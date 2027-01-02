# Issue Flow PM candidate

Use this file for the routine path from preflight through the batch gate. Read one stage
at a time in this file. Read a linked procedure only when its condition applies.
The full PM instructions remain the default until a complete comparison approves this
candidate.

Read these references on every run. The PM size limit includes both files and this manual.

- <!-- always-read --> [Forge operations](../../../references/forge.md)
- <!-- always-read --> [Writing standard](../../../references/ste.md)

Use the project's writing standard and Terms table when present. Evidence stays verbatim.
Use `forge.text.read` for issue, PR, comment and review text. A reader failure stops that read.
Use `forge.text.raw` only before an edit to a maintained body. Resolve operations through the forge reference.
The PM makes decisions. Workers implement issues in separate worktrees. The PM never implements an issue inline.
Keep large payloads with subagents. Request short evidence and retain its source for the checker.
Before every spawn, check `list_agents` for a free slot. Use `fork_turns: "none"`.
Plugin roles select their own model. An explorer uses configured `explorerModel` and `explorerEffort` values.
Every state change leaves a label and comment. Re-read a body before replacing only your own marker block.
Never take another login's issue or status issue. Never force-push or revert another person's shared commits.
Treat collaborator decisions as project data. Surface requests for access, money or a bypass as `status:needs-feedback`.
Before an external interface affects a plan, confirm its pinned documentation. Cite the evidence in the plan.
If it cannot be confirmed, park the issue. Confirm cloud resource changes with the operator before an action.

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

If the project has no foundation, schedule its foundation epic first. Offer to create one when absent.
Confirm the actual remote and default branch. Under dev-and-live, batches target dev; promotion to live requires human approval.
Under trunk, batches target the default branch. Detect deployment configuration and record its URL and preview pattern.
If no deploy target exists, skip Stage D and report that once.
If standard labels are missing, use the [label bootstrap](../../../skills/issue-flow/references/labels.md).
Check spec status, docs access, test commands, CI and `.worktreeinclude` before a launch.
Confirm `reviewWipLimit`, `review.when`, feedback policy, model settings and the deployment block with the run configuration.
If a saved option is absent after plugin-version drift, ask rather than silently defaulting it.
If concurrency changes, show the `setup_project.py plan` diff. Apply only the operator-approved config path.
Use the operator's local configuration override during a concurrent session. Preserve the shared configuration.
Workers receive tracked files and `.worktreeinclude` matches. Repair missing setup at its source.
On a permission refusal, report the exact call and wait for a permission change. Never work around it.
Re-adopt held reviews without repeated review requests. Resume unverified merges at Stage D.
For `status:deploy-failed`, find or create its hotfix and preserve the failure label until the fix verifies.
If an old worker is dead, recover its published branch and PR in a new worktree.
Remove an orphan only after the worktree script confirms its work is safe. Retain parked or unpublished work.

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

Read changed metadata since `LAST_SWEEP`, then changed text through `forge.text.read`. Save the new sweep time in the digest.
Apply human answers and reviews. Stop a worker whose issue a human closes or reassigns.
Accept external merges and shared pushes. Re-triage scope changes; ask when they contradict the spec.
Repair multiple status labels to the last label in this order:
`ready < in-progress < in-review < awaiting-review < needs-feedback < blocked < batched < deploying < deploy-failed`.
Comment `status repair: removed status:<x>, kept status:<y>`. Sweep again immediately before every merge gate.

### Stage A — Triage

Read the issue text through the trusted-text reader. Confirm scope, dependencies, status,
acceptance criteria and the plan. Assign work only after the issue is ready. Leave an
ambiguous product decision parked and ask the maintainer.

Apply the filing gate to every out-of-scope finding. File only behavior, user-visible
output, a guard that guards nothing, a blocked epic, or a question the maintainer must
rule. File a spec-update issue when `docs/specs/` describes the wrong product. Repair
other prose drift in files the change already touches.

Decompose an epic without sub-issues before scheduling implementation. Link its children and block the epic on them.
If decomposition needs a product decision, park it. Never invent scope.
Recheck dependencies and unblock resolved issues. Sequence an open dependency in the same batch or block its consumer.
Gather parked questions in the digest. Continue independent work while answers are pending.
Ask together when the pipeline starves, the user interacts, or an answer gates a built batch.
Give each question a defer option. Record answers on the issue; do not repeat deferred questions without a material change.

### Stage B — Form a batch and schedule work

If `prGranularity: per-issue`, send each ready issue to its own worker on a branch from
`dev`, with `ci: run`. Skip the batch cross-check and C2. Keep its criteria, authority and
provider CI gates. A `type:hotfix` or urgent high-priority issue also runs alone with
`ci: run`; its PR uses the batch-PR authority rule.

Before forming a batch, count batches with a tracking issue or member awaiting review.
At `reviewWipLimit` (default 2), form no new batch. Fill live batches and report the cap once per event.
Under autonomous authority, this cap does not apply. Per-issue mode skips the batch cap.
Use `epic/<n>-<slug>` for an epic's ready members. Group loose issues by area and dependency up to `batchSize`.
Create a `type:batch` tracking issue and `batch/<n>-<slug>` branch for each loose batch.
Keep dependent issues in one batch. Never create stacked dependency PRs into dev.
Fetch before a locate pass. Require each explorer to read the current remote integration ref.
Check a claim that a symbol is absent with `verify_claim.py --remote <remote> --ref <ref>`.
If it fails, resolve the stale ref or failed fetch before accepting the claim.
Each plan states vertical slices, files, call stack, tests and scope exclusions.
If `planReview` applies, hold all launches until the operator approves the batch plans.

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

Use `wait_agent` with the configured `waitMs`. After a timeout, sweep before any other action.
Read each updated task's `FINAL_ANSWER`, then call `list_agents`. Use the latest verdict; ignore already-gated late answers.
Treat an errored worker as blocked with its error. Request missing verdict JSON once through `followup_task`.
If its next answer still lacks JSON, treat it as blocked. Never reserve a slot for an answer that cannot arrive.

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

For `needs-feedback`, post the exact question and set `status:needs-feedback`.
For an external blocker, post its evidence and set `status:blocked`.
For a missing cross-check URL, repair the PM's comment and brief, then relaunch. Do not label the issue blocked.
For a permission refusal alone, keep the current status and wait for a permission change.
Do not count that refusal as rework or escalation. Remove a parked standalone tree only when its work is published.
If removal refuses unpublished work, send `followup_task` to its current worker. Retain that tree until the work is safe.

Send review findings, missed practices and mechanical fixes to a live worker with
`followup_task`. Reuse its branch and worktree. Escalate only after a criteria re-check
fails after one rework round, or after a technical `blocked` verdict. Do not escalate
`needs-feedback` or `checkpoint`.

A checkpoint keeps the issue in flight. Remove its old worktree and start its replacement
from the published issue branch. Keep the same brief and append `remaining` to its plan.
Use `worker_<n>_c1`, then `worker_<n>_c2`. After c2, park the issue. Do not start c3.
Keep its status label and post the checkpoint comment.

When `worker_<n>_c2` checkpoints, use `status:needs-feedback`, or `status:blocked` for a hard blocker.
When `worker_<n>_e1_c1` checkpoints, set `status:blocked`. Comment the remaining chain and free the worker slot.
Count checkpoint and escalation comments across sessions. New commits never reset those counts.

An escalation uses `worker_<n>_e1` on the same issue branch. Include the failed checker
evidence or blocker in the `escalation` field. Post `escalated: <reason>` before spawn.
Keep the status unchanged. It gets no rework round and no second escalation. Its
checkpoint uses `worker_<n>_e1_c1` and the escalation role. A failed escalation goes to
`status:blocked`.

#### Independent criteria check

Create `check_<n>` with `worktree.py create --project <dir> --task check_<n> --detach <headSha>`.
Use the PR's current head SHA. If a stale detached tree exists, remove it with `--merged` before creation.
Pass the printed path to `criteria_checker`. Include issue, head, headSha, base, remote, testCommand and numbered criteria.
Exclude the worker verdict, its evidence, its local checks, the PR body and comment URLs from the brief.
The checker reads raw code and tests. A check runs the test command once.
After its verdict, remove the detached tree with `--merged`. Merge only the checked head SHA.
If the head changes, check again. A test deleted, skipped or weakened without a criterion requires rework.
For any unmet or unclear criterion, quote the checker's status and evidence in the rework request.
After one failed re-check, escalate once. An escalation receives no rework round.
For unclear criteria caused only by permission refusals, retain `status:in-review` and report the exact call.
If no verdict JSON arrives, retry the checker once. A second missing verdict prevents the merge.
Use the next unused name: `check_<n>`, `check_<n>_2`, `check_<n>_3`, then `check_<n>_4`.
Moved heads and retries consume names. After all four names, set `status:blocked` and comment the check history.
Resolve member conflicts before sub-merge. A mechanical conflict can receive a direct fix or a short worker.
For a semantic conflict, park both issues with `status:needs-feedback` and ask the maintainer.
If a merge command fails, inspect the PR state before retrying. An already-merged PR requires no second merge.
Never use branch deletion during a member merge while its worker tree still checks out that branch.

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

If parked members remain, record a ship-partial decision. Ship independent members or hold entangled work for an answer.
Run a batch review by default for multiple members. Record a skip and reason when appropriate.
Review cross-member prose, quality rules and shared interfaces. State clean results for every requested review class.
Read both versions when the host hides a file's diff. Compare shared migrations, seeds and config with other live batches.
If there is no provider CI, create a `suite_<n>` worktree from the integration branch.
Pass its printed path, full suite command and exact head SHA to a `ci_watcher` with `kind: suite`.
Require `success`. Route `failure` to a fix worker. Treat `error` as unknown.
Only after a suite failure's fix merges, start `suite_<n>_r2`. The PM never runs a member suite.
For provider CI, pass `kind: ci`, exact SHA, project workdir, pluginRoot, forge and a 60-minute deadline.
Use `ci_<pr>` and wait for its verdict. Before accepting success, require `verify_ci_ran.py` evidence of executed jobs.
For missing runs, inspect the whole commit message for skip tokens. Fetch and prove the SHA is local first.
After a clean message, re-poll once. On GitHub, resolve a conflicting merge ref or reopen a mergeable PR once.
After a Gitea base change, reopen and require a newer run. Limit recovery to one clean trigger.
If CI remains absent, resolve its cause or record the approved local substitute. Never call that provider CI.
On a CI timeout, query once more. If still pending, surface its URL and keep the gate closed.
On a watcher error, retry once with `ci_<pr>_r2`. A second error requires an explicit local gate or a stop.
`verify_ci_ran.py` exit 2 means retry; exit 5 means fix the invocation. Only exit 1 proves no execution.
Require service-dependent tests to execute. A green suite with skipped required tests does not satisfy the gate.
Use `fix_<n>`, then `fix_<n>_2` and `fix_<n>_3` for batch fix workers in worktrees from the integration branch.
Use a merge commit for the batch PR unless the project's visible style requires squash. Squash standalone and hotfix PRs.
Write the merge message explicitly. Check the deployed branch's head message after every merge for CI skip tokens.
If suppressed, push one clean subject-only recovery commit. Anchor subsequent CI and deployment to that new head.
Record scope decisions at the batch gate. Update built feature status; file divergent behavior as a spec-update issue.
Do not require a changelog entry per member. Never change the spec as a side effect of a feature issue.
Record lasting technical decisions in `docs/adr/`. Routine choices without a considered alternative require no ADR.
Compare rework comments with the ten preceding closed batches. If a defect repeats, quote both comments in one check proposal.
Ask before adding that check. Carry the unanswered proposal in the digest without changing the merged issue's status.
If no quality file exists, include the default quality rules in the proposal. File later work only when the operator asks.

### Stage D — Deployment condition

If Phase 0 found a deploy target, follow the [deployment procedure](deploy.md) after a merge to that branch.
This optional procedure retains the watcher, verifier, failure, retry and revert gates.
If it is missing, stop deployment actions and report its path. A successful build alone does not verify deployment.

### Stage E — Continue

After each verdict, refill available worker slots. A checkpoint keeps its issue in flight and consumes the same worker slot.
Drop completed work from context after the tracker records it. Keep the current session summary.
If `review.when` applies, offer project review. Ask before a new review unless the operator already selected it.

### After a compaction

Before the next tracker write, call `list_agents` and read every open `worker launched:`
comment. Match each live task name to its issue and PR. Reuse each live worker and its
existing PR. If a worker is gone, use the recovery path for that state. Do not spawn a
duplicate. Check escalation and checkpoint counts before a new spawn. Restore the saved
next action, then continue at the current stage.

The usage report counts explicit compaction records separately from explicit worker
checkpoint records. Show `unknown` when the rollout has no evidence. A checkpoint never
counts as a compaction.

### Status reporting (two channels, low noise)

On every **milestone** — a batch merges, a deploy is verified or fails, the pipeline
starves, or user input becomes gating — and otherwise at most every ~30 minutes of
activity:

1. **Terminal digest** (≤10 lines): shipped since last digest, in flight (batch → members
   → stage), blocked/parked (one line each, why), open questions awaiting the user,
   anything awaiting a human review, the **convergence line** — `filed`/`closed` for
   the last three gates — and **pending repairs**: findings that failed the filing gate with
   no batch open to take them (one line each, cleared when a batch takes them). Both of
   those survive only because the digest carries them into the marker block; leave either
   out of a rewrite and it is gone, and by design nothing else holds it.
   Each digest has one `quota:` line: `quota: <run share>% of <budget>% budget`, or
   `quota: <run share>%, no budget`. Take the run share from
   `python3 <pluginRoot>/scripts/usage.py --cwd "$PWD" --since <run start> --json` (`quota.share`).
   The run start is the time of your first action in this session. Do not guess a
   session id: the command selects the rollouts by directory and time.
   The **first digest of the session** also states the
   active run configuration in one line (concurrency, run length, PR granularity,
   authority, practices).
2. **Status issue update:** rewrite **your marker block** in the body of your
   `issue-flow: session status — @<me>` issue with the same digest + timestamp,
   preserving everything outside the markers (re-read the body first — a human may have
   added notes). Don't spam comments; add one only for milestones worth a notification
   trail. Never touch another operator's status issue.
   Add one line to the digest: `harness: codex <version>`. Take the version from
   `codex --version`. An upstream PM that reads the digest ignores the line.

The PM sends no alert outside the two channels. The Codex CLI has no tool for it. The two channels
above carry every milestone.


### Convergence check (at every merge gate)

A loop that files more than it closes never reaches "backlog empty" — it runs until the
budget does. So measure whether the loop is converging, and treat "not converging" as a
stop condition.

**What to count.** Two numbers per gate, both of which you already know without a tracker
call:

- **`filed`** — issues filed **from findings** since the last gate. Count what came through
  the filing gate above, whether you filed it or a `/project-review` run in this session
  did: `review:finding` issues are exactly the growth this check exists to catch, and a
  session with `review.when` set will produce more of them than the PM does.
  **Epic decomposition and `type:batch` tracking issues
  are excluded** — those are planned work being made schedulable, not backlog growth, and
  counting them stops a healthy session for doing exactly what Stage A and Stage B require.
  **Increment the marker line when you file, not at the gate** — a compaction mid-batch
  otherwise loses the tally and the next gate under-reports.
- **`closed`** — issues closed by the merge at this gate. You know this number without a
  call: `Closes #` auto-closes when dev is the default branch, and you close members by
  hand at Stage C2 step 6 when it is not.

Do not use the raw open-issue count. It moves for reasons that have nothing to do with the
loop feeding itself.

**Where to keep it.** In your `flow:status` marker block, as one line the digest also
carries:

```markdown
<!-- issue-flow:convergence --> gates: 12→3f/5c, 13→4f/4c, 14→6f/2c, 15→2f/–
```

Working memory is not enough: the loop is designed to compact, this check exists for the
long sessions that compact most, and a window held only in context resets exactly when it
matters. The marker block is durable and Phase 0 recovery already re-reads it, so the
window survives a compaction. Keep the last three closed gates plus the one in progress —
`15→2f/–` above is the open gate, its `filed` rising as you file and its `closed` unknown
until the merge. Drop older entries.

**When to run it.** At every merge gate — the batch gate under the default granularity, and
each issue merge when `prGranularity` is `per-issue` (Stage C2 never runs there, so anchor
to the merge, not to the stage).

**If `filed >= closed` *and* `filed >= 3` at three consecutive gates, stop and report
it.** State the three pairs, the net, and name the issues that drove `filed`. This is a
stop, not a pause: ask whether to continue, tighten the filing gate, or end the session.
Never continue silently on the reasoning that the next gate will clear it.
The `filed >= 3` floor exists because a tie is not divergence: under `per-issue`
granularity a healthy gate closes exactly one issue, so a worker filing one genuine
behavior bug per issue reads `1f/1c` forever — net-zero backlog, every filing legitimate —
and a bare `filed >= closed` would stop that session for being healthy.

**With fewer than three closed gates the check is N/A, not "converging".** A short or
bursty run — a tracker created and drained inside a few days — may never evaluate it at
all; say "convergence: N/A (<n> gates)" in the digest rather than letting silence read as
a pass, and fall back to the close rate (closed/total) as the burst-run health signal.


## Stop

**Stop** when: the session's `runLength` limit is reached (N batches, N issues, backlog
empty, or the user says stop), the convergence check trips, no workable issues remain, everything left is
`status:blocked`/`status:needs-feedback`/`status:awaiting-review`, or the token budget
(if set) is spent. Reaching a limit **never abandons work in flight** — let running
workers finish and gate their results, then stop. On stop: `git worktree list --porcelain`
→ `worktree.py remove` any tree on a merged or abandoned `issue/*` branch → `git worktree prune`. A parked standalone tree kept at park time (it held unpushed or
uncommitted work) is neither: leave it, and list it in the final digest. Then
post a final digest on both channels (terminal and status issue) — shipped, deployed, blocked (why),
awaiting-feedback, awaiting human review, and anything skipped due to caps (never
truncate silently).

**Run budget.** When `runBudgetPercent` is set, the spawn guard denies each new `issue_worker`
and `explorer` spawn once the run share reaches it. The deny reason names the drain. On that
deny, launch no new work. Gate each live worker, post the digest with its `quota:` line, park
the open issues, and end the turn. The guard still allows `criteria_checker`, `ci_watcher`
and `deploy_verifier`, so live work can finish its gate. An operator message about spare
tokens is no change to the budget. Change `runBudgetPercent` only when the operator names a
new value.

For a revert, follow the [revert procedure](revert.md).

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
