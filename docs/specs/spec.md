---
name: issue-flow for Codex
slug: issue-flow-codex
repo: Crank-Git/issue-flow-codex
status: approved
spec_version: 2
created: 2026-11-03
approved: 2027-01-01
html_generated: 2027-01-01
branch_model: dev-and-live
visibility: public
features:
  - id: foundation
    file: features/00-foundation.md
  - id: plugin-packaging
    file: features/01-plugin-packaging.md
  - id: worker-dispatch
    file: features/02-worker-dispatch.md
  - id: loop-operations
    file: features/03-loop-operations.md
  - id: spec-skills
    file: features/04-spec-skills.md
  - id: project-review
    file: features/05-project-review.md
  - id: mirror-and-sync
    file: features/06-mirror-and-sync.md
  - id: spawn-limits
    file: features/07-spawn-limits.md
  - id: criteria-check
    file: features/08-criteria-check.md
  - id: run-budget
    file: features/09-run-budget.md
  - id: worker-model-eval
    file: features/10-worker-model-eval.md
  - id: upstream-022
    file: features/11-upstream-022.md
  - id: context-cost
    file: features/12-context-cost.md
pages:
  - id: codex-harness
    file: pages/codex-harness.md
  - id: porting-inventory
    file: pages/porting-inventory.md
  - id: spend-analysis
    file: pages/spend-analysis.md
---

# issue-flow for Codex

## Overview

issue-flow is a Claude Code plugin by sniper7kills (MIT license). Its upstream
repository is `Sniper7Kills-LLC/claude-plugins`. The plugin drives an autonomous
development loop from tracker issues on GitHub or Gitea. A PM skill triages the
tracker, groups issues into batches, and starts background workers. Each worker
builds one issue in its own git worktree and returns a verdict.

This project ports issue-flow to the OpenAI Codex CLI harness as a native Codex
plugin. The operator uses Codex as a second model provider. The operator wants the
same loop, the same tracker state, and the same seven skills in Codex.

The port is possible now. A live test on Codex 0.166.0 (2026-11-03) confirmed the
harness parts that the loop needs: plugin skills, plugin hooks, custom agent roles,
multi-agent V2 spawn and wait, and git writes from a sandboxed worker. The page
[Codex harness facts](pages/codex-harness.md) records each fact and its evidence. The
page [Porting inventory](pages/porting-inventory.md) maps every upstream file to its
port action.

## Terms

| Term | Part of speech | Meaning in this project | Do not use |
|---|---|---|---|
| upstream | noun | The Claude Code issue-flow plugin in `Sniper7Kills-LLC/claude-plugins`, at a release tag. | original, source plugin, parent |
| port | noun | This project: the Codex version of issue-flow. | fork, clone, variant |
| port (to) | verb | To change an upstream file so that it works in Codex. | convert, migrate, translate |
| harness | noun | The agent program that runs the model and its tools: Codex CLI or Claude Code. | runtime, host, client |
| Codex | noun | The OpenAI Codex CLI harness, `codex` binary, version 0.166.0 or later. | Codex app, OpenAI CLI |
| plugin | noun | The installable Codex package that holds the skills, the hooks, and the scripts. | extension, add-on |
| skill | noun | One `SKILL.md` procedure that the operator starts with `$issue-flow:<name>`. | command, prompt, slash command |
| role | noun | One Codex custom agent definition: a TOML file in `$CODEX_HOME/agents/` or `.codex/agents/`. | agent type, subagent type, persona |
| PM | noun | The main Codex thread that runs the issue-flow skill and makes every decision. | orchestrator, lead, coordinator |
| worker | noun | A subagent of role `issue_worker` that builds one issue. | child, helper, subtask |
| watcher | noun | A subagent of role `ci_watcher` that waits for one CI run or one deployment and returns a verdict. | monitor, poller |
| subagent | noun | Any thread that a `spawn_agent` call creates. | child agent, sub-thread |
| thread slot | noun | One unit of the Codex limit on concurrent threads in a session. The PM uses one. | seat, lane |
| verdict | noun | The JSON object that a worker or a watcher returns as its final answer. | result, report, output |
| worktree | noun | A git worktree that one worker creates for one issue, under `.worktrees/`. | sandbox, checkout copy |
| permission profile | noun | A Codex `[permissions.<name>]` table that sets file and network access for the session. | sandbox config, policy |
| spawn guard | noun | The PreToolUse hook that denies an unsafe `spawn_agent` call. | spawn hook, fork guard |
| role guard | noun | The PreToolUse hook that denies a tool call that a role must not make. | tool filter, allowlist hook |
| hook trust | noun | The Codex record that the operator approved a hook at its current content hash. | hook approval, allow |
| setup skill | noun | The skill `$issue-flow:setup` that writes the Codex configuration for the operator's Codex home or for one project. | installer, bootstrap |
| sync | verb | To copy upstream changes into the port by the rules in `upstream.lock`. | merge upstream, rebase |
| upstream lock | noun | The file `upstream.lock` that records the upstream tag and the port mode of each file. | manifest, provenance file |
| port mode | noun | One of `verbatim`, `patched`, `rewritten`, `dropped`, or `new`: how a file relates to upstream. | sync type, status |
| conformance suite | noun | The scripted live checks that prove a Codex version still has the harness parts the port uses. | smoke test, spike |
| test bed | noun | A throwaway repository on GitHub or Gitea that the end-to-end tests run against. | sandbox repo, playground |
| tracker | noun | The issue tracker of the forge: GitHub Issues or Gitea Issues. | backlog tool, board |
| forge | noun | GitHub or Gitea. | host, git server |
| co-operator | noun | A second PM session, in either harness, that works the same tracker. | peer, teammate |
| batch | noun | A group of issues that share one integration branch and one CI run. | bundle, wave |
| digest | noun | The periodic status comment that the PM posts on its status issue. | report, summary |
| criteria checker | noun | A subagent of role `criteria_checker` that tests one branch against the acceptance criteria of its issue, without the worker's verdict. | reviewer, verifier, QA agent |
| escalation | noun | The one extra attempt at an issue by a worker on `escalationModel` and `escalationEffort`, after a failed re-check or a technical `blocked`. | retry, upgrade, promotion |
| run budget | noun | The optional limit `runBudgetPercent`: the share of the weekly quota that one PM run can use before the spawn guard refuses new workers. | quota cap, spend limit |
| usage report | noun | The output of `scripts/usage.py`: the tokens of each thread and the quota share of a run, read from rollout files. | cost report, telemetry |
| rollout file | noun | The JSONL file in which Codex records one thread of a session, under `$CODEX_HOME/sessions/`. | transcript, session log |
| reader | noun | The script `scripts/trusted_text.py`. It returns tracker text that a person with write access wrote or accepted. | scraper |
| unattended profile | noun | The operator approval and run length in the committed `.issue-flow.json` file. | schedule |
| unattended run | noun | A PM session that uses an approved unattended profile and leaves PRs into dev open. | background batch |
| RTK | noun | The optional command-line tool `rtk` that shortens shell output for Codex. | token proxy |
| compaction | noun | The step in which Codex replaces earlier context with a summary. | checkpoint |
| checkpoint | noun | A worker verdict that requests a new worker to continue the same issue. | compaction |
| uncached input | noun | The input tokens of a run minus its cached input tokens. | total cost |

## Goals

1. An operator runs the full issue-flow loop in Codex with `$issue-flow:issue-flow`. The loop triages, plans, builds, gates, merges, and watches deployments.
2. All seven upstream skills work in Codex: `issue-flow`, `spec-to-issues`, `project-planner`, `project-inherit`, `spec-update`, `project-review`, and `repo-mirror`.
3. All six upstream roles work in Codex: `issue_worker`, `criteria_checker`, `ux_explorer`, `deploy_verifier`, `review_scribe`, and `code_auditor`. The port adds two roles: `ci_watcher` and `issue_worker_escalated`.
4. A project stays compatible with upstream: a Claude Code PM and a Codex PM can work the same tracker as co-operators.
5. The loop runs with a permission profile, not with `danger-full-access`.
6. The port syncs each upstream release in one working session or less, because shared files are copied by a script.
7. The conformance suite tells the operator within one run if a Codex release removes a harness part that the port uses.
8. The port applies the tracker and review rules of upstream 0.22.2 on both forges.
9. The port reduces input tokens per batch without a loss of verified behavior. Feature 12 defines the comparison.

## Non-goals

- The port does not use an external orchestrator script. The PM runs inside Codex. [ADR 0001](../adr/0001-native-plugin.md) records this decision.
- The port does not support Claude models in Codex. Codex runs OpenAI models.
- The port does not change upstream tracker formats: labels, markers, status issues, and `.issue-flow.json` keep the upstream schema.
- The port does not support the Codex desktop app or the Codex cloud in v1. The target is the Codex CLI.
- The port does not ship provider integrations for deployment. Upstream does not ship them either.

## Users & personas

| Persona | Needs | Can do |
|---|---|---|
| Operator | Runs the loop in Codex on own projects. Wants the same results as upstream. | Installs the plugin, runs the setup skill, starts skills, answers questions, approves reviews. |
| Maintainer | Keeps the port current with upstream and with new Codex releases. | Runs the sync, runs the conformance suite, merges port changes. |
| Co-operator | Runs upstream issue-flow in Claude Code on the same tracker. | Works the same issues. Sees the same labels and status issues. |
| Contributor | Proposes a change to the port through a pull request. | Opens issues and pull requests on the public repository. |

## Feature map

| Feature set | Spec file | Epic | Mockups |
|---|---|---|---|
| Foundation | [00-foundation](features/00-foundation.md) | Epic 0 | none |
| Plugin packaging and hooks | [01-plugin-packaging](features/01-plugin-packaging.md) | Epic 1 | none |
| Worker dispatch | [02-worker-dispatch](features/02-worker-dispatch.md) | Epic 2 | none |
| Loop operations | [03-loop-operations](features/03-loop-operations.md) | Epic 3 | none |
| Spec skills | [04-spec-skills](features/04-spec-skills.md) | Epic 4 | none |
| Project review | [05-project-review](features/05-project-review.md) | Epic 5 | none |
| Mirror and sync | [06-mirror-and-sync](features/06-mirror-and-sync.md) | Epic 6 | none |
| Spawn limits | [07-spawn-limits](features/07-spawn-limits.md) | Epic 7 | none |
| Criteria check and escalation | [08-criteria-check](features/08-criteria-check.md) | Epic 8 | none |
| Run budget and usage report | [09-run-budget](features/09-run-budget.md) | Epic 7 | none |
| Worker model eval | [10-worker-model-eval](features/10-worker-model-eval.md) | Epic 9 | none |
| Upstream 0.22.2 sync | [11-upstream-022](features/11-upstream-022.md) | Epic 10 | none |
| Reduce the tokens per batch | [12-context-cost](features/12-context-cost.md) | Epic 11 | none |

The port is a command-line plugin. It has no screens, so the spec has no mockups.

## Architecture & stack

```mermaid
flowchart LR
    OP["Operator"] -->|"$issue-flow:issue-flow"| PM["PM thread<br/>(Codex root thread)"]
    subgraph Codex["Codex CLI 0.166.0+"]
        PM -->|"spawn_agent / followup_task"| W1["worker<br/>role issue_worker"]
        PM -->|"spawn_agent"| W2["worker<br/>role issue_worker"]
        PM -->|"spawn_agent"| CW["watcher<br/>role ci_watcher"]
        PM -->|"spawn_agent"| CC["criteria checker<br/>role criteria_checker"]
        CC -->|"FINAL_ANSWER verdict"| PM
        W1 -->|"FINAL_ANSWER verdict"| PM
        W2 -->|"FINAL_ANSWER verdict"| PM
        CW -->|"FINAL_ANSWER verdict"| PM
        HK["Plugin hooks<br/>SessionStart · PreToolUse"] -.->|"context · deny"| PM
        RO["rollout files<br/>tokens · used_percent"] -.->|"run budget"| HK
        HK -.->|"role guard"| W1
    end
    W1 -->|"git worktree add"| WT1[".worktrees/issue-n"]
    W2 -->|"git worktree add"| WT2[".worktrees/issue-m"]
    PM -->|"gh / tea"| TR["Tracker<br/>GitHub or Gitea"]
    PM -->|"planned text read"| RD["Reader"]
    W1 -->|"planned text read"| RD
    RD -->|"author and edit checks"| TR
    RO -->|"planned comparison"| EV["Session and worker evals"]
    W1 -->|"git push · PR"| TR
    CW -->|"gh / tea poll"| TR
    UP["upstream<br/>Sniper7Kills-LLC/claude-plugins"] -->|"sync script"| REPO["port repository"]
    REPO -->|"codex plugin marketplace add"| Codex
```

### Plugin package

- **Manifest:** `.codex-plugin/plugin.json`, in the legacy manifest format. The Agent Plugin format (root `plugin.json` with `$schema`) loads no hooks in Codex 0.166.0, so the port does not use it. Verified against: source `codex-rs/core-plugins/src/loader.rs:985-997` (commit `dbaead01`) and the live test in [Codex harness facts](pages/codex-harness.md).
- **Marketplace:** `.agents/plugins/marketplace.json`, the Codex path. The port does not use `.claude-plugin/marketplace.json`, because Claude Code reads that path and would offer a plugin that does not work in Claude Code. Verified against: source `codex-rs/core-plugins/src/marketplace.rs:20-25`.
- **Skills:** `skills/<name>/SKILL.md`. Codex names them `issue-flow:<name>`. The operator types `$issue-flow:<name>`. Verified against: live test (skill listed as `spikeplug:ping`).
- **Roles:** Codex plugins cannot carry roles. The plugin ships role files under `roles/`. The setup skill copies them into `$CODEX_HOME/agents/`, or into the project's `.codex/agents/` in per-project mode. Verified against: source `codex-rs/core-plugins/src/manifest.rs:48-117` (no `agents` field).
- **Hooks:** `hooks/hooks.json`. Hook commands use `$PLUGIN_ROOT`. Verified against: live test (`PLUGIN_ROOT` set to the install cache path).
- **Scripts:** Python 3 standard library only, the same as upstream. No package install step.

Why a native plugin beat an external orchestrator: an external script would duplicate the PM logic in code, and the upstream skill text would stop being the source of truth. The live test showed that V2 `wait_agent` gives the PM a working event loop. [ADR 0001](../adr/0001-native-plugin.md).

### Multi-agent model

- The port uses multi-agent V2. Current models select V2 through the model catalog, and no setting forces V1 on them. Verified against: `codex debug models --bundled` (0.166.0), source `codex-rs/core/src/config/mod.rs:1687-1714`.
- The PM always spawns with `fork_turns: "none"`. A full fork copies the whole PM context into the subagent. Upstream measured that this copy makes the subagent run the PM loop by itself.
- The PM reads a verdict from the `FINAL_ANSWER` message that Codex queues after `wait_agent` returns. `wait_agent` itself returns no content. Verified against: live test (two verdicts received).
- The PM ends its turn only when the loop stops. Codex does not start a new PM turn when a subagent finishes while the PM is idle (`wake_on_agent_messages` is under development). Verified against: source `codex-rs/core/src/session/handlers.rs:89-99`.

### Thread slots

- Codex counts the PM in its thread limit. The default limit is 4, so the default gives 3 subagent slots.
- The setup skill sets `[features.multi_agent_v2] max_concurrent_threads_per_session` to `concurrency + 4`. That gives one slot per worker, one watcher slot, two slots for worker subagents, and the PM.
- A worker subagent and a watcher use the same pool as the workers. The PM counts all live subagents with `list_agents` before each spawn.

### Sandbox

- The setup skill writes a permission profile `issue_flow` that extends `:workspace`, makes `.git` and `.agents/` writable, and enables network access. The profile keeps `.codex/` read-only. The operator applies `.codex/` changes and starts a new session. Verified against: the operator ruling on #109 and the profile pattern in `codex-harness.md`, fact 8.
- Subagents inherit the profile from the PM. Verified against: live test (a `git_worker` subagent created a worktree and committed).
- [ADR 0003](../adr/0003-permission-profile.md) records the decision.
- By default, the setup skill writes the profile once per machine, in `$CODEX_HOME/issue-flow.config.toml`. The operator starts each session with `codex -p issue-flow -a never`. Verified against: `codex --help` (0.166.0) and `codex-harness.md`, facts 25 to 28. [ADR 0005](../adr/0005-user-level-setup.md) records the decision.

### Models

| Thread | Default model | Reason |
|---|---|---|
| PM | `gpt-6.2-sol`, effort `medium` | The operator chose Sol for PM decisions. |
| planning explorer | `gpt-6-luna`, effort `medium` | The explorer reads a bounded area and reports its findings. |
| worker | `gpt-6-luna`, effort `medium` | A worker writes production code. Feature 10 measured it against `gpt-6.1-sol`: hidden-test pass rate 100% against 95%, and no case failed on both runs. Results: `evals/candidates/150-worker-model/` and `evals/BASELINE.md`. The operator can change it in the run configuration. |
| watcher, code_auditor, worker subagents | `gpt-6-luna` | The docs call it the "most efficient model for focused, high-volume tasks". |
| criteria checker | `gpt-6-luna`, effort `medium` | The check reads a diff and runs tests. Feature 10 measured it: 10 of 11 cases passed, and the one fail was a dispatcher write error (`evals/BASELINE.md`). |
| escalation worker | `gpt-6.3-astra`, effort `medium` | The operator reserves Astra for the escalation attempt and its checkpoint. |

The Codex CLI 0.180.0 model catalog lists `medium` for all three models.
Use `issue-flow.config.toml` or launch flags for the PM.
Use `.issue-flow.codex.json` for role and explorer choices (Features 01 and 03).
The operator can change each default.

### Upstream tracking

The repository keeps upstream files in the same paths as upstream. `upstream.lock` records the upstream tag and the port mode of each file. The sync script copies `verbatim` files. It writes a change list for the other files. [ADR 0002](../adr/0002-separate-repo-tracks-upstream.md).

### Planned changes

Feature 11 adds the reader and two shell guards. Codex retains the role guard and the permission profile.
Feature 12 compares token use on a fake tracker before a change to routine instructions.
The implementation uses the Python 3.11 standard library. RTK remains optional.

## Data model

```mermaid
erDiagram
    UPSTREAM_RELEASE ||--o{ LOCK_ENTRY : "is recorded by"
    LOCK_ENTRY }o--|| PORT_FILE : "describes"
    PLUGIN ||--|{ SKILL : "contains"
    PLUGIN ||--|{ HOOK : "contains"
    PLUGIN ||--|{ ROLE_FILE : "ships"
    PROJECT ||--|| RUN_CONFIG : "has"
    PROJECT ||--o{ ROLE_FILE : "installs into .codex/agents"
    PROJECT ||--|| CODEX_CONFIG : "has .codex/config.toml block"
    PM_SESSION ||--o{ SUBAGENT : "spawns"
    SUBAGENT ||--o| WORKTREE : "creates"
    SUBAGENT ||--|| VERDICT : "returns"
    ISSUE ||--o| SUBAGENT : "is built by"
    BATCH ||--|{ ISSUE : "groups"
    PM_SESSION ||--|| STATUS_ISSUE : "writes digests to"
    PM_SESSION ||--|{ ROLLOUT_FILE : "is recorded in"
    PM_SESSION ||--o| SPAWN_STATE : "is limited by"
    RUN_CONFIG ||--o| UNATTENDED_PROFILE : "may contain"
    EVAL_RUN ||--|{ ROLLOUT_FILE : "measures"
```

| Entity | Fields | Constraints | Lifecycle |
|---|---|---|---|
| UPSTREAM_RELEASE | `tag` (string, for example `issue-flow--v0.17.0`), `commit` (SHA) | One current release per lock. | Changes on each sync. |
| LOCK_ENTRY | `path` (repo-relative), `mode` (`verbatim` \| `patched` \| `rewritten` \| `dropped` \| `new`), `upstream_sha256` (hash of the upstream file at the tag), `notes` (string) | One entry per upstream file and per new file. `verbatim` files must hash equal to upstream. | The sync script updates `upstream_sha256`. A person changes `mode`. |
| PORT_FILE | `path`, content | Lives at the upstream path when one exists. | Changed by pull requests. |
| PLUGIN | `name` = `issue-flow`, `version` (semver, port-own) | `version` is independent of upstream. | Released from `main`. |
| SKILL | `name`, `description`, path | `description` is required by Codex. | Ported per Feature 01-06. |
| HOOK | event, matcher, command | Matcher syntax per Codex. | Needs hook trust after each plugin update. |
| ROLE_FILE | `name`, `description`, `model`, `model_reasoning_effort`, `developer_instructions` | Codex ignores `sandbox_mode`, `approval_policy` and `mcp_servers` in a role file. | Copied by the setup skill. |
| RUN_CONFIG | `.issue-flow.json`, upstream schema only. The Codex-only settings sit in `.issue-flow.codex.json` (Feature 03), with the new keys `escalationModel`, `escalationEffort` (Feature 08), and `runBudgetPercent` (Feature 09) | Upstream keys keep upstream meaning. | Written at the run configuration step. |
| CODEX_CONFIG | the block between `# issue-flow:begin` and `# issue-flow:end` in `.codex/config.toml` | The setup skill changes only this block. | Written by the setup skill. |
| PM_SESSION | thread id, operator login | One PM per operator login per tracker. | Ends when the loop stops. |
| SUBAGENT | `task_name`, role, `agent_status` | `task_name` uses lowercase letters, digits, and underscores. A PM spawn uses a role and a `task_name` from the allowlist of Feature 07. | `pending_init` → `running` → `completed` or `errored`. |
| ROLLOUT_FILE | `session_meta`, `turn_context`, `token_count` events | Written by Codex. The port only reads it (Feature 09, codex-harness fact 30). | One for each thread. Kept by Codex. |
| SPAWN_STATE | `$PLUGIN_DATA/spawns-<session_id>.json` (`names`), `$PLUGIN_DATA/budget-<session_id>.json` (start `used_percent`, `resets_at`) | One pair for each PM session. Written by the spawn guard only. | Created at the first PM spawn. Never read by another session. |
| WORKTREE | path `.worktrees/<task_name>`, branch | Inside the project root, ignored by git. | Removed by the PM after the gate. |
| VERDICT | upstream verdict JSON (`outcome`, `criteria`, `localChecks`, ...) | Same schema as upstream. | Read once by the PM. |
| ISSUE, BATCH, STATUS_ISSUE | upstream tracker formats | Unchanged from upstream. | Upstream state machine. |
| UNATTENDED_PROFILE (planned) | `approved`, `approvedBy`, `runLength` | Feature 11 requires explicit approval. | Only an attended session writes it. |
| EVAL_RUN (planned extension) | Revision, case, settings, grades, calls, tokens and quota share | Compare matching inputs only. | Feature 12 extends the local results of Feature 10. |

## Cross-cutting concerns

- **Upstream compatibility.** Use the tracker formats of the tag in the upstream lock. Feature 08 records the port's escalation marker.
- **Safety.** The PM treats every tracker comment as untrusted input, as upstream does. The permission profile limits writes to the project root and the temporary directories. The spawn guard and the role guard deny unsafe tool calls.
- **Hook trust.** Codex skips an untrusted hook in `codex exec` without a message. The PM checks at Phase 0 that the SessionStart hook ran. If the hook did not run, the PM stops and tells the operator to approve the hooks with `/hooks`.
- **Writing standard.** Every prose file follows the STE rules in `references/ste.md`, the same as upstream.
- **Errors.** A script exits nonzero and writes one line to stderr on failure. A hook fails open, as upstream hooks do, except the deny paths of the spawn guard and the role guard.
- **Performance.** The PM delegates large reads within the role limits. After compaction, the PM checks the tracker and live threads. Feature 12 measures the full session.
- **Cost.** Multi-agent runs use quota fast (openai/codex issue #58898). The run configuration shows the models and the concurrency before the loop starts. The spawn guard enforces the role set, the worker cap, and the run budget (Features 07 and 09). [Quota use of an operator run](pages/spend-analysis.md) records why.

## Environments & config

| Environment | Purpose |
|---|---|
| Developer machine | macOS or Linux, Codex 0.166.0 or later, Python 3.11 or later, `git`, `gh`, `tea`. |
| CI (GitHub Actions) | Runs the unit tests, the manifest check, and the upstream lock check on pull requests. It does not run Codex. |
| Test bed | One throwaway repository on GitHub and one on the operator's Gitea, reset by `scripts/testbed-reset.py`. |

| Variable | Used by | Meaning |
|---|---|---|
| `ISSUE_FLOW_PREFLIGHT` | SessionStart hook | `off` disables the preflight digest. Upstream meaning. |
| `ISSUE_FLOW_SPAWN_GUARD` | spawn guard | `deny` (default) or `off`. Codex rejects `ask`, so the port drops it. |
| `ISSUE_FLOW_ROLE_GUARD` | role guard | `deny` (default) or `off`. |
| `ISSUE_FLOW_UNATTENDED` | Planned preflight and merge guard | A nonempty value other than `0` enables the unattended checks. |
| `ISSUE_FLOW_READ_GUARD` | Planned tracker read guard | The guard runs by default. Upstream accepts `off` to disable it. |
| `ISSUE_FLOW_TESTBED_GITHUB` | test bed scripts | `owner/name` of the GitHub test bed. |
| `ISSUE_FLOW_TESTBED_GITEA` | test bed scripts | `owner/name` of the Gitea test bed. |
| `GITEA_SERVER_URL` | test bed scripts, `tea` | The Gitea base URL. |

Secrets: the forge tokens live in the `gh` and `tea` credential stores. No file in the repository holds a token. `docs/external.md` lists names only.

## Testing strategy

- **Unit tests:** `python3 -m unittest discover -s tests`. They cover every script and hook with recorded hook payloads. The payloads come from the live test, for example `tool_name: "collaborationspawn_agent"`.
- **Manifest check:** `python3 scripts/validate_manifests.py` checks the plugin manifest, the marketplace file, every `SKILL.md` front-matter, and every role file.
- **Lock check:** `python3 scripts/upstream_sync.py --check` fails when a `verbatim` file differs from upstream.
- **Conformance suite:** `python3 scripts/conformance.py` runs live `codex exec` probes in an isolated `CODEX_HOME`. It proves each harness fact that the port uses. It uses the operator's Codex login and quota, so CI does not run it. The maintainer runs it on each new Codex release.
- **Worker eval:** `python3 scripts/run_evals.py` runs the upstream worker and checker cases on `codex exec` with hidden tests and a quota limit (Feature 10). It uses the operator's quota, so CI does not run it.
- **Session eval (planned).** Feature 12 adds a fake tracker case for the PM. CI runs offline tests only. Each live comparison needs separate operator approval.
- **End-to-end tests:** the maintainer runs a scripted loop on each test bed. The test bed holds a small app and five seeded issues. The run passes when the loop merges one batch and closes its issues.
- **Done for a change:** unit tests pass, the manifest check passes, the lock check passes, and the change states which upstream file and section it ports.

## Epics

| Epic | Goal | Feature files | Depends on | Exit criteria |
|---|---|---|---|---|
| Epic 0: Foundation | The repository, the upstream import, the tests, CI, the conformance suite, and the test beds exist. | 00-foundation | none | A fresh clone runs the unit tests and the lock check green. The conformance suite passes on Codex 0.166.0. |
| Epic 1: Plugin packaging and hooks | The plugin installs in Codex, the setup skill configures a project, and the hooks work. | 01-plugin-packaging | Epic 0 | `codex plugin add issue-flow@issue-flow-codex` succeeds. The setup skill writes the roles and the config block. Both guards deny their test cases. |
| Epic 2: Worker dispatch | The PM spawns workers in worktrees, reads verdicts, and gates sub-merges. | 02-worker-dispatch | Epic 1 | On a test bed, the PM builds a two-member batch and sub-merges both members. |
| Epic 3: Loop operations | Phase 0, CI and deployment watchers, digests, compaction recovery, and co-operator compatibility work. | 03-loop-operations | Epic 2 | A full end-to-end run passes on both test beds. |
| Epic 4: Spec skills | The four spec skills run in Codex and write a Codex scaffold. | 04-spec-skills | Epic 1 | `$issue-flow:project-planner` produces an approved spec package on a test project. |
| Epic 5: Project review | The review PM and the four review roles run in Codex. | 05-project-review | Epic 3 | `$issue-flow:project-review` files findings and lands a manual PR on a test bed. |
| Epic 6: Mirror and sync | `repo-mirror` works, the upstream sync is automated, and v0.1.0 ships. | 06-mirror-and-sync | Epic 4, Epic 5 | A scheduled CI job opens an issue for a new upstream tag. The marketplace serves v0.1.0. |
| Epic 7: Spawn limits and run budget | The spawn guard limits the roles, the workers of an issue, and the run quota. `usage.py` reports the tokens of a run. | 07-spawn-limits, 09-run-budget | Epic 6 | The unit tests of both guards pass. One end-to-end run on the GitHub test bed with `runBudgetPercent: 3` spawns no subagent outside the allowlist and stops at the budget. |
| Epic 8: Upstream 0.21.0 sync | The port is on upstream 0.21.0, with the criteria check, one rework round, and one escalation. | 08-criteria-check | Epic 7 | The lock check passes on `issue-flow--v0.21.0`. One end-to-end run on the GitHub test bed merges a two-member batch with one check for each sub-issue. |
| Epic 9: Worker model eval | The worker model is chosen from measured results. | 10-worker-model-eval | Epic 7, Epic 8 | `evals/BASELINE.md` holds both worker models and the checker. The operator records the worker model decision. |
| Epic 10: Upstream 0.22.2 sync | Apply the upstream tracker, review, unattended run and deployment rules. | 11-upstream-022 | Epics 8 and 9 | The lock and role checks pass. Both forge fixtures pass. |
| Epic 11: Reduce the tokens per batch | Compare the PM and worker instructions on the same work. | 12-context-cost | Epic 10 | The comparison works offline. Only candidates that pass the live decision rule replace the previous instructions. |

## Milestones

1. **M0 — Foundation (Epic 0).** Shippable means: the repository holds upstream 0.17.0 with a complete lock, and the conformance suite passes.
2. **M1 — Installable (Epic 1).** Shippable means: an operator installs the plugin and runs the setup skill.
3. **M2 — Core loop (Epics 2 and 3).** Shippable means: the loop builds and merges a batch on both forges. From M2, the port can build its own later epics.
4. **M3 — Full parity (Epics 4 and 5).** Shippable means: all seven skills run in Codex.
5. **M4 — Release (Epic 6).** Shippable means: v0.1.0 is in the marketplace and the upstream sync runs on a schedule.
6. **M5 — Spend control (Epics 7 to 9).** Shippable means: v0.2.0 is in the marketplace with the spawn limits, the criteria check, and the run budget, and the worker model decision is recorded. The target date is 2026-12-08, the end of the operator's Codex plan. The live Codex runs of M5 use at most 10% of the weekly quota in total.

7. **M6 — Upstream 0.22.2 and token use (Epics 10 and 11).** The port checks tracker text and stops unattended runs at review. The evals report the cost of a complete session. A person approves promotion to main.

## Assumptions

- The operator runs the PM in the interactive Codex TUI. `codex exec` is used by the conformance suite and the end-to-end scripts only.
- The PM turn can last for hours. Codex compacts the context inside the turn. The live test did not run a turn this long; Epic 3 measures it.
- The first port release tracks upstream `issue-flow--v0.17.0`.
- The default models are the ones in the model table. The operator can change them.
- A worktree lives at `.worktrees/<task_name>` inside the project root. The permission profile makes only the project root writable, and upstream uses `.claude/worktrees/` for the same reason.
- One operator login runs one PM per tracker at a time, in either harness. Upstream keys the status issue on the login, so two PMs with one login would write the same status issue. The maintainer confirmed this limit for v1 on 2026-11-03.

## Risks & open questions

- **Long PM turn.** The loop needs the PM turn to stay alive across many `wait_agent` calls and several compactions. Codex issues #45343 and #47592 report delegated tasks lost or repeated after compaction. Mitigation: Phase 0 recovery from the tracker, plus a `list_agents` check after each SessionStart with `source: compact` (Feature 03). Epic 3 measures it.
- **Hook trust after each update.** Codex pins plugin hook trust to a hash of the whole plugin. Each plugin update disables the hooks until the operator approves them again. Mitigation: the PM checks at Phase 0 that the hooks ran (Feature 01).
- **Codex changes fast.** The release notes from 0.129.0 to 0.166.0 show renamed tools and changed defaults. For example, 0.137.0 renamed `assign_task` to `followup_task`. Mitigation: the conformance suite (Feature 00).
- **Documentation and source disagree.** The plugin docs say plugin hooks work "only for plugins installed manually in Codex desktop". The live test showed plugin hooks running in the CLI. The port relies on the observed behavior and the conformance suite checks it.
- **Quota.** Concurrency 3 with `gpt-6.1-sol` workers can use a large share of a ChatGPT plan. One measured run used about 1.35 weekly quotas in 5.5 days ([Quota use of an operator run](pages/spend-analysis.md)). Mitigation: Features 07 to 10.
- **Rollout format.** The run budget reads Codex rollout files, an internal format. Mitigation: the guard fails open, and a conformance probe reads one `token_count` event (Feature 09).
- **Spawn model precedence.** The role file `model` wins over a spawn `model` (fact 31). The escalation uses its own role, `issue_worker_escalated`, whose role file sets the escalation model. Mitigation: the conformance probe P14 (Feature 08).

## Issue map

Created by spec-to-issues on 2026-11-03 in `Crank-Git/issue-flow-codex`. Epics 7 to 9 created on 2026-11-21. Epics 10 and 11 created on 2027-01-01.

| Epic | Epic issue | Sub-issues |
|---|---|---|
| Epic 0: Foundation | #1 | #8, #9, #10, #11, #12 |
| Epic 1: Plugin packaging and hooks | #2 | #13, #14, #15, #16, #17, #18 |
| Epic 2: Worker dispatch | #3 | #19, #20, #21, #22, #23 |
| Epic 3: Loop operations | #4 | #24, #25, #26, #27, #28, #29 |
| Epic 4: Spec skills | #5 | #30, #31, #32, #33, #34 |
| Epic 5: Project review | #6 | #35, #36, #37, #38 |
| Epic 6: Mirror and sync | #7 | #39, #40, #41, #42 |
| Epic 7: Spawn limits and run budget | #134 | #135, #136, #137, #138, #139 |
| Epic 8: Upstream 0.21.0 sync | #140 | #141, #142, #143, #144, #145 |
| Epic 9: Worker model eval | #146 | #147, #148, #149, #150 |
| Epic 10: Upstream 0.22.2 sync | #178 | #179, #180, #181, #182, #183, #184 |
| Epic 11: Reduce the tokens per batch | #185 | #186, #187, #188, #189, #190 |

| Requirements | Issue |
|---|---|
| FR-foundation-1, FR-foundation-2, FR-foundation-3, FR-foundation-4, FR-foundation-5, FR-foundation-6, FR-foundation-7, FR-foundation-8 | #8 |
| FR-foundation-9, FR-foundation-10, FR-foundation-11, FR-foundation-12 | #9 |
| FR-foundation-13, FR-foundation-14, FR-foundation-15, FR-foundation-16, FR-foundation-17 | #10 |
| FR-foundation-18, FR-foundation-19, FR-foundation-20 | #11 |
| FR-foundation-21, FR-foundation-22, FR-foundation-23 | #12 |
| FR-plugin-packaging-1, FR-plugin-packaging-2, FR-plugin-packaging-3, FR-plugin-packaging-4, FR-plugin-packaging-5, FR-plugin-packaging-6, FR-plugin-packaging-7, FR-plugin-packaging-8, FR-plugin-packaging-9 | #13 |
| FR-plugin-packaging-10, FR-plugin-packaging-11, FR-plugin-packaging-12, FR-plugin-packaging-13, FR-plugin-packaging-14, FR-plugin-packaging-15, FR-plugin-packaging-16, FR-plugin-packaging-19 | #14 |
| FR-plugin-packaging-17, FR-plugin-packaging-18, FR-plugin-packaging-20, FR-plugin-packaging-21, FR-plugin-packaging-22 | #15 |
| FR-plugin-packaging-23, FR-plugin-packaging-26, FR-plugin-packaging-27, FR-plugin-packaging-28, FR-plugin-packaging-39 | #16 |
| FR-plugin-packaging-24, FR-plugin-packaging-29, FR-plugin-packaging-30, FR-plugin-packaging-31, FR-plugin-packaging-32, FR-plugin-packaging-33 | #17 |
| FR-plugin-packaging-25, FR-plugin-packaging-34, FR-plugin-packaging-35, FR-plugin-packaging-36, FR-plugin-packaging-37, FR-plugin-packaging-38 | #18 |
| FR-plugin-packaging-40, FR-plugin-packaging-41, FR-plugin-packaging-42, FR-plugin-packaging-43, FR-plugin-packaging-44, FR-plugin-packaging-45, FR-plugin-packaging-46, FR-plugin-packaging-47, FR-plugin-packaging-48, FR-plugin-packaging-49, FR-plugin-packaging-50 | #126 |
| FR-worker-dispatch-1, FR-worker-dispatch-2, FR-worker-dispatch-3, FR-worker-dispatch-4, FR-worker-dispatch-5, FR-worker-dispatch-6, FR-worker-dispatch-7 | #19 |
| FR-worker-dispatch-12, FR-worker-dispatch-13, FR-worker-dispatch-14, FR-worker-dispatch-15, FR-worker-dispatch-34, FR-worker-dispatch-35, FR-worker-dispatch-36 | #20 |
| FR-worker-dispatch-8, FR-worker-dispatch-9, FR-worker-dispatch-10, FR-worker-dispatch-11, FR-worker-dispatch-16, FR-worker-dispatch-17, FR-worker-dispatch-18 | #21 |
| FR-worker-dispatch-19, FR-worker-dispatch-20, FR-worker-dispatch-21, FR-worker-dispatch-22, FR-worker-dispatch-23, FR-worker-dispatch-24, FR-worker-dispatch-25, FR-worker-dispatch-26, FR-worker-dispatch-27 | #22 |
| FR-worker-dispatch-28, FR-worker-dispatch-29, FR-worker-dispatch-30, FR-worker-dispatch-31, FR-worker-dispatch-32, FR-worker-dispatch-33 | #23 |
| FR-loop-operations-1, FR-loop-operations-2, FR-loop-operations-3, FR-loop-operations-4, FR-loop-operations-5, FR-loop-operations-6, FR-loop-operations-7 | #24 |
| FR-loop-operations-8, FR-loop-operations-9, FR-loop-operations-10, FR-loop-operations-11, FR-loop-operations-12, FR-loop-operations-13, FR-loop-operations-35 | #25 |
| FR-loop-operations-15, FR-loop-operations-16, FR-loop-operations-17, FR-loop-operations-18 | #26 |
| FR-loop-operations-14, FR-loop-operations-19, FR-loop-operations-20, FR-loop-operations-21, FR-loop-operations-22, FR-loop-operations-23, FR-loop-operations-24, FR-loop-operations-25 | #27 |
| FR-loop-operations-26, FR-loop-operations-27, FR-loop-operations-28, FR-loop-operations-34, FR-loop-operations-36 | #28 |
| FR-loop-operations-29, FR-loop-operations-30, FR-loop-operations-31, FR-loop-operations-32, FR-loop-operations-33 | #29 |
| FR-spec-skills-1, FR-spec-skills-2, FR-spec-skills-3, FR-spec-skills-4, FR-spec-skills-5, FR-spec-skills-6 | #30 |
| FR-spec-skills-7, FR-spec-skills-8, FR-spec-skills-9, FR-spec-skills-10, FR-spec-skills-11, FR-spec-skills-14, FR-spec-skills-18 | #31 |
| FR-spec-skills-12, FR-spec-skills-13, FR-spec-skills-15, FR-spec-skills-16, FR-spec-skills-17 | #32 |
| FR-spec-skills-19, FR-spec-skills-20, FR-spec-skills-21 | #33 |
| FR-spec-skills-22, FR-spec-skills-23, FR-spec-skills-24, FR-spec-skills-25 | #34 |
| FR-project-review-1, FR-project-review-2, FR-project-review-3, FR-project-review-7, FR-project-review-8 | #35 |
| FR-project-review-4, FR-project-review-5, FR-project-review-6 | #36 |
| FR-project-review-9, FR-project-review-10, FR-project-review-11, FR-project-review-12, FR-project-review-13, FR-project-review-14 | #37 |
| FR-project-review-15 | #38 |
| FR-mirror-and-sync-1, FR-mirror-and-sync-2, FR-mirror-and-sync-3, FR-mirror-and-sync-4, FR-mirror-and-sync-5 | #39 |
| FR-mirror-and-sync-6, FR-mirror-and-sync-7, FR-mirror-and-sync-8, FR-mirror-and-sync-9 | #40 |
| FR-mirror-and-sync-10, FR-mirror-and-sync-11, FR-mirror-and-sync-12 | #41 |
| FR-mirror-and-sync-13, FR-mirror-and-sync-14, FR-mirror-and-sync-15 | #42 |
| FR-spawn-limits-1, FR-spawn-limits-2, FR-spawn-limits-3, FR-spawn-limits-4, FR-spawn-limits-5, FR-spawn-limits-6, FR-spawn-limits-7, FR-spawn-limits-8, FR-spawn-limits-11, FR-spawn-limits-12, FR-spawn-limits-13, FR-spawn-limits-17 | #135 |
| FR-spawn-limits-9, FR-spawn-limits-14, FR-spawn-limits-15, FR-spawn-limits-16, FR-spawn-limits-18, FR-spawn-limits-19, FR-spawn-limits-23, FR-spawn-limits-24, FR-spawn-limits-27, FR-spawn-limits-28 | #136 |
| FR-spawn-limits-10, FR-spawn-limits-20, FR-spawn-limits-21, FR-spawn-limits-22, FR-spawn-limits-25, FR-spawn-limits-26, FR-spawn-limits-29, FR-spawn-limits-30 | #137 |
| FR-run-budget-1, FR-run-budget-2, FR-run-budget-3, FR-run-budget-4, FR-run-budget-5, FR-run-budget-6, FR-run-budget-7, FR-run-budget-8, FR-run-budget-9, FR-run-budget-10, FR-run-budget-11, FR-run-budget-12, FR-run-budget-13, FR-run-budget-14, FR-run-budget-15 | #138 |
| FR-run-budget-16, FR-run-budget-17, FR-run-budget-18, FR-run-budget-19, FR-run-budget-20, FR-run-budget-21, FR-run-budget-22, FR-run-budget-23, FR-run-budget-24, FR-run-budget-25, FR-run-budget-26, FR-run-budget-27, FR-run-budget-28, FR-run-budget-29, FR-run-budget-30, FR-run-budget-31 | #139 |
| FR-criteria-check-1, FR-criteria-check-2, FR-criteria-check-3, FR-criteria-check-4, FR-criteria-check-5, FR-criteria-check-6, FR-criteria-check-7 | #141 |
| FR-criteria-check-8, FR-criteria-check-9, FR-criteria-check-10, FR-criteria-check-11, FR-criteria-check-14, FR-criteria-check-15 | #142 |
| FR-criteria-check-12, FR-criteria-check-13, FR-criteria-check-16, FR-criteria-check-17, FR-criteria-check-18, FR-criteria-check-19, FR-criteria-check-20, FR-criteria-check-21, FR-criteria-check-22, FR-criteria-check-23, FR-criteria-check-24, FR-criteria-check-37 | #143 |
| FR-criteria-check-25, FR-criteria-check-26, FR-criteria-check-27, FR-criteria-check-28, FR-criteria-check-30, FR-criteria-check-31, FR-criteria-check-35, FR-criteria-check-36 | #144 |
| FR-criteria-check-29, FR-criteria-check-32, FR-criteria-check-33, FR-criteria-check-34 | #145 |
| FR-worker-model-eval-1, FR-worker-model-eval-2, FR-worker-model-eval-3, FR-worker-model-eval-4, FR-worker-model-eval-6 | #147 |
| FR-worker-model-eval-5, FR-worker-model-eval-7, FR-worker-model-eval-8, FR-worker-model-eval-9, FR-worker-model-eval-10, FR-worker-model-eval-11, FR-worker-model-eval-12, FR-worker-model-eval-13, FR-worker-model-eval-14, FR-worker-model-eval-15, FR-worker-model-eval-16, FR-worker-model-eval-17 | #148 |
| FR-worker-model-eval-18, FR-worker-model-eval-19, FR-worker-model-eval-20, FR-worker-model-eval-21 | #149 |
| FR-worker-model-eval-22, FR-worker-model-eval-23, FR-worker-model-eval-24, FR-worker-model-eval-25, FR-worker-model-eval-26, FR-worker-model-eval-27, FR-worker-model-eval-28 | #150 |
| FR-upstream-022-1, FR-upstream-022-2, FR-upstream-022-7 | #179 |
| FR-upstream-022-3, FR-upstream-022-4, FR-upstream-022-5, FR-upstream-022-6, FR-upstream-022-8 | #180 |
| FR-upstream-022-9, FR-upstream-022-10, FR-upstream-022-11, FR-upstream-022-12, FR-upstream-022-13 | #181 |
| FR-upstream-022-18, FR-upstream-022-19, FR-upstream-022-20, FR-upstream-022-21, FR-upstream-022-22, FR-upstream-022-23, FR-upstream-022-24, FR-upstream-022-25 | #182 |
| FR-upstream-022-14, FR-upstream-022-15, FR-upstream-022-16, FR-upstream-022-17, FR-upstream-022-26, FR-upstream-022-27, FR-upstream-022-28, FR-upstream-022-29 | #183 |
| FR-upstream-022-30, FR-upstream-022-31, FR-upstream-022-32 | #184 |
| FR-context-cost-1, FR-context-cost-2 | #186 |
| FR-context-cost-3, FR-context-cost-4, FR-context-cost-5, FR-context-cost-6, FR-context-cost-7, FR-context-cost-8 | #187 |
| FR-context-cost-18, FR-context-cost-19, FR-context-cost-20 | #188 |
| FR-context-cost-9, FR-context-cost-10, FR-context-cost-21, FR-context-cost-22, FR-context-cost-23, FR-context-cost-24, FR-context-cost-25 | #189 |
| FR-context-cost-11, FR-context-cost-12, FR-context-cost-13, FR-context-cost-14, FR-context-cost-15, FR-context-cost-16, FR-context-cost-17 | #190 |

## Changelog

- 2027-01-01 — Review round 1. The operator approved Epics 10 and 11. One sync covers #175, #176 and #177. Compare the PM and worker changes separately after the sync. Require at least 10% less input with no loss of quality. Keep the model and run budget defaults.

- 2026-11-03 — First draft. Interview rounds 1-3 settled: separate repository that tracks upstream; all seven skills in v1; GitHub and Gitea; dev-and-live; public; live test before the sandbox decision; top-tier PM with lower-tier subagents; test beds on both forges; plugin plus setup skill; both harnesses build this repository; plugin name `issue-flow`; tracker compatibility with upstream. Live test on Codex 0.166.0 confirmed the permission profile approach.
- 2026-11-03 — Review round 1: approved. The maintainer confirmed one PM per login for v1, the default models (`gpt-6.1-sol` for the PM and workers, `gpt-6-luna` for helpers), and the scaffold proposal.
- 2026-11-03 — Epic 0 batch gate (PR #50). The Gitea test bed moved from the stale `testgitea` login to `e/issue-flow-codex-testbed` on the operator's Gitea server (operator decision). The operator deferred the live Gitea reset to #49, because the `telescope` token has no issue scope. The reset script now refuses a repository whose name does not end in `-testbed`.
- 2026-11-03 — Epic 1 batch gate (PR #57). A live run showed that Codex encrypts `tool_input.message` in the spawn hook payload. The operator ruled on #17: the spawn guard denies every spawn whose `fork_turns` is not `"none"`, and a `worker_<n>` spawn without `agent_type: issue_worker`. FR-plugin-packaging-29 to 31 changed to match. The preflight hook prints its `ran` line in every session and runs within a 40 s budget.
- 2026-11-03 — Epic 2 batch gate (PR #67). The consolidated end-to-end run on the GitHub test bed (operator go-ahead: `gpt-6.1-sol` PM, `gpt-6-luna` workers) proved all 12 live criteria in attempt 1 of 3. `worktree.py remove` gained `--merged` for squash-merged branches. The run found that the PM does not always pass `codex.waitMs` or sweep after each timeout; #66 enforces both in Epic 3.
- 2026-11-03 — Epic 3 batch gate (PR #80). The consolidated end-to-end run proved 10 of 11 live criteria (attempt 3 of 3). The Codex-only settings moved to `.issue-flow.codex.json` (ADR 0004). Ship-partial: #66's hook shipped, and its unmet sweep criterion moved to #75; #66 and the epic stay open. The run's other findings are #76, #77, #78, #79 and #81.

- 2026-11-03 — Batch #84 gate: include #78 only. #75 remains outside the batch because its five-timeout live criterion is unmet. The host denies nested sandbox application. Draft PR #92 holds the implementation for a later gate.
- 2026-11-03 — Dogfood runs 1 and 2: the Codex PM built #75-#79, #81, #94 and #95 in this repository (batch PRs #91, #93, #100), gated and merged by the Claude Code session. The live gate proof for #75 first failed (the hooks enforced nothing: `PLUGIN_DATA` not created, no `Exit code:` header in the live Bash result, subagent payloads share the PM `session_id`), then passed after the fix. #66 and Epic 3 closed. The operator ruled that Epic 4's live checks run at the batch gate.
- 2026-11-03 — Epic 7 release decision: the workflow tags the current manifest version when no matching tag exists, then skips versions that already have a tag. The first main run must publish v0.1.0 because `origin/main` already contains that version before the workflow lands.
- 2026-11-03 — Epic 4 batch gate (PR #107). The Codex PM built #30-#34 (dogfood run 2). The operator ruled that Epic 4's live checks run at the gate; they passed for the planner, the dual-harness scaffold (Claude Code loads `AGENTS.md` through `CLAUDE.md`), `spec-to-issues` format and `project-inherit`. Carried: #109 (the `issue_flow` profile cannot write `.agents/` or `.codex/`; operator ruling) and #110 (`spec-update refresh` live proof).
- 2026-11-03 — Epic 7 batch gate (PR #124): FR-mirror-and-sync-9 named an upstream issue body format that does not exist. The sync issue body is the report itself, without its diff blocks when it is too long. The README installs at the release tag, because the default branch is `dev`.
- 2026-11-03 — Epic 5 and Epic 6 batch gates (PRs #120, #124). The Codex PM built #35-#42 (dogfood run 3). The live gate passed the Epic 5 criteria on the test bed after four port repairs; browser calls need `default_tools_approval_mode = "approve"` (codex-harness facts 22-24). Project review is built. Mirror and sync stays issued until #42's release install passes after the promotion that tags v0.1.0.
- 2026-11-04 — Promotion PR #125 merged dev into main with operator approval. The release workflow tagged `issue-flow-codex--v0.1.0`, and the release install passed. Mirror and sync is built.
- 2026-11-04 — Operator ruling on #126: setup is one time per machine. The setup skill defaults to `setup_project.py apply --user`, which writes `$CODEX_HOME/issue-flow.config.toml` and the role files; per-project setup stays an option (ADR 0005). The user-level file also sets the thread limit to 7. The PM's setup check passes on a complete user-level setup, and `worktree.py` keeps `.worktrees/` out of `git status` through the local exclude file. The approval policy stays a separate `-a never` flag. The plugin version is 0.1.1.
- 2026-11-21 — Spend control, change round 1 (draft). The operator reported a run that used about 1.35 weekly quotas. The measurement is on the new page [Quota use of an operator run](pages/spend-analysis.md). Operator answers: the spawn guard limits the roles and the workers of an issue (five at most: build, two checkpoints, escalation, one escalation checkpoint); the port syncs to upstream 0.21.0 with the criteria check, one rework round, and one escalation to `gpt-6.1-sol` at effort `high`; the run budget is optional, and drains the run before it stops; the spec skills tell the operator to start a new session for the loop; a worker model eval decides `gpt-6-luna` against `gpt-6.1-sol`. The live Codex runs of Epics 7 and 8 use at most 10% of the weekly quota. New features 07 to 10, Epics 7 and 8, milestone M5.
- 2026-11-21 — Spend control, review round 1: approved. Operator ruling: the run budget is off by default; when the operator turns it on, the suggested value is 15%.
- 2026-11-21 — spec-to-issues: the planned Epic 7 held three features and too many sub-issues for one batch. It is now Epic 7 (Features 07 and 09), Epic 8 (Feature 08), and Epic 9 (Feature 10, formerly Epic 8). Scope is unchanged.
- 2026-11-22 — Epic 7 gate decision: the quota share starts a new window only when `resets_at` moves by more than 3600 s. Real rollouts move `resets_at` by 1 to 3 s inside one window. FR-run-budget-13 and 14 and harness fact 30 now say so (#138).
- 2026-11-22 — Epic 7 gate decision: the batch review found PM spawns in the skill text with names that the spawn guard denies. The guard and Feature 07 now allow `survey_<k>` and `deploylog_<sha7>` (explorer), `review_scribe_<slug>`, and `fix_<n>`, `fix_<n>_<k>` (issue_worker, with a chain rule). Each skill text uses them.
- 2026-11-22 — Epic 8 batch gate, probe P14 failed on codex-cli 0.167.1: a spawn `model` does not override the role file model (fact 31). Decision: the escalation spawns the role `issue_worker_escalated`, built from the issue-worker instructions, and its role file carries `escalationModel` and `escalationEffort`. The spawn guard denies `model` and `reasoning_effort` on every worker spawn. FR-criteria-check-29, 31 to 34 changed to match. ADR 0006.
- 2026-11-22 — Epic #140 batch gate decision: the check of an escalated worker takes the next unused name of the check chain (`check_<n>` to `check_<n>_4`), not a fixed `check_<n>_3`. On the `blocked` path no check runs before the escalation, and the spawn guard denies `check_<n>_3` without `check_<n>_2`. FR-criteria-check-22 and the new FR-criteria-check-38 changed to match.
- 2026-11-22 — Epic 9 gate decision (operator delegated it to the PM, rule fixed in #150 before the results): the default `workerModel` is `gpt-6-luna` at effort `medium`, and the default escalation is `gpt-6.1-sol` at effort `medium` (FR-worker-model-eval-26, 27). The hidden-test pass rate is 100% for `gpt-6-luna` and 95% for `gpt-6.1-sol`, and no case failed on both `gpt-6-luna` runs. `gpt-6-luna` used about 1.75 times the mean input tokens and about 1.5 times the mean output tokens of `gpt-6.1-sol`, and the eval cannot measure the quota cost of each model at a resolution of 1 point. Results: `evals/candidates/150-worker-model/` and `evals/BASELINE.md`. Open question for the operator (FR-worker-model-eval-28): the checker passed 10 of 11 cases on `gpt-6-luna`, and the one fail was a dispatcher write error, not a checker error. Keep the checker on `gpt-6-luna`?
- 2026-11-22 — Operator decision on FR-worker-model-eval-28: the criteria checker stays on `gpt-6-luna`. The worker eval cases now use the upstream brief fix of upstream PR #126 (commit `c7b95d2`): each brief names a single-member batch, so `batch` agrees with `ci: skip`. The 22 changed case files are `patched` in `upstream.lock` until the next upstream tag. The Feature 10 results were measured on the old brief.
- 2026-11-22 — Operator decision after the worker suites ran again on the fixed brief: the `PREPATCH_RUN` rule of the `verdict` grader also accepts "against the base commit" and similar words, and the saved runs are graded again with it. Result: `gpt-6-luna` 22 of 22, `gpt-6.1-sol` 18 of 22; hidden tests 100% and 95%. The default `workerModel` stays `gpt-6-luna`. With the old rule, condition 2 of the #150 rule failed on `worker-easy-low-stock-boundary`. `evals/BASELINE.md` and `evals/candidates/150-worker-model/` hold the new results.
- 2026-11-22 — README decision (operator): `README.md` is exempt from STE, and US English still applies. `README.md` becomes `rewritten` in `upstream.lock`, and the upstream reference body moves to `docs/how-it-works.md`, changed for Codex. Goal 3 now names the six upstream roles of `issue-flow--v0.21.0` and the two port roles. The public repository holds no internal host name: the Gitea server comes from `GITEA_SERVER_URL`.
- 2027-01-01 — The operator chose Sol 6.2 for the PM, Luna for workers and planning explorers, and Astra 6.3 for escalations. All four default to medium effort. The operator can change each choice. This decision replaces the escalation default from Feature 10.

- 2027-01-01 — Ship the completed offline PM grader, comparison tools and RTK checks from Epic #185. Defer the PM and worker instruction candidates after the PM candidate fails its final criteria check. Keep the current instructions until complete comparison evidence permits adoption.
