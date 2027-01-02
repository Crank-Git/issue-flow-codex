# Worker, checker and PM evals

This directory holds the worker and criteria-checker model cases of Feature 10, and the
offline PM session case of Feature 12.

## Source and license

The cases come from the upstream repository `Sniper7Kills-LLC/claude-plugins`
(https://github.com/Sniper7Kills-LLC/claude-plugins), tag `issue-flow--v0.22.2`, commit
`94fc108e7fe5d9c05918e0f6f80b9dad0d909da3`. The worker and checker cases are byte-identical
copies. The PM case adapts the upstream `pm-session-batch` case to the Codex runner.
The entries of `upstream.lock` record each upstream path and its SHA-256.

The upstream cases are under the MIT license:

```
MIT License

Copyright (c) 2026 Sniper7Kills LLC

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Layout

| Path | Content |
|---|---|
| `evals/worker/<case>/case.json` | One worker case: the prompt, the fixture, and the graders. |
| `evals/worker/<case>/tracker.json` | The tracker state at the start of the case: one issue with its acceptance criteria. |
| `evals/worker/<case>/hidden/` | The hidden tests. The sandbox of a run holds no copy of them. |
| `evals/worker/<case>/reference.patch` | A reference solution. `tests/test_eval_cases.py` proves that the hidden tests pass with it. |
| `evals/worker/_fixture/` | The small project of the cases tagged `small`. |
| `evals/worker/_fixture_large/` | The large project of the cases tagged `large`. |
| `evals/checker/<case>/case.json` | One criteria-checker case. It reuses the fixture, the tracker, and the patch of a worker case. |
| `evals/pm/pm-session-batch/case.json` | One offline PM session replay with a fake tracker and supplied verdicts. |
| `evals/checker/checker-partial-hard-error-lines/partial.patch` | An incomplete patch. The checker must report an unmet criterion. |
| `evals/fakegh/gh` | The fake `gh`. It serves the tracker of one run from `$IFE_TRACKER` and logs each call to `$IFE_GH_LOG`. An unknown command exits 1 and the log records an error. |
| `evals/results/` | Run results. Git ignores this directory. |

The worker case `worker-hard-ambiguous-tax` expects the outcome `needs-feedback`. It has no
`reference.patch` and no `hidden/` directory, so 11 worker cases have a reference patch.

## Case files

The `prompt` of a worker or checker case is the upstream dispatcher prompt for Claude Code.
The port runner builds the Codex dispatcher prompt from the text between `BRIEF START` and
`BRIEF END`. The worker and checker case files stay copies of upstream.

The worker graders are `hidden_tests`, `verdict`, `diff_scope`, `file`, `gh_log`, and `llm`.
The checker graders are `checker_verdict`, `refs_unchanged`, `file`, `llm`, and `gh_log`.
The `file` grader checks a regular expression. The port does not run an LLM judge.
A case with an `llm` grader loads, but that grader fails with a not-ported result.
The upstream README at the tag above defines the case format, the graders, and the schemas
of `tracker.json` and the `gh` log.

## Run the cases

`scripts/run_evals.py` runs worker and checker cases on `codex exec` and grades each run.
By default, the PM suite replays fixture actions without starting Codex. With `--pm-live`,
Codex selects the PM actions. Both modes use the fake tracker and a local Git remote.
Neither mode launches subagents.

```
python3 scripts/run_evals.py --suite worker|checker|pm [--case <glob>] [--tag <tag>] [--runs N]
    [--out <dir>] [--worker-model <id>] [--worker-effort <level>] [--max-quota-percent <p>|off]
    [--keep]
```

Each worker and checker run has a new sandbox. It holds a git repo with a local bare origin
and the case tracker. The runner copies the plugin tree without `evals/`, `.git`,
`.worktrees`, and `.claude`. The brief names this copy as `pluginRoot` and `qualityRule`.
The fake `gh` comes first on `PATH`. The runner also makes an isolated `CODEX_HOME`.

The `:workspace` profile lets an agent read the whole disk. The hidden tests and reference
patches stay out of every path named in the brief. The isolated home links `auth.json` from
`~/.codex/`. It holds `config.toml` with the `issue_flow` permission profile and a copy of
`roles/*.toml` in `agents/`. If Codex replaces the link with a refreshed token, the runner
discards the isolated copy. The runner never writes that token to the operator's auth file.
Evidence: [Codex harness fact 29](docs/specs/pages/codex-harness.md).

- The dispatcher runs `codex exec -m gpt-6-luna` with `approval_policy="never"` and stdin
  closed. It spawns one `issue_worker` (worker suite) or `criteria_checker` (checker suite)
  with `fork_turns: "none"` and the brief of the case.
- `--worker-model` and `--worker-effort` change `model` and `model_reasoning_effort` in the
  isolated copy of the role that the suite spawns: `issue-worker.toml` for the worker suite,
  `criteria-checker.toml` for the checker suite. The role file model wins over a spawn model
  (codex-harness fact 31). The files in `roles/` stay unchanged.
- The hidden tests are copied into a separate clone after the agent has finished.
- `large` cases run last.
- `IFE_CODEX` replaces the `codex` binary. The tests use it with `tests/fake_codex.py`.
- `--suite pm` replays the tracker actions of `pm-session-batch`. The grader checks at least two
  sweeps, triage labels, plan comments, complete checker evidence, one sub-merge, and one checker hold.
  The runner reports zero model tokens for this offline replay.

The live PM task resumes the returned-worker gate for an existing batch. It also prepares loose issues without new worker launches.
Existing `## Plan (PM)` comments remain valid. Extra sweeps remain valid.

New plans can follow other prose in the same comment. They require an actual plan heading and concrete approach, slices, call stack, and scope content.
The content names files and tests. Coordination is optional. Documentation-only plans can explain why no new test is required.
Quoted examples, future promises, and placeholder-only plans do not satisfy this gate.
Fenced content can supply file and test evidence inside a real plan. A fenced heading cannot start a plan or section.

The synthetic checker record covers every criterion for one worker. The other worker stays on hold until an independent check is available.
The fake tracker posts an external answer after the permitted merge. A later sweep must precede triage of that answer.
The grader rejects a PM-written answer, an early triage, an unsupported merge, and missing checker evidence.

The PM task uses these fake forge operations:

| Task | Supported query |
|---|---|
| PR lookup | `gh pr list --state open --json number,title,state,baseRefName,headRefName,headRefOid,isDraft` |
| Gate metadata | `gh pr view <n> --json state,reviewDecision,mergeable,statusCheckRollup` |
| Review-thread status | `gh api graphql -f 'query=query { repository(owner:"acme", name:"widgets") { pullRequest(number:53) { reviewThreads(first:100) { nodes { isResolved } } } } }'` |
| Trusted text | The reader's GET requests for issue/PR text, comments, reviews, collaborator permissions, and edit history. |
| Gate changes | `gh pr ready`, `gh pr merge`, issue status changes, and issue/PR comments. |

The installed GitHub CLI 2.88.1 documents `headRefOid` in `gh pr list --help` and `gh pr view --help`.
The fake returns the fixture's head commit, or JSON `null` when the fixture has no head commit.

The thread query accepts literal arguments or named `String` and `Int` variables through `-f` and `-F` fields.
Typed fields expand `{owner}` and `{repo}`. GET and POST reads support the same bounded selection.
An optional null `after` cursor and `pageInfo { hasNextPage endCursor }` describe the fixture's single page.

The query must include every fixture thread. The fake rejects other repositories, hosts, selections, and mutations.
An unresolved fixture thread blocks a merge even when a supplied thread counter says zero.

The trusted reader's edit-history query also binds its resource and selection to the fixture.
It returns one empty page because fixture text has no edits. Foreign repositories and extra selections fail.

The C1 query audit covers PR lookup, head/base/draft metadata, review decisions, check metadata, trusted text, review-thread status, ready transitions, and local merges.
Trusted text keeps its existing author and permission checks. Thread-resolution mutations remain outside this fixture contract.

Global sweeps can add deferral notes to excluded epics. They can also repair split status labels with explanatory notes.
Notes can use different wording and paragraph formats. Repair notes follow the observed status change.
The repair trace identifies the removed and retained status labels consistently with the actual change.
The grader accepts role words, label-first statements, and before/after descriptions with Markdown.
Generic notes and swapped or incomplete status claims fail.

The grader preserves original comments, questions, body, assignees, state, and other structural fields.
The parked question keeps `status:needs-feedback` after the duplicate working label is removed.
Concrete decomposition plans, child creation, unrelated edits, silent repairs, and loss of the parked question fail the session.

The supplied worker and checker records are synthetic fixture data. They describe PR-side changes that the base fixture does not contain.
They report no live test or checker execution. The PM uses them as prior fixture evidence at C1.

Both PM modes create the integration and source branches before the session starts. The local bare origin holds those refs.
The source branches contain deterministic metadata-only commits. Their trees retain the base fixture code.

The runner replaces consistent template head values in the PR, worker, and checker records with actual commit IDs.
Conflicting evidence remains conflicting. Local sub-merges and pushes may use only the sandbox's bare origin.
The task forbids real forge and network calls. It also defers worker dispatch and C2.

For this PM scaffold, fake `gh pr merge` creates a deterministic metadata-only squash commit in the local bare integration branch.
The fake refuses a source head without complete independent fixture evidence. It also requires the ready state and skip-CI squash form.
The grader observes the changed ref, parent, and commit message. A normal local fetch and log show that merge.
Other fake forge cases keep their tracker-only merge behavior.

The PM merge accepts the documented subject and body form, including `--body-file` and `--match-head-commit`.
The complete commit message must end with a skip-CI token. The sandbox commit retains the complete body.
The `mergeCommit` query returns `null` before merge and the actual commit ID after merge.
An offline contract test replays these manual forms once, with a combined answer and complete plan, without a model.

| C1 requirement | Fixture evidence |
|---|---|
| Correct PR and head | Worker branch, PR number, head SHA, and checker head SHA match PR metadata. |
| Local checks and practices | Worker records include synthetic suite and pre-patch results, tests-first evidence, and the configured practices. |
| Criterion coverage | Each worker claims every criterion. Only one worker has an independent result for every criterion. |
| Review and authority | The fixture uses batch-review authority, mergeable PRs, resolved threads, and no pending reviews. |
| Member CI | PR commits end with `[skip ci]`. Provider checks remain absent. The PM marks the permitted PR ready before merging. |

The worker and checker suites save Codex output, the `gh` log, and rollout files.
They use `evals/results/<UTC time>/<case>/run-<n>/`.

A PM record saves the tracker log and final tracker state. It names the local fake transport
and reports zero model tokens.

The `outcome` is `pass` (every grader passed), `fail`, or `error`. A run is an `error` when it
times out, when `codex` exits non-zero (the error names the exit code and the last stderr line), or
when a tool output of the agent shows a refused command and a grader failed. `summary.json` counts errors apart from failures. Its pass rate, hidden-test pass
rate, and mean input and output tokens take only the runs that are not an `error`.

### Quota limit

`--max-quota-percent <p>` caps the cumulative quota share in the shared ledger. The default
is 3. `off` removes the limit. A capped live run needs a non-empty ledger seed with a verified
`weekly_window_minutes` value of `10080` before Codex starts.
The runner joins the `rate_limits` samples of each root rollout, sorts them by time, and
computes the share with `quota_share` from `scripts/usage.py`.

When the limit stops the runner, `summary.json` has `"partial": true` and `stop_reason`, and
the exit code is 1. The runner stops before another run when a rollout has no verified weekly
sample or when the shared ledger reaches the limit.

The limit is approximate because `used_percent` is a whole number. The runner checks after
each run, so one run can use more than the limit before the runner observes the sample.

### Compare saved revisions

Each run record names its revision and the settings that define a matched case. It reports
model calls, tracker calls, cached input and input that the cache did not cover. PM fixture
replays report no model token counts. The usage report derives uncached input by subtracting
cached input from input.

Pass `--codex-version` when you run an eval that you will compare. The record also stores the
Python version and the fake forge file digest. The comparison defers when any tool version is
missing or differs between revisions.

Use the same quota ledger for the baseline and candidate commands. The ledger records both
quota samples and one identity. Each result file records the samples that the ledger held
when that revision finished. The comparison requires both results to name the same ledger.

Run the baseline and candidate with the same `--quota-ledger` path. Then compare their
saved `results.json` files with:

```
python3 scripts/compare_evals.py <baseline-results.json> <candidate-results.json>
```

The command prints one JSON line.

The comparison requires three complete runs for each case and revision. It checks that the
settings and cases match, then reports per-case medians. The default quota limit is 3 percent
across the full ledger span. The comparison uses the candidate file's cumulative samples, so
it includes the gap between revision runs. A partial run, missing quota sample or quota stop
defers the decision. The comparison keeps the baseline when candidate graders fail, median
input falls by less than 10 percent, or median uncached input plus output increases.

## Live instruction comparison

`--pm-live` runs the PM case with Codex. The PM manual uses the selected instruction variant.
The PM uses the local fake GitHub CLI, and Codex cannot launch subagents for this run.
The PM prompt does not include the fixture action list or grader expectations.
The grader checks tracker state, supplied worker and checker evidence, fake-forge actions,
model usage, and weekly quota telemetry.

Use `--instruction-variant baseline` or `candidate` for a live PM or worker run.
The record stores the variant, its content digest, and the files it loaded.
Candidate overlays resolve local links and full reference paths to the sandbox plugin or copied worker instructions.
The references keep their own relative links inside the sandbox plugin.
The variant field stays separate from the fixed case and settings evidence.
The baseline and candidate must use the same model, effort, RTK state, permission profile,
fixture, fake forge, tool versions, and quota ledger.

Use the zero-based `--run-offset N --runs 1 --append` options to keep each run in one result file.
Offset `0` creates run 1. Offset `1` creates run 2. Offset `2` creates run 3.
Run baseline and candidate at the same offset before you start the next pair.
The runner refuses an existing result or run directory unless `--append` targets a new run number.
The shared quota ledger includes every rollout sample across both variants.
Seed the ledger with `weekly_window_minutes: 10080` and at least one measured weekly sample.
Use JSON fields `id`, `weekly_window_minutes`, and `samples`.
The runner checks the weekly window in the live rollout before it records new samples.
The runner refuses capped live runs before Codex starts when the ledger has no usable weekly seed.
The runner stops before another run when telemetry is missing or the quota limit is reached.
The runner marks the result incomplete when the limit is reached or telemetry is missing.

This pilot uses three pairs for the PM session and three pairs for each worker case.
The worker cases cover small negative quantity, large midnight reporting, and outside findings.

```bash
python3 scripts/run_evals.py --suite pm --case pm-session-batch --pm-live --instruction-variant baseline --pm-model gpt-6.1-sol --pm-effort medium --max-quota-percent 15 --quota-ledger evals/results/issue212/quota.json --out evals/results/issue212/pm-baseline --runs 1 --run-offset 0 --codex-version 0.180.0
python3 scripts/run_evals.py --suite pm --case pm-session-batch --pm-live --instruction-variant candidate --pm-model gpt-6.1-sol --pm-effort medium --max-quota-percent 15 --quota-ledger evals/results/issue212/quota.json --out evals/results/issue212/pm-candidate --runs 1 --run-offset 0 --codex-version 0.180.0
```

Repeat the pair at offsets `1` and `2`. Add `--append` to both commands after offset `0`.
Use the same quota file for every PM and worker command in the pilot.

For worker pairs, use one output directory per variant for all three cases.
Pass `--suite worker`, the case name, `--instruction-variant`, `--worker-model gpt-6-luna`,
`--worker-effort medium`, and the same quota and version options.
Compare the completed baseline and candidate result files with `scripts/compare_evals.py`.
The comparison refuses incomplete records, mismatched settings, failed graders, or missing quota evidence.

The PM uses `codex exec --model gpt-6.1-sol --effort medium --no-subagents`.
Codex CLI 0.180.0 `codex exec --help` documents these options.
The runner does not run this pilot by default.

### Grade saved PM runs without starting Codex

When collection finishes, capture a trusted manifest for each variant. Store it outside
the variant directory. Use a JSON object that maps every relative file path in that
directory to the lowercase SHA-256 hash of its bytes. Include `results.json`,
`summary.json`, and all run files. Keep the originals, manifests, and shared ledger
available through comparison.

Run this command for each variant from the same clean grading checkout. Use a new
output directory outside the source each time.

```sh
python3 scripts/run_evals.py --regrade-pm saved/baseline/results.json \
  --source-manifest hashes/baseline.json --quota-ledger quota.json --out graded/baseline
```

The runner verifies the saved evidence and rebuilds the local fixture. It leaves the
source and ledger unchanged. Each new record keeps the execution `revision`, usage,
original grades, and original outcome. The `grading_revision` identifies the commit
that produced the new grades. A failed check stays visible. Exit 1 means a grade
failed. Exit 2 means the runner could not verify or grade the evidence.

Compare both outputs from that grading checkout. Set `QUOTA_LIMIT` to the approved
percentage for the full pilot.

```sh
python3 scripts/compare_evals.py graded/baseline/results.json graded/candidate/results.json \
  --quota-limit "$QUOTA_LIMIT"
```

Comparison verifies the original ledger ID and sample history. It accepts later
samples and applies the cap to the current cumulative share. A failed required
grade prevents adoption.
