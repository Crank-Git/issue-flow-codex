## Stage D — Monitor deployment (post-merge)

Only if Phase 0 found a deploy target. The watch is **one `ci_watcher` subagent per
merge**. Codex has no background shell that wakes the PM, so the watcher runs
`scripts/deploy_wait.py` and the PM reads its verdict with `wait_agent`. When you merge a
PR into the deploy branch: label the tracking issue `status:deploying`, record **the SHA
that is head of the deploy branch after the merge** — normally the merge commit, but the
recovery commit instead whenever the post-merge head check's head check made you push one on top (the
deployment carries the head SHA it built, not the merge commit you meant). Then call
`list_agents`. When a thread slot is free, call `spawn_agent` with
`task_name: "deploy_<sha7>"` (`<sha7>` is the first 7 characters of that SHA),
`agent_type: "ci_watcher"`, `fork_turns: "none"`, and a brief of `kind: deploy`, the full `sha`,
`workdir` (the project), `pluginRoot`, `forge`, the `deploy` block, and `deadline: <deploy.maxMinutes>`
(minutes; default 30). When no slot is free, call `wait_agent` until one frees. Between spawn and
verdict, keep orchestrating. Whenever the PM has no other step, call `wait_agent`.

The watcher returns `{"kind": "deploy", "sha": ..., "state": ..., "url": ...}` in its
`FINAL_ANSWER`. Its states are the `deploy_wait.py` states `pending`, `succeeded`,
`failed`, `rolled-back`, `superseded`, `missing`, plus `timeout` from the watcher's own
deadline. The loop, the SHA anchor and the status command contract are in
[references/deploy.md](../../../skills/issue-flow/references/deploy.md).

On the watcher's verdict:

- **`succeeded`** → the build went green, but **green ≠ working**. Confirm the
  `playwright` MCP server with `codex mcp list`. If it is missing, the role uses its
  documented `curl` fallback and reports that it could not use a browser. Do not run
  `codex mcp add`.
  Call `list_agents` before you spawn a browser role. If a `deploy_verifier` or
  `ux_explorer` role is active, call `wait_agent` until it finishes, then check again.
  If no thread slot is free, call `wait_agent` until one frees, then check again.
  This check serializes all browser roles because they share one browser session.
  Spawn the **deploy-verifier** (`spawn_agent` with `agent_type: "deploy_verifier"`,
  `task_name: "verify_deploy_<sha7>"`, and `fork_turns: "none"`). Pass this brief:

  ```text
  url: <deployed URL from Phase 0>
  commit: <full SHA from the watcher verdict>
  expect: <configured expected text or selectors, when present>
  issue: #<tracking issue number>
  ```

  The role arrives with Epic 5. Read its verdict from `FINAL_ANSWER`. Record the
  outcome, evidence, and screenshot ref in the digest. If `spawn_agent` does not offer
  `deploy_verifier`, skip the browser check, treat the deploy as built but not
  browser-verified, and say so in the digest.
  On its verdict:
  - **`verified`** → remove `status:deploying`, comment the confirmation with the
    screenshot ref on the batch PR / tracking issue. Post the digest (Stage E). Done.
  - **`broken` / `unreachable`** → if the verifier reports a permission refusal, report the exact refused command or tool call and keep `status:deploying`. Wait for the permission change, then run the verifier again. Do not report a refusal as a failed deploy. Otherwise this is a failed deploy. Follow **Deploy failed**
    below, with cause `code-regression` unless the verifier's evidence points at
    config/secret/infra.
- **`failed`** / **`rolled-back`** → follow **Deploy failed** below. For a rollback,
  also capture what the platform did.
- **`timeout`** → a deployment was observed but never went terminal inside the watcher's
  30 minutes. Re-query once (run `deploy_wait.py` or the status command directly). Still
  not terminal → surface to the user with the job id/link. Never record it as a
  success; leave `status:deploying` in place.
- **`superseded`** → ours was replaced before it was observed. Follow the `superseded`
  row of the reaction table in [references/deploy.md](../../../skills/issue-flow/references/deploy.md), and spawn
  a new `deploy_<sha7>` watcher for the newest SHA.
- **`missing`** → nothing ever built this SHA (`no-deployment-observed`). Re-run C2
  step 5's merged-head token check first — a suppressed head starts no deploy: push the
  clean recovery commit and watch the new SHA with a new `deploy_<sha7>` watcher. A
  clean head with no deployment is a wiring problem (webhook, platform config) —
  surface it. Never a pass.
- **The watcher errored** (no verdict, or `state: "error"` because the status query
  failed, usually a sandbox refusal — the command must run without an approval prompt) → fix the cause when you can, and spawn one more watcher with `task_name`
  `deploy_<sha7>_r2`. A second error → surface it to the user. Never a pass.

### Deploy failed

Run these steps in order.

1. **Label the failure.** On the tracking issue: `forge.issue.status.set <n>
   status:deploy-failed` (removes `status:deploying`). Comment the cause, the failing step, and the log excerpt.
   This label is the recovery signal — Phase 0 re-adopts a `status:deploy-failed` issue
   whose hotfix never landed.
2. **Read the deploy logs.** After a free-slot check with `list_agents`, delegate the read to one `spawn_agent` call with `agent_type: "explorer"`, `task_name: "deploylog_<sha7>"` (`<sha7>` is the first seven characters of the failed deploy commit), `fork_turns: "none"`, and model `gpt-6-luna`; take
   back the failing step, a short excerpt, and a suspected cause
   (`code-regression | config | secret | quota | infra | unknown` —
   [references/deploy.md](../../../skills/issue-flow/references/deploy.md)), not the log.
3. **Route on the cause:**
   - **`code-regression`** → open a `priority:high` `type:hotfix` `status:ready`
     **hotfix issue** linking the failed deploy, the commit, and the cause. Hotfixes
     bypass batching — schedule a standalone worker immediately (`ci: run`, PR straight
     to dev). If a merge caused the failure, prepare a revert pull request in its own
     worktree when the revert is clean. Offer both paths to the operator. Wait for an
     explicit choice before the revert merge. Follow [references/deploy.md](../../../skills/issue-flow/references/deploy.md)
     for merge and squash reverts. Report later merges and any database migration in the
     offer. A code revert leaves the migration in place. A conflict or external failure
     produces no revert pull request.
   - **`config` / `secret` / `quota` / `infra`** (not a code fix) → this needs human
     input. **Park it as a comment, not a second label:** `status:deploy-failed` stays the
     issue's single `status:` label, and the request for human input is a comment that names
     the cause and what you need decided (`needs human input: <what>`). Surface it per the
     feedback policy — the surfacing is what reaches the user, not the label. Do not guess at
     infra or secret changes.

     Do **not** add `status:needs-feedback` or `status:blocked` here. An issue carries at most
     one `status:` label ([references/labels.md](../../../skills/issue-flow/references/labels.md)); adding a park beside
     `status:deploy-failed` builds exactly the split state Stage A0 step 3b then repairs, and
     3b keeps `deploy-failed` — so the park is destroyed and the outage loses its recovery
     signal either way it is ordered. Because the pair never legally exists, 3b needs no
     exception for it. The trade is deliberate and it has a cost: a deploy parked this way is
     **not** in the `status:needs-feedback` gather at Stage A step 4, so it reaches the user
     only through the feedback-policy surfacing above. Do that surfacing; nothing else will.
4. **Clear it when the fix deploys.** When the hotfix's own Stage D returns `verified`,
   remove `status:deploy-failed` from the tracking issue and comment the resolution. A
   verified revert keeps `status:deploy-failed` until the hotfix deploy passes.

A deploy is **done only when verified** (or parked for the user) — not when the build
merely succeeds.

