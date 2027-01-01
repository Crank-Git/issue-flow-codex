---
id: upstream-022
feature: Upstream 0.22.2 sync
epic: "Epic 10: Upstream 0.22.2 sync"
status: issued
issues: [179, 180, 181, 182, 183, 184]
mockups: []
---

## Purpose

Sync the port from 0.21.0 to 0.22.2 in one batch. This change extends Features 01 to 06, 08 and 10.
It covers the release reports [#175](https://github.com/Crank-Git/issue-flow-codex/issues/175),
[#176](https://github.com/Crank-Git/issue-flow-codex/issues/176) and [#177](https://github.com/Crank-Git/issue-flow-codex/issues/177).

## User stories

- As an operator, I want to decide which outside reports a worker may use.
- As a maintainer, I want the checker to detect a test that hides a defect.
- As an operator, I want a run to prepare a PR while I am away. I decide when to merge it.
- As an operator, I want a choice between a revert and a hotfix after a failed deployment.

## Functional requirements

### Tracker text

- FR-upstream-022-1 — The reader applies the author and edit checks of upstream 0.22.2 to each issue and PR.
- FR-upstream-022-2 — The reader withholds comments and reviews from people without write access.
- FR-upstream-022-3 — Each skill and role reads tracker text through the reader.
- FR-upstream-022-4 — The PM lists each unaccepted issue in the digest without a claim, label change or reply.
- FR-upstream-022-5 — Before a claim or a launch, the PM checks acceptance again.
- FR-upstream-022-6 — Before a plan, the worker reads the batch issue first, then its own issue, even in a batch of one.
- FR-upstream-022-7 — The PM edits only its own block after a successful raw read.
- FR-upstream-022-8 — In an issue-flow project, the tracker read guard denies direct shell reads of tracker text.

### Check and review

- FR-upstream-022-9 — If a defect report describes documented behavior, the worker returns `needs-feedback` with the relevant sentence before any edit.
- FR-upstream-022-10 — The checker names each existing test that the branch deletes, skips or weakens.
- FR-upstream-022-11 — Unless a criterion requires the test edit, the PM counts it as `unmet` at each criteria gate.
- FR-upstream-022-12 — Each role reports the exact call when a permission refusal prevents required work.
- FR-upstream-022-13 — If only permission refusals prevent a pass, the PM waits for a permission change before another check.
- FR-upstream-022-14 — For each defect that requires rework, the PM records one `rework: #<n>, <defect type>` comment on the batch issue.
- FR-upstream-022-15 — After a merge, the PM compares these comments with those of the previous ten closed batches.
- FR-upstream-022-16 — For a repeated defect type, the PM proposes one check with both examples for operator approval.
- FR-upstream-022-17 — If the proposal creates a quality file, it includes the default rules from the planner scaffold.

### Unattended run

- FR-upstream-022-18 — Only an attended session with explicit operator approval writes the unattended profile.
- FR-upstream-022-19 — Preflight reports the approver and run length, or `STOP` with a reason.
- FR-upstream-022-20 — Without the approval line, an unattended run stops before any tracker or branch change.
- FR-upstream-022-21 — An unattended run uses the saved configuration without a prompt or a configuration change.
- FR-upstream-022-22 — The PM records each question on the tracker when it occurs.
- FR-upstream-022-23 — The unattended merge guard permits a supported PR merge only after the forge confirms an integration branch as its base.
- FR-upstream-022-24 — The PM leaves each PR into dev or live open for review, regardless of `prAuthority`.
- FR-upstream-022-25 — The PM applies the upstream review limit and run length at each open PR into dev.
- FR-upstream-022-26 — On recovery, the PM completes the remaining steps of a merge that a person made.

### Deployment and sync

- FR-upstream-022-27 — If a merge breaks a deployment, the PM offers a revert PR alongside the hotfix.
- FR-upstream-022-28 — The PM requires an explicit operator choice before it merges a revert through the usual gate.
- FR-upstream-022-29 — The PM keeps `status:deploy-failed` until the hotfix deployment passes.
- FR-upstream-022-30 — The upstream lock records `issue-flow--v0.22.2` at `94fc108e7fe5d9c05918e0f6f80b9dad0d909da3`.
- FR-upstream-022-31 — The worker and checker evals include the new cases at this tag.
- FR-upstream-022-32 — The port keeps the Codex role limits, watcher, run budget and permission profile.

## User flows

### Read an issue

```mermaid
flowchart TD
    A["Triage or claim"] --> B{"Reader accepts the issue?"}
    B -->|No| C["List the reason in the digest"]
    B -->|Yes| D["Check again before launch"]
    D --> E{"Worker reads accepted text?"}
    E -->|No| F["Return blocked"]
    E -->|Yes| G{"Report matches documented behavior?"}
    G -->|Yes, no change requested| H["Ask for a decision"]
    G -->|No or change requested| I["Build the issue"]
```

1. Read each issue through the reader.
2. If the reader withholds the issue, list the reason.
3. Check again before launch.
4. If either required read fails, return `blocked`.
5. If the request conflicts with the documentation, quote the sentence.
6. If the issue or plan requests a change to that behavior, build it.

### Run without an operator

```mermaid
flowchart TD
    A["Start unattended"] --> B{"Approval line present and valid?"}
    B -->|No| C["Stop before changes"]
    B -->|Yes| D["Use the saved configuration"]
    D --> E{"Criteria gate"}
    E -->|Permission only| F["Record the call and wait"]
    E -->|Defect| G["Apply the rework and escalation rules"]
    E -->|Pass| H{"Permitted integration base?"}
    H -->|Yes| I["Sub-merge through the gate"]
    H -->|No or unknown| J["Leave the PR open"]
    I --> J
    J --> K{"Run or review limit?"}
    K -->|Yes| L["Post the digest and stop"]
    K -->|No| D
```

1. Check the approval line before any change.
2. If approval is absent, stop.
3. Apply the saved settings and the criteria gate.
4. If a permission prevents work, record the call.
5. Apply the usual rework limit to a defect.
6. Check the PR base before each sub-merge.
7. Leave the PR into dev open for review.
8. Stop at the first applicable limit.

### Recover a deployment

```mermaid
flowchart TD
    A["Check the deployment"] --> B{"Cause"}
    B -->|Permission| C["Keep deploying and report the call"]
    B -->|External| D["Park for the operator"]
    B -->|Merge| E["Start a hotfix and prepare a revert"]
    E --> F{"Clean revert?"}
    F -->|No| G["Report the conflict"]
    F -->|Yes| H["Ask the operator to choose"]
    H -->|Revert| I["Gate the revert and restore the work in the hotfix"]
    H -->|Hotfix or verified repair| J["Close the revert PR"]
    G --> K["Verify the hotfix before closure"]
    I --> K
    J --> K
```

1. Classify the failure before a repair.
2. If a merge caused the failure, prepare the revert in its own worktree.
3. If it conflicts, report why there is no revert PR.
4. Otherwise, name the hotfix and revert in one comment.
5. Follow the operator's choice.
6. If the hotfix passes first, close the unused revert PR.
7. Verify the hotfix before closure.

## Screens & states

The terminal shows the preflight line and the reason for a refusal. The tracker holds each decision.

## Behaviour rules

- A person with write access can accept an outside issue with `status:ready`. The PM cannot grant that acceptance.
- Strip HTML comments and invisible characters from accepted outside text. A later detectable outside edit ends acceptance.
- Follow the upstream five-second rule for label changes. A failed permission lookup grants no access.
- On Gitea, explain the limits of body history, team permissions and PR acceptance. Never infer permission from organization membership.
- A standalone worker reads its own issue only. A replacement worker repeats the required reads.
- Apply the test rule at C1 and the standalone gate, including each re-check. Mixed failures follow Feature 08.
- A permission refusal alone causes no rework, escalation, review finding, hotfix or revert. Keep the deployment in `status:deploying` on a refused verification.
- A conflict alone earns no rework comment. The PM carries an unanswered proposal in the digest without a status change.
- Add no check without approval. File approved work only at the operator's request under the filing gate.
- Only an empty or absent `ISSUE_FLOW_UNATTENDED` or the value `0` disables the guard. The word `false` enables it.
- Permit only the upstream numbered PR forms. Refuse an unknown base, a direct merge API write or a base outside `epic/` and `batch/`.
- Count a batch at an open PR into dev with `status:awaiting-review`. Count an issue when its PR into dev opens.
- Report later merges and any database migration in the revert offer. A code revert leaves the database migration in place.
- Follow the upstream revert procedure for both merge commits and squash commits. A revert never authorizes a promotion.

## Data touched

The committed `.issue-flow.json` holds `unattended.approved`, a nonblank `approvedBy` and `runLength`.
Modes are `backlog`, `open`, `issues` and `batches`. The last two require a positive integer `value`.
Keep Codex settings in `.issue-flow.codex.json`. Preserve marker blocks, labels and the port's escalation marker.

## Interfaces

- [Upstream 0.22.2](https://github.com/Sniper7Kills-LLC/claude-plugins/tree/issue-flow--v0.22.2/issue-flow) defines the rules in `references/forge.md`, `skills/issue-flow/references/{collaboration,session-config,deploy}.md` and the PM manual.
- `python3 <pluginRoot>/scripts/trusted_text.py <n> --repo <owner/name> --forge <github|gitea>` returns one JSON object. Use `accepted`, `reason` and `heldBack`. Use `--raw` only for a body edit. Failure returns exit 1 without body output.
- [GitHub permissions](https://docs.github.com/en/rest/collaborators/collaborators#get-repository-permissions-for-a-user) and [Gitea 1.25 permissions](https://docs.gitea.com/api/1.25/operations/repo-get-repo-permissions/) supply the author check.
- Use Codex `PreToolUse` for `Bash`. See [harness facts 10, 13 and 19](../pages/codex-harness.md). Check the shell call directly. Codex encrypts spawn messages.
- Use `codex -p issue-flow -a never` for the loop. Codex CLI 0.180.0 `codex --help` says `never` returns failures without a prompt. Record this adaptation for upstream `guard-prompt.py`.
- Rebuild the role files from the agent instructions. Classify each new path in the lock. Compare the 22 patched worker fixtures with the tag before any change of mode.

## Edge cases & failures

A failed raw read must leave the body intact. A missing CLI cannot justify a direct text read.
Apply the guard to worktrees and to calls with RTK. Preserve metadata reads, including the wait sweep.
Document the shell guard limits. Require branch protection for enforcement outside the shell.
If a guard receives an unexpected payload, it exits 0. A recognized merge with a failed base lookup receives a denial.

## Acceptance criteria

- [ ] GitHub and Gitea fixtures distinguish writer text, accepted text, later edits, withheld reviews and unknown authors. (FR-upstream-022-1 to 3)
- [ ] An outside report receives no label, reply or worker before acceptance. A revoked acceptance prevents launch. (4 to 6)
- [ ] A failed raw read leaves all markers intact. Direct body reads fail in a worktree while metadata reads pass. (7, 8)
- [ ] A documented defect report returns the relevant sentence. An explicit change request proceeds. (9)
- [ ] An unjustified test deletion prevents a merge at both gates. A required test edit passes that rule. (10, 11)
- [ ] A refusal alone leaves the rework and escalation counts unchanged. The operator sees the exact call. (12, 13)
- [ ] A match ten batches back produces one proposal. A match eleven back produces none. A new quality file retains the defaults. (14 to 17)
- [ ] Missing approval, a blank login or a Boolean count stops the run without changes. A valid profile asks nothing. (18 to 22)
- [ ] Fake forge tests permit a numbered integration merge. Unknown, dev, live and API merge targets fail. (23, 24)
- [ ] A run of one batch stops at review. A later session completes a human merge once. (25, 26)
- [ ] A merge failure offers both paths. A conflict or an external failure produces no revert PR. A green revert leaves the failure label. (27 to 29)
- [ ] The lock check passes at the target commit. Each new path has a port mode. The new eval fixtures load. (30, 31)
- [ ] The role build check and the existing guard, watcher and quota tests pass. (32)

## Out of scope

No scheduler install, automatic promotion, Claude model prices or change to the daily release check.

## Open questions

None.
