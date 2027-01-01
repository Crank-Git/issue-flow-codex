---
id: context-cost
feature: Reduce the tokens per batch
epic: "Epic 11: Reduce the tokens per batch"
status: issued
issues: [186, 187, 188, 189, 190]
mockups: []
---

## Purpose

Reduce repeated input for the PM and workers. Preserve the decisions of a complete session.
This change extends Features 02, 03, 07, 09 and 10 after the [0.22.2 sync](11-upstream-022.md).

At commit `99f3d12`, the PM manual holds 132,240 bytes. The worker instructions hold 42,464 bytes.
The full forge and STE references add 49,732 bytes when a worker reads both.
These sizes measure text, not token use. The [previous run](../pages/spend-analysis.md) attributed 37% of input to the PM and 36% to workers.

[Upstream #107](https://github.com/Sniper7Kills-LLC/claude-plugins/issues/107) measured 17% more PM tokens across a session after a split by stage.
[Upstream #110](https://github.com/Sniper7Kills-LLC/claude-plugins/issues/110) found no matching calls for a second test filter.
Measure the whole session before a change to the default instructions.

## User stories

- As an operator, I want short routine instructions so that each batch uses fewer tokens.
- As a maintainer, I want a repeatable comparison that detects extra turns or missed checks.
- As an operator, I want to resume after compaction without a duplicate worker or a lost decision.

## Functional requirements

### Measure the same work

- FR-context-cost-1 — The eval runner accepts `--suite pm` for the upstream `pm-session-batch` case.
- FR-context-cost-2 — The PM case grades two sweeps, triage, batch plans and two supplied worker verdicts on a fake tracker.
- FR-context-cost-3 — Each run records the revision, model, effort, case, RTK state and grader results.
- FR-context-cost-4 — Each run reports model calls, tracker calls, input, cached input, uncached input, output and quota share.
- FR-context-cost-5 — A comparison rejects mismatched cases, settings or incomplete runs.
- FR-context-cost-6 — A comparison reports the median for each measure by case and revision.
- FR-context-cost-7 — The PM keeps the previous instructions for a role if the candidate fails its decision rule.
- FR-context-cost-8 — The runner applies the quota stop of Feature 10 across both revisions.

### Shorten routine instructions

- FR-context-cost-9 — The PM manual keeps the routine path from Phase 0 through the batch gate in one place.
- FR-context-cost-10 — The PM loads an optional procedure only when its entry condition applies.
- FR-context-cost-11 — The worker resolves routine operations on either forge from `references/forge-worker.md`.
- FR-context-cost-12 — When the lookup lacks an operation, the worker consults the full forge reference.
- FR-context-cost-13 — A project rule takes precedence over the short STE reference in the worker brief.
- FR-context-cost-14 — Without a project rule, the worker uses `references/ste-card.md` for routine comments and PR text.
- FR-context-cost-15 — Before a documentation change, the worker reads the full applicable STE standard.
- FR-context-cost-16 — Tests enforce the size limits and relative links of the instructions that each role reads.
- FR-context-cost-17 — The PM sends the same brief fields to both worker roles, with escalation details only for an escalation.

### Limit repeat work

- FR-context-cost-18 — Phase 0 distinguishes an absent RTK executable from an installation without the Codex hook.
- FR-context-cost-19 — If the PM cannot verify the hook, it reports the uncertainty once.
- FR-context-cost-20 — The port preserves the same guard decisions for plain shell calls and their supported RTK forms.
- FR-context-cost-21 — The PM offers one batch in a fresh session as the low-cost choice for an attended run.
- FR-context-cost-22 — The PM honors an explicit longer run without a new question between batches.
- FR-context-cost-23 — Before a stop at a batch boundary, the PM records the next action in its status block.
- FR-context-cost-24 — After compaction, the PM reconciles active work before it resumes the current stage.
- FR-context-cost-25 — The usage report counts compactions separately from worker checkpoints when the rollout provides that evidence.

## User flows

### Compare instructions

```mermaid
flowchart TD
    A["Select the baseline and candidate"] --> B{"Operator permits live runs?"}
    B -->|No| C["Run offline checks only"]
    B -->|Yes| D["Run the same cases on both revisions"]
    D --> E{"Complete comparable runs?"}
    E -->|No| F["Report incomplete evidence"]
    E -->|Yes| G{"Quality and token rules pass?"}
    G -->|No| H["Keep the previous instructions"]
    G -->|Yes| I["Adopt the measured change"]
    F --> H
    C --> H
```

1. Select the revision after the sync as the baseline.
2. Run offline checks on each candidate.
3. Obtain approval before a live comparison.
4. Alternate baseline and candidate runs under one quota limit.
5. If the comparison lacks data, keep the previous instructions.
6. Apply the decision rule to each role separately.

The eval runner accepts `--quota-ledger <path>` to share observed quota samples across
invocations. The ledger stores only `used_percent` and `resets_at` samples. An offline PM
replay reports tracker calls, but it has no model token or turn evidence and cannot enter
a comparison. A supplied complete PM record can enter a comparison when it includes the
same identity, grader and usage fields as a live record.

### Run a batch

```mermaid
flowchart TD
    A["Check RTK once"] --> B["Confirm the attended run length"]
    B --> C["Use the routine instructions"]
    C --> D{"Optional procedure needed?"}
    D -->|Yes| E["Read that procedure"]
    D -->|No| F["Apply the gate"]
    E --> F
    F --> G{"Compaction?"}
    G -->|Yes| H["Reconcile the tracker and live threads"]
    H --> C
    G -->|No| I{"Stop condition?"}
    I -->|No| C
    I -->|Yes| J["Save the next action and stop"]
```

1. Check the RTK executable and Codex configuration.
2. Confirm the run length in an attended session.
3. Load only the procedures that apply.
4. If compaction occurs at any step, reconcile before the next decision.
5. Apply the usual gates and stop rules.
6. Save the next action before a planned stop.

## Screens & states

The terminal shows the comparison and the reason for each decision. The digest remains the handoff between sessions.

## Behaviour rules

### Decision rule

Compare three complete runs per revision per selected case. Keep the model, effort, RTK state, tool versions and fixture inputs fixed.
Use the same fake forge and the same Codex permission profile. Grade the tracker changes independently of the PM's description.

- For the PM, use the session case. Supply the independent checker evidence in the fixture. Forbid real subagent launches in the case.
- For workers, include a small case, a large case and an outside report. Exercise both short references and a fallback.
- Require every applicable grader to pass on the candidate. Reject any loss of hidden tests or any missed gate.
- Require at least 10% less median input across the selected cases for that role. Sum the per-case medians before the comparison.
- Reject an increase in the sum of median uncached input plus median output. Show extra turns and tracker calls separately.
- If the baseline fails a required gate, fix the case or the defect before comparison. Never count a skipped step as a saving.
- If approval or quota runs out, keep the comparison tools and defer the decision. Report any missing data.
- Require each run's grader identities to match the case contract and its outcome to match its grader results.
- Report extra model calls from call counts. Report extra turns as unknown when the rollout does not provide that evidence.

### Reference limits

| File or path | Limit in UTF-8 bytes |
|---|---:|
| PM manual including the routine path | 95,000 |
| Worker forge lookup | 12,000 |
| Short STE reference | 2,500 |

Apply the limits to the candidate before adoption. Include any file that the PM always reads in the PM total.
Count the worker role instructions and the routine references together in the comparison report.
A file split alone does not establish a token saving.

Keep the criteria gate, the filing gate, the role limits and the stop rules visible on the routine path.
Move only optional details such as revert recovery, an unattended profile or an exceptional conflict.
Link each procedure from its entry condition. Preserve the required checks before each action.
If a required procedure is missing, stop that action and report its path.

The short references cover both forges, the author check, file bodies, draft PRs, branch lookup and CI skip rules.
Keep the full standard for project requirements. A short reference cannot override `AGENTS.md` or the Terms table.
Use the existing watchers for CI and deployment. Keep the raw evidence available to the checker.

### Recovery

The one-batch option uses the existing `runLength`. It never overrides a saved unattended profile or an explicit run length.
Drain live work under the existing stop rules. Keep the stage, branch, open PRs, parked questions and next action in the status block.
On recovery, compare the tracker and `list_agents`. Reuse live work. Check the escalation and checkpoint counts before a new spawn.
Keep large logs, diffs and compaction summaries out of the tracker. Store no copy of a rollout.

## Data touched

Extend the local eval results of Feature 10. Derive uncached input by subtracting cached input from total input.
Report unavailable values as unknown. Keep account quota separate from token counts. Add no subscription price or fixed allowance.
The test fixtures contain no operator data.

## Interfaces

- Use [the upstream session case](https://github.com/Sniper7Kills-LLC/claude-plugins/tree/issue-flow--v0.22.2/evals/pm/pm-session-batch) and its fake tracker. Adapt its tool names and criteria evidence to Codex.
- Use [harness facts 19, 30 and 32](../pages/codex-harness.md) for session identity, token counts and the fake forge. Verify compaction events against a recorded rollout before counting them.
- Use the Codex `SessionStart` event with `source=compact` from Feature 03. Retain the spawn guard and its session state.
- RTK 1.4.0 supports `rtk --version` and `rtk init --codex --show`. Check the global and project entries. A registered hook alone does not prove execution.
- Evidence from `rtk init --help` and `rtk hook codex < tests/fixtures/hooks/pre_tool_use_bash.json` on 2027-01-01 shows the Codex option and a rewrite to `rtk git status --short`.

## Edge cases & failures

A missing RTK installation does not block work. The plugin changes no operator files to configure RTK.
A failed command retains its exit status. A filter must preserve machine-readable output and the evidence for a failed check.
Test the role guard, tracker read guard, unattended merge guard and wait sweep with and without RTK.
If evidence for a compaction count is absent, show unknown. A worker checkpoint alone never counts as a compaction.

## Acceptance criteria

- [ ] The fake tracker records the expected label edits, plan comments, one permitted sub-merge and one return for rework. No call reaches a real forge. (FR-context-cost-1, 2)
- [ ] A fixture with 100 input tokens and 80 cached tokens reports 20 uncached tokens. The report identifies the model, revision, settings and calls. (3, 4)
- [ ] A mismatched pair or a quota stop yields no adoption decision. A complete pair reports medians and applies both limits. (5 to 8)
- [ ] A normal batch requires no separate stage read. A revert follows a working link from its condition. (9, 10)
- [ ] A worker can open a draft on either forge with the short lookup. An absent operation sends it to the full reference. (11, 12)
- [ ] The brief selects a project rule first. Without one, routine PR text uses the card and documentation uses the full standard. (13 to 15)
- [ ] An oversized reference or a broken link fails a test. Both generated worker roles use the same lookup. (16, 17)
- [ ] Absent, installed and configured RTK fixtures produce distinct reports. A direct tracker read remains denied after a rewrite. (18 to 20)
- [ ] A one-batch run records the next action and stops. A two-batch run continues without a prompt. (21 to 23)
- [ ] Recovery with a live worker launches no duplicate. A rollout with one compaction and two checkpoints reports one compaction. (24, 25)

## Out of scope

No forced compaction, second output filter, model change, new subscription assumption or change to the default run budget.

## Open questions

None.
