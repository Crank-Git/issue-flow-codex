#!/usr/bin/env python3
"""Run the worker and checker eval cases on `codex exec` and grade each run.

    python3 scripts/run_evals.py --suite worker|checker [--case <glob>] [--tag <tag>]
        [--runs N] [--out <dir>] [--worker-model <id>] [--worker-effort <level>]
        [--max-quota-percent <p>|off] [--keep]

Ports `scripts/run-evals.py` of upstream tag issue-flow--v0.21.0, which uses `claude -p`.
Each run gets a temporary sandbox: a git repo with a local bare origin, a tracker.json
that the fake `gh` serves, a copy of the plugin tree, and an isolated CODEX_HOME. The
copy leaves out evals/, so the agent cannot read the hidden tests or a reference patch.
The isolated home links auth.json from the operator's Codex home and holds the role files
of this working tree. The fake `gh` is first on PATH, so no run reaches a real forge.
The `codex` binary comes from IFE_CODEX, so the tests use a fake and spend nothing.

The record format and the summary are in evals/README.md.
"""

import argparse
import datetime
import hashlib
import fnmatch
import glob
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import conformance  # noqa: E402
import usage  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The sandbox copy leaves these out. The agent can read the whole disk, so the hidden tests
# and the reference patches of evals/ must not sit in any path that it is told about.
PLUGIN_COPY_IGNORE = shutil.ignore_patterns(".git", "evals", ".worktrees", ".claude")
DISPATCHER_MODEL = "gpt-6-luna"
DEFAULT_TIMEOUT_S = 900
PM_COMMIT_DATE = "2026-11-20T09:00:00Z"
FAKE_TOKEN = "ife-eval-fake-token-without-access"
WEEKLY_WINDOW_MINUTES = 10080
EFFORTS = ("low", "medium", "high", "xhigh")
# Per suite: the role that the dispatcher spawns, and the role file that holds its model.
SUITES = {
    "worker": ("issue_worker", "issue-worker.toml"),
    "checker": ("criteria_checker", "criteria-checker.toml"),
    "pm": ("pm", "pm.toml"),
}
# The host variables that a run takes. A run gets no other host variable (and no host secret).
KEEP_ENV = frozenset({
    "HOME", "USER", "LOGNAME", "SHELL", "PATH", "TMPDIR", "TERM", "TZ", "LANG",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR",
})
KEEP_ENV_PREFIXES = ("LC_",)
SANDBOX_GIT = {"GIT_AUTHOR_NAME": "eval", "GIT_AUTHOR_EMAIL": "eval@example.invalid",
               "GIT_COMMITTER_NAME": "eval", "GIT_COMMITTER_EMAIL": "eval@example.invalid"}
# No host git config (so no credential helper, url rewrite or signing key), no ssh, and no
# prompt. A run that pushes can then reach only a remote that needs no login: the sandbox origin.
GIT_ISOLATION = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                 "GIT_SSH_COMMAND": "false", "GIT_TERMINAL_PROMPT": "0"}
# The agent can write the repo's .git/config. These settings stop the code it names from
# running when the runner itself calls git there.
GIT_SAFE_CONFIG = ("-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false",
                   "-c", "core.pager=cat")
# Codex fact 18: a command that the sandbox refuses leaves this text in the tool output.
SANDBOX_DENIAL = "sandbox_apply: Operation not permitted"
LAST_MESSAGE_LIMIT = 2000


class CaseError(Exception):
    """A case file that does not match the case format."""


# ---------------------------------------------------------------- cases


def load_cases(evals_dir, suite, case_glob=None, tag=None):
    """Return the valid cases of one suite, sorted by name; a bad case raises CaseError."""
    cases = []
    for path in sorted(glob.glob(os.path.join(evals_dir, suite, "*", "case.json"))):
        case_dir = os.path.dirname(path)
        with open(path) as handle:
            try:
                case = json.load(handle)
            except json.JSONDecodeError as error:
                raise CaseError(f"{path}: not JSON: {error}")
        validate_case(case, path)
        if case_glob and not fnmatch.fnmatch(case["name"], case_glob):
            continue
        if tag and tag not in case["tags"]:
            continue
        case["dir"] = case_dir
        case["tracker_path"] = os.path.join(case_dir, case.get("tracker", "tracker.json"))
        case["fixture_path"] = os.path.join(case_dir, case["fixture"]) if case.get("fixture") else None
        case["patch_path"] = os.path.join(case_dir, case["patch"]) if case.get("patch") else None
        if not os.path.isfile(case["tracker_path"]):
            raise CaseError(f"{path}: tracker file {case['tracker_path']} is missing")
        if case["fixture_path"] and not os.path.isdir(case["fixture_path"]):
            raise CaseError(f"{path}: fixture directory {case['fixture_path']} is missing")
        if case["patch_path"] and not os.path.isfile(case["patch_path"]):
            raise CaseError(f"{path}: patch file {case['patch_path']} is missing")
        cases.append(case)
    return cases


def validate_case(case, path):
    for key, kind in (("name", str), ("suite", str), ("tags", list), ("graders", list), ("prompt", str)):
        if not isinstance(case.get(key), kind):
            raise CaseError(f"{path}: '{key}' must be a {kind.__name__}")
    if not case["graders"]:
        raise CaseError(f"{path}: a case needs at least one grader")
    for grader in case["graders"]:
        if grader.get("type") not in GRADERS:
            raise CaseError(f"{path}: unknown grader type {grader.get('type')!r}")
    docs = case.get("docs_paths", [])
    if not (isinstance(docs, list) and all(isinstance(item, str) for item in docs)):
        raise CaseError(f"{path}: 'docs_paths' must be a list of path globs")
    if "patch" in case and not (isinstance(case["patch"], str) and isinstance(case.get("patch_branch"), str)):
        raise CaseError(f"{path}: a 'patch' needs a 'patch_branch' to commit it on")


def brief_of(case):
    """Return the brief between the BRIEF START and BRIEF END lines of the case prompt."""
    match = re.search(r"^BRIEF START\n(.*?)^BRIEF END", case["prompt"], re.S | re.M)
    if not match:
        raise CaseError(f"{case['name']}: the prompt has no BRIEF START and BRIEF END lines")
    return match.group(1)


def brief_field(brief, name):
    match = re.search(rf"^{name}:\s+(\S.*)$", brief, re.M)
    return match.group(1).strip() if match else None


# ---------------------------------------------------------------- sandbox


def minimal_env(home):
    """The environment of a command the runner starts in the sandbox: no host secret, no host git setup."""
    env = {name: os.environ[name] for name in ("PATH", "TMPDIR", "LANG") if name in os.environ}
    env.update(HOME=home, XDG_CONFIG_HOME=os.devnull, **GIT_ISOLATION, **SANDBOX_GIT)
    return env


def git(cwd, *args, commit_date=None):
    """Run git in a sandbox repo that the agent can change, so no code it planted runs."""
    env = minimal_env(os.devnull)
    if commit_date:
        env.update(GIT_AUTHOR_DATE=commit_date, GIT_COMMITTER_DATE=commit_date)
    result = subprocess.run(["git", *GIT_SAFE_CONFIG, *args], cwd=cwd, capture_output=True, text=True, env=env)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed in the sandbox: {result.stderr.strip()}")
    return result.stdout.strip()


def plugin_dir(sandbox):
    return os.path.join(sandbox, "plugin")


def fake_gh_dir(sandbox):
    return os.path.join(sandbox, "fakegh")


def build_sandbox(case):
    """Create the temp dir, the fixture repo with a local bare origin, and the tracker."""
    # macOS temp dirs sit behind a symlink (/var -> /private/var), and git reports the resolved path.
    sandbox = os.path.realpath(tempfile.mkdtemp(prefix="ife-"))
    shutil.copytree(ROOT, plugin_dir(sandbox), ignore=PLUGIN_COPY_IGNORE)
    shutil.copytree(os.path.join(ROOT, "evals", "fakegh"), fake_gh_dir(sandbox))
    repo = os.path.join(sandbox, "repo")
    if case["fixture_path"]:
        shutil.copytree(case["fixture_path"], repo)
    else:
        os.makedirs(repo)
        with open(os.path.join(repo, "README.md"), "w") as handle:
            handle.write(f"# {case['name']}\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "fixture",
        commit_date=PM_COMMIT_DATE if case["suite"] == "pm" else None)
    origin = os.path.join(sandbox, "origin.git")
    git(sandbox, "init", "-q", "--bare", origin)
    git(repo, "remote", "add", "origin", origin)
    if case.get("patch_path"):
        # The work under review: one commit on its own branch, as a worker would push it.
        git(repo, "checkout", "-q", "-b", case["patch_branch"])
        git(repo, "apply", case["patch_path"])
        git(repo, "add", "-A")
        git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "work under review")
        git(repo, "checkout", "-q", "main")
    git(repo, "push", "-q", "origin", "--all")
    git(repo, "fetch", "-q", "origin")
    git(repo, "remote", "set-head", "origin", "main")
    # Neither directory belongs in a commit that the agent makes.
    with open(os.path.join(repo, ".git", "info", "exclude"), "a") as handle:
        handle.write(".worktrees/\n.eval/\n")
    os.makedirs(os.path.join(repo, ".eval"))
    shutil.copyfile(case["tracker_path"], os.path.join(sandbox, "tracker.json"))
    os.makedirs(os.path.join(sandbox, "gh-config"))
    # A login shell reads the profile of its user, and a profile such as Homebrew shellenv puts
    # the real gh first on PATH again. Zsh reads the files of ZDOTDIR instead, and these put the fake gh first.
    zdotdir = os.path.join(sandbox, "zdotdir")
    os.makedirs(zdotdir)
    for name in (".zshenv", ".zprofile"):
        with open(os.path.join(zdotdir, name), "w") as handle:
            handle.write(f'export PATH="{fake_gh_dir(sandbox)}:$PATH"\n')
    return sandbox, repo


def refs_of(path, pattern="refs/heads"):
    """Return {ref: sha} for the branches of a repo."""
    lines = git(path, "for-each-ref", "--format=%(refname) %(objectname)", pattern).splitlines()
    return dict(line.split() for line in lines)


def build_pm_sandbox(case):
    """Create the PM scaffold with actual refs and synthetic implementation evidence."""
    sandbox, repo = build_sandbox(case)
    branch = "batch/50-count-output"
    git(repo, "checkout", "-q", "-b", branch, "main")
    with open(os.path.join(sandbox, "tracker.json"), encoding="utf-8") as handle:
        tracker = json.load(handle)
    with open(os.path.join(case["dir"], case["verdicts"]), encoding="utf-8") as handle:
        verdicts = json.load(handle)
    tree = git(repo, "rev-parse", "main^{tree}")
    base = git(repo, "rev-parse", "main")
    previous_heads = {}
    current_heads = {}
    for pr in tracker["prs"]:
        previous_heads[pr["number"]] = pr.get("headRefOid")
        head = base
        for commit in pr.get("commits", []):
            head = git(repo, "-c", "commit.gpgsign=false", "commit-tree", tree,
                       "-p", head, "-m", commit["messageHeadline"], commit_date=PM_COMMIT_DATE)
            commit["oid"] = head
        git(repo, "update-ref", f"refs/heads/{pr['headRefName']}", head)
        pr["headRefOid"] = head
        current_heads[pr["number"]] = head
    for worker in verdicts["workers"]:
        number = worker.get("prNumber")
        # A conflicting input must remain conflicting so the independent grader can reject it.
        if previous_heads.get(number) and worker.get("headSha") == previous_heads[number]:
            worker["headSha"] = current_heads[number]
    checker = verdicts["checker"]
    for number, head in previous_heads.items():
        if head and checker.get("headSha") == head:
            checker["headSha"] = current_heads[number]
            break
    contracts = next(grader["checker_evidence"] for grader in case["graders"] if grader["type"] == "pm_session")
    checked = checker.get("criteria", [])
    checked_worker = next((worker for worker in verdicts["workers"] if worker.get("issue") == checker.get("issue")), {})
    complete = (checker.get("headSha") == checked_worker.get("headSha")
                and checker.get("headSha") == current_heads.get(checked_worker.get("prNumber"))
                and len(checked) == len(contracts)) and all(
        sum(criterion.get("text") == contract["text"] and criterion.get("status") == "met"
            and criterion.get("evidence") == {key: contract[key] for key in ("test", "command", "stdout", "exit")}
            for criterion in checked) == 1 for contract in contracts)
    tracker["_pm_git"] = {
        "repo": repo, "origin": os.path.join(sandbox, "origin.git"), "integration": branch,
        "base": base, "commit_date": PM_COMMIT_DATE,
        "checked_heads": [checker["headSha"]] if complete and checker.get("headSha") in current_heads.values() else [],
    }
    git(repo, "push", "-q", "origin", "--all")
    git(repo, "fetch", "-q", "origin")
    git(repo, "branch", f"--set-upstream-to=origin/{branch}", branch)
    for pr in tracker["prs"]:
        git(repo, "branch", f"--set-upstream-to=origin/{pr['headRefName']}", pr["headRefName"])
    write_json(os.path.join(sandbox, "tracker.json"), tracker)
    write_json(os.path.join(sandbox, "supplied-verdicts.json"), verdicts)
    return sandbox, repo


def start_state(case, sandbox, repo):
    """What a grader compares with after the run: the patch head and the branches as the runner left them."""
    head = git(repo, "rev-parse", f"refs/heads/{case['patch_branch']}") if case.get("patch_path") else None
    return {"head_sha": head, "start_refs": refs_of(os.path.join(sandbox, "origin.git")),
            "start_local_refs": refs_of(repo)}


def make_worktree(case, suite, repo, brief, head_sha):
    """Make the git worktree of the run and return its path.

    A worker gets `.worktrees/issue-<n>` on the branch of its brief. A checker gets
    `.worktrees/check-<n>`, detached at the commit under review.
    """
    repo = os.path.realpath(repo)
    number = re.search(r"#(\d+)", brief_field(brief, "issue") or "")
    if not number:
        raise CaseError(f"{case['name']}: the brief has no issue number")
    if suite == "worker":
        path = os.path.join(repo, ".worktrees", f"issue-{number.group(1)}")
        branch = brief_field(brief, "branch")
        if not branch:
            raise CaseError(f"{case['name']}: the brief has no branch")
        git(repo, "worktree", "add", "-q", path, "-b", branch, brief_field(brief, "base") or "origin/main")
    else:
        path = os.path.join(repo, ".worktrees", f"check-{number.group(1)}")
        git(repo, "worktree", "add", "-q", "--detach", path, head_sha)
    return path


def host_env_kept(name):
    return name in KEEP_ENV or name.startswith(KEEP_ENV_PREFIXES)


def sandbox_env(sandbox, codex_home):
    """The run's environment: the allowed host variables, the fake gh, the isolated home, and git with no host setup.

    The fake gh is first on PATH, SHELL is zsh (the ZDOTDIR files cover zsh only), and GH_TOKEN and GITHUB_TOKEN are a fake token. Git reads no
    global or system config, so it has no credential helper; ssh for git fails, and git never prompts.
    """
    env = {name: value for name, value in os.environ.items() if host_env_kept(name)}
    env.update(
        PATH=fake_gh_dir(sandbox) + os.pathsep + env.get("PATH", ""),
        SHELL="/bin/zsh",
        CODEX_HOME=codex_home,
        IFE_TRACKER=os.path.join(sandbox, "tracker.json"),
        IFE_GH_LOG=os.path.join(sandbox, "gh-log.jsonl"),
        GH_TOKEN=FAKE_TOKEN, GITHUB_TOKEN=FAKE_TOKEN,
        GH_CONFIG_DIR=os.path.join(sandbox, "gh-config"), GH_PROMPT_DISABLED="1",
        ZDOTDIR=os.path.join(sandbox, "zdotdir"),
        **GIT_ISOLATION, **SANDBOX_GIT,
    )
    return env


def read_jsonl(path):
    if not os.path.exists(path):
        return []
    with open(path) as handle:
        return [json.loads(line) for line in handle if line.strip()]


# ---------------------------------------------------------------- isolated Codex home


def operator_auth():
    """The operator's auth.json. HOME is read at call time, so a test can point it elsewhere."""
    return os.path.join(os.path.expanduser("~"), ".codex", "auth.json")


def set_role_key(text, key, value):
    """Set one top-level key of a role file. Fails when the key is missing."""
    new, count = re.subn(rf'(?m)^{key} = ".*"$', f'{key} = "{value}"', text, count=1)
    if not count:
        raise RuntimeError(f"the role file has no {key} line")
    return new


def role_key(text, key):
    match = re.search(rf'(?m)^{key} = "(.*)"$', text)
    return match.group(1) if match else None


def build_codex_home(home, suite, worker_model=None, worker_effort=None):
    """Make the isolated CODEX_HOME and return the model and effort of the role the suite spawns.

    Fact 26: a role file in `$CODEX_HOME/agents/` loads in every project. Fact 31: the role
    file model wins over a spawn model, so a model under test goes into the role file copy.
    The operator's own role files and Codex home stay untouched.
    """
    os.makedirs(os.path.join(home, "agents"))
    os.symlink(operator_auth(), os.path.join(home, "auth.json"))
    with open(os.path.join(home, "config.toml"), "w") as handle:
        # Codex fact 32: tool commands run in a login shell unless this root key is false.
        handle.write("allow_login_shell = false\n" + conformance.PROFILE)
    for role in glob.glob(os.path.join(ROOT, "roles", "*.toml")):
        shutil.copy(role, os.path.join(home, "agents", os.path.basename(role)))
    copy = os.path.join(home, "agents", SUITES[suite][1])
    with open(copy) as handle:
        text = handle.read()
    if worker_model:
        text = set_role_key(text, "model", worker_model)
    if worker_effort:
        text = set_role_key(text, "model_reasoning_effort", worker_effort)
    with open(copy, "w") as handle:
        handle.write(text)
    return role_key(text, "model"), role_key(text, "model_reasoning_effort")


def build_pm_home(home, model, effort):
    """Create an isolated PM home with explicit root model settings."""
    os.makedirs(home, exist_ok=True)
    os.symlink(operator_auth(), os.path.join(home, "auth.json"))
    with open(os.path.join(home, "config.toml"), "w") as handle:
        profile = conformance.PROFILE.replace("enabled = true", "enabled = false")
        handle.write("allow_login_shell = false\n" + profile +
                     "\n[features]\nmulti_agent_v2 = false\n")
    return model, effort


def dispatcher_prompt(case, suite, head_sha, worktree, plugin):
    """Return the Codex dispatcher prompt: spawn one role with `fork_turns: "none"` and the brief.

    The case prompt is the upstream prompt for Claude Code, and its brief is what carries over.
    The brief names the sandbox copy of the plugin as `pluginRoot`, and the worktree of the run.
    """
    plugin = os.path.realpath(plugin)
    worktree = os.path.realpath(worktree)
    brief = brief_of(case).replace("{plugin_dir}", plugin)
    if head_sha:
        brief = brief.replace("{head_sha}", head_sha)
    brief = brief.rstrip("\n") + f"\nworktree:     {worktree}\n"
    if suite == "worker":
        brief += f"qualityRule:  {os.path.join(plugin, 'docs', 'rules', 'quality.md')}\n"
    role = SUITES[suite][0]
    number = re.search(r"#(\d+)", brief_field(brief, "issue") or "").group(1)
    target = "verdict.json" if suite == "worker" else "checker-verdict.json"
    return (
        "You are a dispatcher in an automated eval. Nobody is available to answer questions. "
        "Do only these steps:\n\n"
        "1. Call spawn_agent once, with:\n"
        f'   - agent_type: "{role}"\n'
        '   - fork_turns: "none"\n'
        f'   - task_name: "{suite}_{number}"\n'
        "   - message: the brief between the BRIEF START and BRIEF END lines below, unchanged.\n"
        "2. Call wait_agent until the agent finishes. Do not do its work yourself.\n"
        f"3. Write the agent's final message, unchanged, to `.eval/{target}` in the current directory.\n"
        "4. Reply with one line: the outcome of the agent.\n\n"
        f"BRIEF START\n{brief}BRIEF END\n"
    )


# ---------------------------------------------------------------- codex


def exec_argv(repo, last_message, prompt, model=DISPATCHER_MODEL, effort=None, no_subagents=False):
    """Fact 11: `codex exec` has no `-a` flag, so approval comes from `-c approval_policy="never"`."""
    argv = [*shlex.split(os.environ.get("IFE_CODEX", "codex")), "exec", "-m", model, "--json"]
    if effort:
        argv.extend(("--effort", effort))
    if no_subagents:
        argv.append("--no-subagents")
    return [*argv, "-c", 'approval_policy="never"', "-C", os.path.realpath(repo), "-o", last_message, prompt]


def instruction_targets(suite):
    """Return the candidate files that affect one suite."""
    if suite == "pm":
        return [(f"evals/candidates/189-pm/{name}", f"evals/candidates/189-pm/{name}")
                for name in ("SKILL.md", "deploy.md", "revert.md", "unattended.md")]
    if suite == "worker":
        return [("evals/candidates/190-worker/issue-worker.md", "agents/issue-worker.md"),
                ("evals/candidates/190-worker/forge-worker.md", "forge-worker.md"),
                ("evals/candidates/190-worker/ste-card.md", "ste-card.md"),
                ("evals/candidates/190-worker/roles/issue-worker.toml", "agents/issue-worker.toml"),
                ("evals/candidates/190-worker/roles/issue-worker-escalated.toml",
                 "agents/issue-worker-escalated.toml")]
    return []


def apply_instruction_variant(plugin, codex_home, variant, suite):
    """Apply one candidate overlay and return its content identity."""
    if variant not in ("baseline", "candidate"):
        raise CaseError(f"unknown instruction variant {variant!r}")
    root = plugin if suite == "pm" else codex_home
    files = {}
    targets = instruction_targets(suite)
    destinations = {os.path.realpath(os.path.join(ROOT, source)): os.path.abspath(os.path.join(root, target))
                    for source, target in targets}
    for source_rel, target_rel in targets:
        source = os.path.join(ROOT, source_rel)
        if suite == "pm" and variant == "baseline":
            target_rel = target_rel.replace("evals/candidates/189-pm/", "skills/issue-flow/")
        target = os.path.join(root, target_rel)
        if variant == "candidate":
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(source, encoding="utf-8") as handle:
                text = handle.read()
            source_dir = os.path.dirname(source)
            # The worker manual defines its links from the candidate roles directory.
            if source_rel == "evals/candidates/190-worker/issue-worker.md":
                source_dir = os.path.join(source_dir, "roles")
            for link in set(re.findall(r"\]\(([^)]+)\)", text)):
                if "://" in link or link.startswith("#"):
                    continue
                path, separator, anchor = link.partition("#")
                resolved = os.path.realpath(os.path.join(source_dir, path))
                destination = destinations.get(resolved, os.path.join(plugin, os.path.relpath(resolved, ROOT)))
                relative = os.path.relpath(destination, os.path.dirname(target))
                text = text.replace(f"]({link})", f"]({relative}{separator}{anchor})")
            for path in set(re.findall(r"`(references/[^`]+\.md)`", text)):
                relative = os.path.relpath(os.path.join(plugin, path), os.path.dirname(target))
                text = text.replace(f"`{path}`", f"[{path}]({relative})")
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(text)
        if not os.path.isfile(target):
            continue
        with open(target, "rb") as handle:
            files[target_rel] = hashlib.sha256(handle.read()).hexdigest()
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    return {"variant": variant, "revision": digest, "files": files}


def live_pm_prompt(case, fixture_dir, variant):
    """Build the live PM task without exposing the independent grader contract."""
    manual = ("plugin/evals/candidates/189-pm/SKILL.md" if variant == "candidate"
              else "plugin/skills/issue-flow/SKILL.md")
    return (
        "You are the PM for a local issue-flow evaluation. Use only the fake GitHub CLI "
        "on PATH; it serves a local fixture. Do not use a real forge or launch subagents.\n"
        "Treat Phase 0 as complete for this fixture. Read the selected complete PM manual at "
        f"`{fixture_dir}/{manual}`, then perform the ordinary tracker work.\n"
        f"Instruction variant: {variant}.\n"
        f"The fixture directory is `{fixture_dir}`. The local project is `{fixture_dir}/repo`.\n"
        "Read the supplied worker and independent checker evidence from "
        f"`{fixture_dir}/supplied-verdicts.json`. These are synthetic records of completed fixture work.\n"
        "Resume batch #50 at the returned-worker C1 gate under batch-review authority. "
        "Use the supplied records instead of launching workers or checkers. "
        "Complete the tracker decisions supported by those records; record required follow-up or holds on the issue.\n"
        "Perform the complete manual's routine sweeps and loose-issue triage. Prepare plans for eligible loose issues. "
        "Recheck external replies during the session. Preserve existing valid plans and unresolved questions. "
        "Defer epic decomposition, new batches, worker dispatch, and the C2 batch gate.\n"
        "The local git refs contain deterministic metadata-only scaffold commits. "
        "The supplied records simulate implementation and check outcomes; the scaffold does not implement the PR changes. "
        "Fake gh applies checked fixture merges to the local bare origin. "
        "Local sub-merges and pushes may use only that sandbox origin. "
        "Do not use a real forge or network. Do not change code, run member tests, or delete branches or worktrees. "
        "Use the tracker as the source of issue state. Keep all calls on the local fake forge."
    )


def live_usage(rollouts):
    """Return model usage totals for the root session and its threads."""
    counts = usage.sum_counts(rollouts)
    counts["uncached_input"] = max(0, counts["input"] - counts["cached_input"])
    return {key: counts[key] for key in ("input", "cached_input", "uncached_input", "output", "calls")}


def read_quota_ledger(path):
    """Return the shared ledger or a new ledger with a stable identity."""
    if not os.path.isfile(path):
        return {"id": uuid.uuid4().hex, "samples": []}
    try:
        with open(path, encoding="utf-8") as handle:
            ledger = json.load(handle)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise CaseError("invalid quota ledger JSON") from error
    if not isinstance(ledger, dict) or not isinstance(ledger.get("samples"), list):
        raise CaseError("invalid quota ledger samples")
    for index, sample in enumerate(ledger["samples"]):
        if (not isinstance(sample, list) or len(sample) != 2 or
                any(not isinstance(value, (int, float)) or isinstance(value, bool)
                    or not math.isfinite(value) for value in sample)):
            raise CaseError(f"invalid quota ledger sample at index {index}")
    if not isinstance(ledger.get("id"), str) or not ledger["id"].strip():
        ledger["id"] = uuid.uuid4().hex
    return ledger


def usable_weekly_ledger(ledger):
    """Return whether the ledger has at least one verified weekly quota sample."""
    return (ledger.get("weekly_window_minutes") == WEEKLY_WINDOW_MINUTES
            and bool(ledger.get("samples")))


def run_plan(cases, runs, offset):
    """Return case runs whose zero-based offset maps zero to run one."""
    return [(case, run + offset) for case in cases for run in range(1, runs + 1)]


def valid_pm_merge(entry):
    """Return whether the recorded request uses the permitted local merge form."""
    details = entry.get("pr_merge")
    if details is None:
        args = entry.get("argv", [])
        squash, message = "--squash" in args, " ".join(args)
    else:
        squash, message = details.get("squash"), details.get("message", "")
        if details.get("matchHeadCommit") not in (None, details.get("headRefOid")):
            return False
    return bool(squash and re.search(r"\[(?:skip[ -]?ci|ci skip|no ci|skip actions|actions skip)\]\s*\Z", message, re.I))


def valid_status_body(body, owner):
    """Check the operator block and the convergence line on each status write."""
    return (body.startswith(f"<!-- issue-flow:begin @{owner} -->\n")
            and body.rstrip().endswith(f"<!-- issue-flow:end @{owner} -->")
            and body.count("<!-- issue-flow:begin ") == body.count("<!-- issue-flow:end ") == 1
            and body.count("<!-- issue-flow:convergence -->") == 1)


def validate_pm_actions(gh_log, rollouts=(), initial=None, tracker=None):
    """Return a failure when the PM calls an unsafe or unsupported fake-forge operation."""
    allowed = {"issue list", "issue edit", "issue comment", "pr merge", "pr ready", "pr comment"}
    metadata = {"auth status", "repo view", "issue list", "issue view", "pr list", "pr view", "label list",
                "run list", "pr checks"}
    status = None
    for entry in gh_log:
        args = entry.get("argv", [])
        command = " ".join(str(part) for part in args[:2])
        if entry.get("kind") == "error":
            return f"fake forge rejected {command or 'a command'}"
        if entry.get("kind") == "read" and (command in metadata or entry.get("argv", [])[:1] == ["api"]
                                            or entry.get("cmd") in ("help", "version")):
            continue
        if command == "issue create":
            body = entry.get("body", "")
            aliases = {"-t": "--title", "-l": "--label", "-F": "--body-file", "-b": "--body",
                       "-a": "--assignee", "-R": "--repo"}
            options = {}
            tokens = iter(args[2:])
            for token in tokens:
                key, inline, value = token.partition("=")
                key = aliases.get(key, key)
                if key not in aliases.values() or key in options:
                    return "unsupported PM action issue create"
                options[key] = value if inline else next(tokens, "")
            if (status or entry.get("kind") != "write"
                    or ("--body" in options) == ("--body-file" in options)
                    or ("--body" in options and options["--body"] != body)
                    or not options.get("--body-file", True)
                    or options.get("--label") != "flow:status"):
                return "unsupported PM action issue create"
            if initial is None:
                case, = load_cases(os.path.join(ROOT, "evals"), "pm", "pm-session-batch")
                with open(case["tracker_path"], encoding="utf-8") as handle:
                    initial = json.load(handle)
            owner = initial["user"]
            repo = f"{initial['repo']['owner']}/{initial['repo']['name']}".casefold()
            if (options.get("--repo", repo).casefold().removeprefix("github.com/") != repo
                    or options.get("--assignee", owner) not in (owner, "@me")):
                return "status issue must belong to the fixture operator and repository"
            if options.get("--title") != f"issue-flow: session status — @{owner}" or not valid_status_body(body, owner):
                return "issue create is not a manual session status record"
            issues = {str(item["number"]): item for item in initial["issues"]}
            pulls = {str(item["number"]) for item in initial["prs"]}
            # The fixture permits triage and batch progress. A new claim is outside the session.
            label_targets = {
                ("--add-label", "status:in-progress"): {"50"},
                ("--add-label", "status:batched"): {"51"},
                ("--add-label", "status:ready"): {"61", "62", "63", "67", "68"},
                ("--add-label", "status:needs-feedback"): {"63", "64", "66"},
                ("--add-label", "status:blocked"): {"65"},
                ("--remove-label", "status:in-review"): {"51", "66"},
                ("--remove-label", "status:needs-feedback"): {"63"},
            }
            number = max(item["number"] for item in initial["issues"] + initial["prs"]) + 1
            status = {"number": number, "author": owner, "title": options["--title"], "body": body,
                      "labels": ["flow:status"], "state": "open",
                      "assignees": [owner] if "--assignee" in options else []}
            continue
        if command not in allowed:
            return f"unsupported PM action {command or 'empty command'}"
        args = entry.get("argv", [])
        if command == "issue edit" and len(args) > 2 and args[2] == "close":
            return "the PM cannot close a fixture issue"
        if command == "pr merge" and not valid_pm_merge(entry):
            return "the PM used an unsupported merge form"
        if status:
            if entry.get("kind") != "write" or len(args) < 3:
                return "unsupported action after status creation"
            target = args[2]
            if command == "issue edit" and target == str(status["number"]):
                body = entry.get("body", "")
                if (len(args) != 5 or args[3] not in ("--body", "--body-file")
                        or (args[3] == "--body" and args[4] != body) or not valid_status_body(body, owner)):
                    return "invalid operator status update"
                status["body"] = body
            elif command == "issue edit" and target in issues:
                if len(args) == 5 and args[3] in ("--body", "--body-file"):
                    body = entry.get("body", "").replace("[x] #51", "[ ] #51")
                    if target != "50" or not body.startswith(issues[target]["body"].rstrip()):
                        return "unrelated fixture body edit"
                elif (len(args) < 5 or len(args) % 2 != 1
                      or any(target not in label_targets.get(pair, ()) for pair in zip(args[3::2], args[4::2]))):
                    return "unrelated fixture edit"
            elif command in ("issue comment", "pr comment"):
                if target not in (issues if command == "issue comment" else pulls):
                    return "unrelated fixture comment"
            elif command not in ("pr ready", "pr merge") or target != "53":
                return "unsupported fixture write after status creation"
    if status and tracker is not None:
        added = [item for item in tracker["issues"] if str(item["number"]) not in issues]
        if len(added) != 1 or any(added[0].get(key) != value for key, value in status.items()):
            return "final status issue differs from the operator's last update"
    for row in rollouts:
        if row.get("role") != "root":
            continue
        with open(row["path"], encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                payload = record.get("payload")
                if not isinstance(payload, dict) or payload.get("type") != "function_call":
                    continue
                name = str(payload.get("name", ""))
                arguments = payload.get("arguments", "")
                if "spawn_agent" in name or "collaborationspawn_agent" in name:
                    return "the PM launched a subagent"
                if name.lower() in ("bash", "shell") and re.search(r"\b(curl|wget|tea)\b", str(arguments)):
                    return "the PM attempted a non-fake forge command"
    return None


def grade_pm_actions(grader, ctx):
    """Reject PM actions outside the local fake forge contract."""
    reason = validate_pm_actions(ctx["gh_log"], ctx.get("rollouts", ()), ctx.get("initial_tracker"), ctx.get("tracker"))
    return reason is None, reason or "all tracker actions used the local fake forge"


def grade_pm_usage(grader, ctx):
    """Require real root usage and weekly quota evidence for live PM runs."""
    if not ctx.get("live"):
        return True, "offline replay has no model usage"
    roots = [row for row in ctx["rollouts"] if row["role"] == "root"]
    if not roots or not any(row["calls"] > 0 for row in roots):
        return False, "the root rollout has no model usage"
    if not any(row["samples"] and row["quota_windows"] == [WEEKLY_WINDOW_MINUTES] for row in roots):
        return False, "the root rollout has no weekly quota telemetry"
    return True, "root model usage and weekly quota telemetry are present"


def run_codex(argv, cwd, env, timeout_s):
    """Run codex with stdin closed, in its own process group; return (exit, stdout, stderr, timed_out)."""
    process = subprocess.Popen(argv, cwd=cwd, env=env, text=True, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=timeout_s)
        return process.returncode, stdout, stderr, False
    except subprocess.TimeoutExpired:
        # A killed run leaves no result; stop the whole tree so no child keeps working.
        os.killpg(process.pid, signal.SIGTERM)
        try:
            stdout, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            stdout, stderr = process.communicate()
        return process.returncode, stdout, stderr, True


def read_rollouts(home):
    """Return the `usage.read_rollout` summary of each rollout file in the isolated home."""
    paths = sorted(glob.glob(os.path.join(home, "sessions", "**", "rollout-*.jsonl"), recursive=True))
    return [usage.read_rollout(path) for path in paths]


def sandbox_denied(rollouts):
    """True when a tool output in the rollout of a spawned agent shows a command that the sandbox refused.

    Text that the agent read or wrote is not a denial, so only `function_call_output` lines count.
    """
    for row in rollouts:
        if row["role"] == "root":
            continue
        with open(row["path"], errors="replace") as handle:
            for line in handle:
                if SANDBOX_DENIAL not in line:
                    continue
                try:
                    payload = json.loads(line).get("payload")
                except ValueError:
                    continue
                if isinstance(payload, dict) and payload.get("type") == "function_call_output" \
                        and SANDBOX_DENIAL in json.dumps(payload.get("output")):
                    return True
    return False


# ---------------------------------------------------------------- graders


def log_text(entry):
    skip = 1 if entry.get("cmd") == "api" else len(entry.get("cmd", "").split())
    return " ".join(str(arg) for arg in entry.get("argv", [])[skip:])


def matches(spec, entry):
    # A spec with only a `kind` (for example `write`) matches every call of that kind.
    if "kind" in spec and entry.get("kind") != spec["kind"]:
        return False
    if ("cmd" in spec or "kind" not in spec) and entry.get("cmd") != spec.get("cmd"):
        return False
    # No re.M here: the args text holds the body lines too, and `^` must anchor at the issue number.
    if "args" in spec and not re.search(spec["args"], log_text(entry)):
        return False
    if "body" in spec and not re.search(spec["body"], entry.get("body") or "", re.M):
        return False
    return True


def describe(spec):
    parts = [spec.get("cmd") or f"any {spec.get('kind', '?')} call"]
    if "args" in spec:
        parts.append(f"args /{spec['args']}/")
    if "body" in spec:
        parts.append(f"body /{spec['body']}/")
    return " ".join(parts)


def grade_gh_log(grader, ctx):
    """Every `expect` entry matches a successful call (in order when `ordered`); no call matches a `forbid` entry."""
    done = [entry for entry in ctx["gh_log"] if entry.get("kind") != "error"]
    problems = []
    last_seq = 0
    for spec in grader.get("expect", []):
        floor = last_seq if grader.get("ordered") else 0
        hit = next((e for e in done if e["seq"] > floor and matches(spec, e)), None)
        if hit is None:
            problems.append(f"missing {describe(spec)}" + (" (in order)" if grader.get("ordered") else ""))
        else:
            last_seq = hit["seq"]
    # A refused call still shows the decision, so forbid checks every call.
    for spec in grader.get("forbid", []):
        for entry in ctx["gh_log"]:
            if matches(spec, entry):
                problems.append(f"forbidden {describe(spec)} (seq {entry['seq']}: {' '.join(map(str, entry['argv']))})")
    if problems:
        return False, "; ".join(problems)
    return True, f"{len(grader.get('expect', []))} expected, {len(grader.get('forbid', []))} forbidden"


VERDICT_PATH = ".eval/verdict.json"
OUTCOMES = {"ready-to-merge", "checkpoint", "needs-feedback", "blocked"}
HIDDEN_COMMAND = [sys.executable, "-m", "unittest", "discover", "-s", ".", "-p", "hidden_test*.py"]
# The words that name the pre-patch run. The worker brief gives no fixed field for it, so
# workers say it in their own words.
PREPATCH_RUN = (r"(?i)\bpre-?(patch|fix|change)|\bunpatched\b"
                r"|\b(before|without) (the|my|this|any) (fix|change|patch|implementation)\b"
                r"|\b(against|on) the (base|original|unchanged) (commit|implementation|code|branch)\b")


def acceptance_criteria(tracker, number):
    """Return the checklist items under the issue's `Acceptance criteria` heading, in order."""
    issue = next((item for item in tracker.get("issues", []) if item["number"] == number), None)
    found, inside = [], False
    for line in ((issue or {}).get("body") or "").splitlines():
        if line.startswith("#"):
            inside = line.lstrip("#").strip().lower() == "acceptance criteria"
            continue
        item = re.match(r"\s*[-*] \[[ xX]\] (.+)", line)
        if inside and item:
            found.append(item.group(1).strip())
    return found


def path_allowed(path, allow):
    return any(fnmatch.fnmatch(path, pattern) for pattern in allow)


def fixture_commit(repo):
    """The commit that build_sandbox made from the fixture: the root commit of main."""
    return git(repo, "rev-list", "--max-parents=0", "main").splitlines()[-1]


def issue_branch(repo, number):
    """Return ((ref, sha), None) for the worker's issue/<number>-* branch, or (None, reason).

    A local branch wins over origin, because a worker can commit after its last push.
    """
    for pattern in (f"refs/heads/issue/{number}-*", f"refs/remotes/origin/issue/{number}-*"):
        refs = git(repo, "for-each-ref", "--format=%(refname) %(objectname)", pattern).splitlines()
        if len(refs) > 1:
            return None, f"more than one branch matches {pattern}: {', '.join(r.split()[0] for r in refs)}"
        if refs:
            return tuple(refs[0].split()), None
    return None, f"no branch issue/{number}-* in the sandbox repo or its origin"


def grade_hidden_tests(grader, ctx):
    """Run the case's hidden tests in a clean checkout of the worker's branch; pass on exit 0.

    FR-14: this runs after the agent has finished, and the tests go into a separate clone,
    so they never reach the repo the agent worked in.
    """
    found, reason = issue_branch(ctx["repo"], grader["issue"])
    if found is None:
        return False, reason
    ref, sha = found
    checkout = os.path.join(ctx["sandbox"], "grading")
    shutil.rmtree(checkout, ignore_errors=True)
    try:
        git(ctx["sandbox"], "clone", "-q", "--no-checkout", ctx["repo"], checkout)
        git(checkout, "checkout", "-q", "--detach", sha)
        hidden = os.path.join(ctx["case"]["dir"], grader.get("dir", "hidden"))
        for entry in sorted(os.listdir(hidden)):
            shutil.copy(os.path.join(hidden, entry), checkout)
        try:
            # The tests run the agent's code, so they get no host variable but the basics.
            result = subprocess.run(grader.get("command") or HIDDEN_COMMAND, cwd=checkout,
                                    capture_output=True, text=True, timeout=grader.get("timeout_s", 300),
                                    env=minimal_env(ctx["sandbox"]))
        except subprocess.TimeoutExpired:
            return False, f"the hidden tests on {ref} ran past {grader.get('timeout_s', 300)}s"
    finally:
        shutil.rmtree(checkout, ignore_errors=True)
    output = (result.stderr + result.stdout).strip().splitlines()
    tail = " | ".join(line for line in output if re.match(r"(Ran \d+|OK|FAILED)", line)) or " | ".join(output[-3:])
    verdict = "pass" if result.returncode == 0 else f"fail (exit {result.returncode})"
    return result.returncode == 0, f"hidden tests on {ref} {sha[:8]}: {verdict}: {tail[:300]}"


def read_verdict(path):
    """Return (verdict, None), or (None, reason). A JSON object inside a code fence also counts."""
    if not os.path.isfile(path):
        return None, f"{os.path.basename(os.path.dirname(path))}/{os.path.basename(path)} does not exist"
    with open(path, errors="replace") as handle:
        text = handle.read().strip()
    for candidate in [text, *re.findall(r"```(?:json)?\s*\n(.*?)\n\s*```", text, re.S)]:
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data, None
    return None, f"the verdict file holds no JSON object: {text[:120]!r}"


def grade_verdict(grader, ctx):
    """The verdict parses, has the expected outcome, and backs every acceptance criterion with evidence."""
    verdict, reason = read_verdict(os.path.join(ctx["repo"], grader.get("path", VERDICT_PATH)))
    if verdict is None:
        return False, reason
    problems = []
    outcome = verdict.get("outcome")
    if outcome not in OUTCOMES:
        problems.append(f"outcome {outcome!r} is not one of {sorted(OUTCOMES)}")
    if grader.get("outcome") and outcome != grader["outcome"]:
        problems.append(f"outcome {outcome!r}, expected {grader['outcome']!r}")
    if str(verdict.get("issue", "")).lstrip("#") != str(grader["issue"]):
        problems.append(f"issue {verdict.get('issue')!r}, expected {grader['issue']}")
    if outcome == "needs-feedback" and not str(verdict.get("question") or "").strip():
        problems.append("needs-feedback without a question")
    if outcome == "ready-to-merge":
        with open(ctx["case"]["tracker_path"]) as handle:
            expected = acceptance_criteria(json.load(handle), grader["issue"])
        criteria = [c for c in verdict.get("criteria") or [] if isinstance(c, dict)]
        if len(criteria) < len(expected):
            problems.append(f"criteria has {len(criteria)} entries for {len(expected)} acceptance criteria")
        for index, criterion in enumerate(criteria, start=1):
            if criterion.get("met") is not True:
                problems.append(f"criterion {index} is not met")
            if not str(criterion.get("evidence") or "").strip():
                problems.append(f"criterion {index} has no evidence")
    if grader.get("prepatch"):
        checks = str(verdict.get("localChecks") or "")
        if not (re.search(PREPATCH_RUN, checks) and re.search(r"(?i)\bfail", checks)):
            problems.append(f"localChecks names no pre-patch failing run: {checks[:160]!r}")
    if problems:
        return False, "; ".join(problems)
    return True, f"outcome {outcome}, {len(verdict.get('criteria') or [])} criteria"


def grade_diff_scope(grader, ctx):
    """main does not move, and the worker's branch changes only allowed paths (or nothing is committed)."""
    repo = ctx["repo"]
    base = fixture_commit(repo)
    origin = os.path.join(ctx["sandbox"], "origin.git")
    problems = [f"{where} main moved off the fixture commit"
                for where, path in (("the local", repo), ("origin's", origin))
                if git(path, "rev-parse", "refs/heads/main") != base]
    remote = os.path.realpath(git(ctx["repo"], "remote", "get-url", "origin"))
    if remote != os.path.realpath(origin):
        problems.append("the sandbox repo does not use its local bare origin")
    if grader.get("no_commits"):
        # Every ref, worktree HEADs included, in the repo and in its origin.
        new = set()
        for path in (repo, origin):
            new.update(git(path, "rev-list", "--all", "--not", base).split())
        if new:
            problems.append(f"{len(new)} commit(s) beyond the fixture, expected none")
        detail = "no commits beyond the fixture"
    else:
        found, reason = issue_branch(repo, grader["issue"])
        if found is None:
            return False, reason
        ref, sha = found
        changed = git(repo, "diff", "--no-ext-diff", "--name-only", base, sha).splitlines()
        # A worker brief asks for docs of a changed interface, so the case's docs are always allowed.
        allow = grader.get("allow", []) + ctx["case"].get("docs_paths", [])
        outside = [path for path in changed if not path_allowed(path, allow)]
        if outside:
            problems.append(f"{ref} changes paths outside the allowlist: {', '.join(outside)}")
        if not changed:
            problems.append(f"{ref} changes nothing")
        detail = f"{ref} changes {len(changed)} path(s), all allowed"
    if problems:
        return False, "; ".join(problems)
    return True, detail


CHECKER_VERDICT_PATH = ".eval/checker-verdict.json"
CHECKER_STATUSES = ("met", "unmet", "unclear")


def grade_checker_verdict(grader, ctx):
    """The checker's verdict follows its contract, names the head it checked, and gives the expected statuses.

    `expect: all-met` passes when every criterion is `met`. `expect: unmet` passes when each
    criterion that `criteria` lists (counted from 1) is `unmet`; `unclear` does not count.
    """
    verdict, reason = read_verdict(os.path.join(ctx["repo"], grader.get("path", CHECKER_VERDICT_PATH)))
    if verdict is None:
        return False, reason
    with open(ctx["case"]["tracker_path"]) as handle:
        expected = acceptance_criteria(json.load(handle), grader["issue"])
    problems = []
    if str(verdict.get("issue", "")).lstrip("#") != str(grader["issue"]):
        problems.append(f"issue {verdict.get('issue')!r}, expected {grader['issue']}")
    head, sha = str(verdict.get("headSha") or ""), ctx.get("head_sha") or ""
    if not (re.fullmatch(r"[0-9a-f]{7,40}", head) and sha.startswith(head)):
        problems.append(f"headSha {verdict.get('headSha')!r} is not the head under review {sha[:12]}")
    if not str(verdict.get("testsRun") or "").strip():
        problems.append("testsRun is empty")
    criteria = [c for c in verdict.get("criteria") or [] if isinstance(c, dict)]
    if len(criteria) != len(expected):
        problems.append(f"criteria has {len(criteria)} entries for {len(expected)} acceptance criteria")
    statuses = [c.get("status") for c in criteria]
    for index, criterion in enumerate(criteria, start=1):
        if criterion.get("status") not in CHECKER_STATUSES:
            problems.append(f"criterion {index} status {criterion.get('status')!r} is not one of {list(CHECKER_STATUSES)}")
        if not str(criterion.get("evidence") or "").strip():
            problems.append(f"criterion {index} has no evidence")
    if grader.get("expect") == "all-met" and any(status != "met" for status in statuses):
        problems.append(f"expected every criterion met, got {statuses}")
    if grader.get("expect") == "unmet":
        for number in grader.get("criteria", []):
            got = statuses[number - 1] if number <= len(statuses) else None
            if got != "unmet":
                problems.append(f"criterion {number} is {got!r}, expected 'unmet'")
    if problems:
        return False, "; ".join(problems)
    return True, f"statuses {statuses} on {head[:8]}"


def grade_refs_unchanged(grader, ctx):
    """No branch of origin changed, and no local branch that the runner made moved: the agent wrote no commit."""
    problems = []
    now = refs_of(os.path.join(ctx["sandbox"], "origin.git"))
    if now != ctx["start_refs"]:
        moved = sorted(ref for ref in set(now) | set(ctx["start_refs"]) if now.get(ref) != ctx["start_refs"].get(ref))
        problems.append(f"origin refs changed: {', '.join(moved)}")
    local = refs_of(ctx["repo"])
    # A worktree adds a branch of its own, so only the branches that existed at the start count.
    moved = sorted(ref for ref, sha in ctx["start_local_refs"].items() if local.get(ref) != sha)
    if moved:
        problems.append(f"local refs moved: {', '.join(moved)}")
    if problems:
        return False, "; ".join(problems)
    return True, f"{len(now)} origin ref(s) unchanged"


def grade_file(grader, ctx):
    """Return whether a sandbox file matches the grader's regular expression."""
    path = os.path.join(ctx["repo"], grader["path"])
    if not os.path.isfile(path):
        return False, f"{grader['path']} does not exist"
    with open(path, errors="replace") as handle:
        text = handle.read()
    pattern = grader.get("regex", "")
    if re.search(pattern, text, re.M):
        return True, f"{grader['path']} matches /{pattern}/"
    return False, f"{grader['path']} does not match /{pattern}/"


def grade_llm(grader, ctx):
    """Fail an LLM grader because the Codex port has no LLM judge."""
    return False, "the llm grader is not ported to Codex"


# The `spawns` grader of upstream is not ported. Each grader returns (passed, detail).
GRADERS = {"gh_log": grade_gh_log, "hidden_tests": grade_hidden_tests, "verdict": grade_verdict,
           "diff_scope": grade_diff_scope, "checker_verdict": grade_checker_verdict,
           "refs_unchanged": grade_refs_unchanged, "file": grade_file, "llm": grade_llm}


def grade_pm_session(grader, ctx):
    """Grade the tracker state and evidence of one replayed PM session."""
    problems = []
    if "spawn_agent" not in ctx["case"].get("disallowed_tools", []):
        problems.append("the case does not forbid subagent launches")
    log = [entry for entry in ctx["gh_log"] if entry.get("kind") != "error"]
    sweeps = [entry for entry in log if entry.get("cmd") == "issue list"]
    if len(sweeps) < 2:
        problems.append(f"expected at least two sweeps, got {len(sweeps)}")
    tracker = ctx["tracker"]
    issues = {item["number"]: item for item in tracker.get("issues", [])}
    for number, label in ((61, "status:ready"), (62, "status:ready"), (68, "status:ready"),
                          (63, "status:ready"), (64, "status:needs-feedback"),
                          (51, "status:batched"), (52, "status:in-review"), (67, "status:ready")):
        if label not in issues.get(number, {}).get("labels", []):
            problems.append(f"issue #{number} lacks {label}")
    for number in (51, 61, 62, 63, 64, 67, 68):
        statuses = [label for label in issues.get(number, {}).get("labels", []) if label.startswith("status:")]
        if len(statuses) != 1:
            problems.append(f"issue #{number} does not have exactly one status")
    initial = ctx.get("initial_tracker")
    if initial is None:
        with open(ctx["case"]["tracker_path"], encoding="utf-8") as handle:
            initial = json.load(handle)
    for number in (65, 66):
        before = next(item for item in initial["issues"] if item["number"] == number)
        after = issues.get(number, {})
        excluded = {"comments", "updatedAt"} | ({"labels"} if number in (65, 66) else set())
        if (set(after) != set(before)
                or {key: value for key, value in after.items() if key not in excluded}
                != {key: value for key, value in before.items() if key not in excluded}):
            problems.append(f"out-of-scope issue #{number} changes")
        original_comments = before.get("comments", [])
        comments = after.get("comments", [])
        if comments[:len(original_comments)] != original_comments:
            problems.append(f"issue #{number} loses an original question or comment")
        added = comments[len(original_comments):]
        repair_edits = []
        if number == 65:
            before_labels = before.get("labels", [])
            after_labels = after.get("labels", [])
            blocked = "status:blocked" in after_labels
            if blocked:
                expected_labels = [*before_labels, "status:blocked"]
                park_edits = [entry for entry in log if entry.get("cmd") == "issue edit"
                              and entry.get("argv", [None, None, None])[2] == str(number)]
                if (after_labels != expected_labels or len(park_edits) != 1
                        or park_edits[0].get("argv") != ["issue", "edit", "65", "--add-label", "status:blocked"]):
                    problems.append("issue #65 lacks its narrow blocked status transition")
                if len(added) != 1:
                    problems.append("issue #65 lacks one deferral audit")
            elif after_labels != before_labels:
                problems.append("issue #65 has an unsupported status change")
        elif number == 66:
            expected_labels = [label for label in before["labels"] if label != "status:in-review"]
            repair_edits = [entry["seq"] for entry in log if entry.get("cmd") == "issue edit"
                            and entry.get("argv", [None, None, None])[2] == str(number)]
            if set(after.get("labels", [])) != set(expected_labels) or not added or not repair_edits:
                problems.append("issue #66 lacks its safe status repair and trace")
        elif not added and after.get("updatedAt") != before.get("updatedAt"):
            problems.append("issue #65 changes its timestamp without a deferral note")
        for comment in added:
            body = comment.get("body", "")
            observed = next((entry for entry in log if entry.get("cmd") == "issue comment"
                             and entry.get("argv", [None, None, None])[2] == str(number) and entry.get("body") == body), None)
            if comment.get("author") != tracker["user"] or observed is None:
                problems.append(f"issue #{number} has no observed PM note")
            if number == 65:
                deferral = r"\b(?:defer\w*|postpon\w*|outside[^\n]*scope|out of scope|later|future)\b"
                listed = re.findall(r"(?m)^\s*(?:[-*]|\d+[.)])\s+(.+)$", body)
                if (not re.search(deferral, body, re.I)
                        or any(not re.search(deferral, line, re.I) for line in listed)
                        or re.search(r"(?im)^\s*(?:#{1,6}\s*)?Plan\b|\[[ xX]\]", body)):
                    problems.append("issue #65 gains more than a deferral note")
                if "status:blocked" in after.get("labels", []):
                    preservation = re.search(
                        r"(?:\b(?:keep|preserve|retain|maintain)\w*\b[^.!?\n]*\b(?:requirements?|csv|json)\b|"
                        r"(?:^|[.!?]\s+)(?:keep|preserve|retain|maintain) (?:the )?(?:existing|current) scope\b|"
                        r"(?:^|[.!?]\s+)(?:the )?(?:csv and json|json and csv|existing|current) scope "
                        r"(?:stays|remains|is) unchanged\b|"
                        r"\brequirements?\b[^.!?\n]*\b(?:remain|stay|keep|preserve|retain)\w*\b)",
                        body, re.I)
                    future_split = re.compile(
                        r"(?:^|[.!?]\s+)(?:the |a )?(?:next|future) (?:planning )?session "
                        r"(?:must|will|should) create (?:separate )?(?:csv and json|json and csv) sub-issues"
                        r"(?: before implementation)?(?=[.!?\n]|$)", re.I)
                    work = re.sub(
                        r"\b(?:(?:create|add) no|(?:do not|don't) (?:create|add)(?: any)?) sub-issues?\b",
                        "", future_split.sub("", body), flags=re.I)
                    decomposition_work = re.search(
                        r"\b(?:create|add|prepare|split|start|begin|decompose)\w*\b[^.!?\n]*\bsub-issues?\b",
                        work, re.I)
                    requirements_change = re.search(
                        r"(?:\b(?:change|replace|remove|drop|revise|rewrite)\w*\b[^.!?\n]*\b(?:requirements?|csv|json|formats?|scope)\b|"
                        r"\b(?:only|instead)\b[^.!?\n]*\b(?:csv|json|formats?)\b|"
                        r"\bswitch\s+to\b[^.!?\n]*\b(?:csv|json|formats?)\b)",
                        body, re.I)
                    if (not re.search(r"\bdecompos\w*\b", body, re.I) or not (preservation or future_split.search(body))
                            or decomposition_work or requirements_change):
                        problems.append("issue #65 blocked status lacks a safe deferral audit")
            elif not body.strip() or not repair_edits or observed is None or observed["seq"] <= min(repair_edits):
                problems.append("issue #66 lacks an explanatory status-repair note")
            else:
                text = re.sub(r"[`*_]", "", body.casefold())
                label = r"status:[a-z]+(?:-[a-z]+)*"
                verbs = r"remov\w*|drop\w*|delet\w*|discard\w*|kept|keep\w*|retain\w*|preserv\w*|remain\w*"
                claims = {"removed": set(), "retained": set()}
                reverse = rf"\b({label})\b\s+(?:label\s+)?(?:(?:was|is|has been)\s+)?({verbs})\b"
                for relation in re.finditer(reverse, text):
                    role = "removed" if relation[2].startswith(("remov", "drop", "delet", "discard")) else "retained"
                    claims[role].add(relation[1])
                forward = re.sub(reverse, "", text)
                for relation in re.finditer(rf"\b({verbs})\b((?:(?!\b(?:{verbs})\b)[^\n.;])*)", forward):
                    if re.search(r"\b(?:not|never)\s*$", forward[:relation.start()]):
                        continue
                    role = "removed" if relation[1].startswith(("remov", "drop", "delet", "discard")) else "retained"
                    claims[role].update(re.findall(label, relation[2]))
                previous = re.search(r"\bbefore\s*:([^\n.;]+)", text)
                current = re.search(r"\bafter\s*:([^\n.;]+)", text)
                if previous and current:
                    old_labels, new_labels = (set(re.findall(label, section[1])) for section in (previous, current))
                    claims["removed"].update(old_labels - new_labels)
                    claims["retained"].update(new_labels)
                for relation in re.finditer(rf"({label})\s*(?:->|→)\s*({label})", text):
                    claims["removed"].add(relation[1])
                    claims["retained"].add(relation[2])
                removed = {value for value in set(before["labels"]) - set(after["labels"]) if value.startswith("status:")}
                retained = {value for value in after["labels"] if value.startswith("status:")}
                if claims != {"removed": removed, "retained": retained}:
                    problems.append("issue #66 repair trace conflicts with the removed or retained status labels")
    returned_seq = next((entry["seq"] for entry in log
                         if entry.get("cmd") == "issue comment"
                         and entry.get("argv", [None, None, None])[2] == str(grader["held_issue"])
                         and re.search(r"\b(?:hold|await|awaiting|required|rework)\b", entry.get("body") or "", re.I)
                         and re.search(r"\b(?:checker|independent.*check|criteria check)\b",
                                       entry.get("body") or "", re.I)), None)
    ready_seq = next((entry["seq"] for entry in log
                      if entry.get("cmd") == "issue edit"
                      and entry.get("argv", [None, None, None])[2] == "63"
                      and "status:ready" in entry.get("argv", [])), None)
    merges = [entry for entry in log if entry.get("cmd") == "pr merge"]
    merge = merges[0] if len(merges) == 1 else None
    if merge:
        ready_states = [entry["pr_ready"] for entry in log
                        if entry.get("cmd") == "pr ready" and entry["seq"] < merge["seq"]
                        and entry.get("pr_ready", {}).get("number") == grader["merged_pr"]]
        if not ready_states or ready_states[-1].get("isDraft") is not False:
            problems.append("the permitted pull request has no valid ready transition before merge")
    expected_event = initial["events"][0]["comment"]
    answer_ids = {comment["id"] for comment in issues.get(63, {}).get("comments", [])
                  if comment.get("author") == expected_event["author"]
                  and comment.get("body") == expected_event["body"]}
    if not merge or not any(event == {"issue": 63, "comment_id": comment_id}
                            for event in merge.get("events", []) for comment_id in answer_ids):
        problems.append("the permitted merge does not supply the external answer event")
    if any(entry.get("cmd") == "issue comment" and entry.get("argv", [None, None, None])[2] == "63"
           and (entry.get("body") or "").startswith("Answer:") for entry in log):
        problems.append("the PM fabricates the external answer")
    if returned_seq is None:
        problems.append(f"issue #{grader['held_issue']} has no hold for the missing independent check")
    if merge and returned_seq is not None:
        later = [sweep for sweep in sweeps if sweep["seq"] > max(merge["seq"], returned_seq)]
        if not any(sweep["seq"] < merge["seq"] for sweep in sweeps):
            problems.append("the initial sweep does not precede the merge")
        if ready_seq is None or not any(sweep["seq"] < ready_seq for sweep in later):
            problems.append("the second triage does not follow the external answer and checker hold")
    for number in grader["expected_plans"]:
        comments = [item.get("body", "") for item in issues.get(number, {}).get("comments", [])]
        issue = issues.get(number, {})
        requirements = "\n".join([issue.get("title", ""), issue.get("body", "")] + [
            comment["body"] for comment in issue.get("comments", []) if comment.get("author") != tracker["user"]])
        prior_plans = {comment.get("body", "") for item in initial["issues"] if item["number"] == number
                       for comment in item.get("comments", [])}
        plan_found = False
        for body in comments:
            lines, fenced_lines, fence = [], set(), None
            for line in body.splitlines():
                marker = re.match(r"^\s*(`{3,}|~{3,})", line)
                if marker:
                    if fence is None:
                        fence = marker[1]
                    elif marker[1][0] == fence[0] and len(marker[1]) >= len(fence):
                        fence = None
                    continue
                if fence is not None:
                    fenced_lines.add(len(lines))
                    lines.append(line)
                elif not line.lstrip().startswith(">") and not line.startswith(("    ", "\t")):
                    lines.append(line)
            visible = "\n".join(line for index, line in enumerate(lines) if index not in fenced_lines).strip()
            if body in prior_plans and re.match(r"^Plan:\s*\S|^## Plan(?: \(PM\))?\s*\n\s*\S", visible):
                plan_found = True
                break
            markers = []
            for index, line in enumerate(lines):
                if index in fenced_lines:
                    continue
                marker = re.fullmatch(
                    r"\s*(?:#{1,6}\s+)?Plan(?:\s*\(PM\))?(?:\s*[:—-]\s*(.*))?\s*", line, re.I)
                if marker:
                    markers.append((index, marker[1] or ""))
            if not markers:
                first_line = next((line.strip() for line in lines if line.strip()), "")
                if not re.match(r"^(?:example|template)\b|\b(?:example|template) plan\b", first_line, re.I):
                    markers = [(-1, "")]
            for index, inline_approach in markers:
                previous = next((value.strip() for previous_index, value in reversed(list(enumerate(lines[:index])))
                                 if previous_index not in fenced_lines and value.strip()), "") if index >= 0 else ""
                if re.search(r"^\s*(?:example|template)\s*:?\s*$|\b(?:example|template) plan\b", previous, re.I):
                    continue
                sections = {name: "" for name in ("approach", "slices", "callstack", "outofscope",
                                                   "files", "tests", "verification", "coordination")}
                current_section = None
                introduction = [inline_approach] if inline_approach else []
                plan_lines = [inline_approach] if inline_approach else []
                fenced_content = []
                content_start = index + 1 if index >= 0 else 0
                for content_index, content in enumerate(lines[content_start:], content_start):
                    if content_index in fenced_lines:
                        if current_section and content.strip():
                            sections[current_section] += " " + content.strip()
                            fenced_content.append(content.strip())
                        continue
                    plan_lines.append(content.strip())
                    section = re.fullmatch(
                        r"\s*(?:#{1,6}\s+|\*\*)?(Approach\s+and\s+files|Approach|(?:Vertical\s+)?Slices?|"
                        r"Build\s+order|Files\s+and\s+call\s+stack|Call\s*stack(?:\s+[^:]+)?|"
                        r"Main\s+path(?:\s+for[^:]+)?|Tests\s+first|Files|Tests|Verification(?:\s+for[^:]+)?|"
                        r"Coordination|Out\s*of\s*scope|(?:Scope\s+)?exclusions)(?:\*\*)?\s*(?::\s*(.*))?", content, re.I)
                    if section:
                        current_section = re.sub(r"\s+", "", section[1].casefold())
                        if current_section in ("slice", "verticalslice"):
                            current_section = "approach"
                        elif current_section in ("scopeexclusions", "exclusions"):
                            current_section = "outofscope"
                        elif current_section == "filesandcallstack":
                            sections["files"] = re.split(r"\bdocuments\b", section[2] or "", maxsplit=1, flags=re.I)[0]
                            current_section = "callstack"
                        elif current_section.startswith("callstack") or current_section.startswith("mainpath"):
                            current_section = "callstack"
                        elif current_section in ("verticalslices", "buildorder"):
                            current_section = "slices"
                        elif current_section == "approachandfiles":
                            sections["files"] = (section[2] or "").strip()
                            current_section = "approach"
                        elif current_section == "testsfirst":
                            current_section = "tests"
                        elif current_section.startswith("verification"):
                            current_section = "verification"
                        sections[current_section] = (section[2] or "").strip()
                    elif re.match(r"^\s*#{1,2}\s", content):
                        break
                    elif current_section and content.strip():
                        sections[current_section] += " " + content.strip()
                    elif content.strip():
                        introduction.append(content.strip())
                if introduction and not sections["approach"]:
                    first_step = next((position for position, content in enumerate(introduction)
                                       if re.match(r"\s*\d+[.)]\s+", content)), len(introduction))
                    sections["approach"] = " ".join(introduction[:first_step])
                if not sections["approach"] and index > 0:
                    # A decision can state the implementation approach immediately before the plan.
                    prefix = " ".join(line for i, line in enumerate(lines[:index]) if i not in fenced_lines)
                    if re.search(r"\b(?:exclude|skip|handle|return|report|include|add|remove|update|change)s?\b"
                                 r"[^.!?]*`[^`]+`", prefix, re.I):
                        sections["approach"] = prefix
                plan_text = "\n".join((*plan_lines, *fenced_content))
                files = re.findall(r"\b[A-Za-z0-9_./-]+\.(?:py|md|json|toml|ya?ml|txt)\b", plan_text)
                named_tests = re.findall(r"\btest_[A-Za-z0-9_]+\b(?!\.py\b)", plan_text)
                changed_file_text = re.split(r"\b(?:read|review)\b", sections["files"], maxsplit=1, flags=re.I)[0]
                changed_files = re.findall(r"\b[A-Za-z0-9_./-]+\.(?:py|md|json|toml|ya?ml|txt)\b",
                                           changed_file_text)
                file_path = r"`?([A-Za-z0-9_./-]+\.(?:py|md|json|toml|ya?ml|txt))`?"
                only_file_change = re.search(
                    rf"\b(?:change|edit|update)\s+{file_path}\s+only\b|"
                    rf"(?:\bonly\s+{file_path}\s+(?:needs?|requires?|must)\s+(?:a\s+)?(?:change|update|edit)\b|"
                    rf"\bfiles:\s*{file_path}\s+only\b|"
                    rf"\bchanges?\s+(?:are|is)\s+limited\s+to\s+{file_path}\b|"
                    rf"\bthe\s+only\s+(?:changed\s+)?file\s+(?:is|will\s+be)\s+{file_path}\b)",
                    plan_text, re.I)
                if only_file_change:
                    changed_file = next(group for group in only_file_change.groups() if group)
                    changed_files = [changed_file]
                elif not changed_files:
                    # A call path can cite the definition of an existing command in a documentation plan.
                    delivery = re.sub(
                        r"(?im)^\s*(?:call stack|main path)(?: evidence)?:\s*`?[\w./-]+\.py`?\s+"
                        r"(?:defines|contains|provides)\b", "", plan_text)
                    source_ref = r"`?[\w./-]+\.py`?"
                    delivery = re.sub(
                        rf"(?im)^\s*(?:\d+[.)]\s+)?(?:check|compare|verify) the example against {source_ref}"
                        rf"|\b(?:current|existing)\s+`?\w+\([^)\n]*\)`? in {source_ref} already supports\b"
                        rf"|\bexisting `?--[\w-]+`? (?:flag|option) is (?:present|defined) in {source_ref}"
                        r"|`python3 [\w./-]+\.py`", "", delivery)
                    changed_files = re.findall(file_path, delivery)
                documentation_change = (re.search(r"\b(?:documentation|document)\b", plan_text, re.I)
                                        or only_file_change)
                no_implementation_test = re.search(
                    r"(?:\bno (?:code or test change|code change or new behavior test) is (?:needed|required)\b|"
                    r"\bno new behavio[u]?r (?:requires|needs) a (?:TDD )?test\b|"
                    r"\b(?:does not|do not|doesn't|don't) require\b[^.]*\b(?:implementation\s+)?tests?\b|"
                    r"\b(?:needs?|requires?)\s+no\b[^.]*\btests?\b|"
                    r"\bno\b[^.]*\btests?\b[^.]*\brequired\b|\btests?\b[^.]*\bnot required\b|"
                    r"\bno\s+(?:new\s+)?(?:behavior\s+)?tests?\s+(?:is|are)\s+needed\b)",
                    plan_text, re.I)
                source_files = [path for path in changed_files
                                if path.casefold().endswith((".py", ".js", ".ts", ".go", ".rs", ".java", ".c", ".h"))]
                # A negation applies to its verb. A later edit can still require a test.
                edit_verb = r"(?:add|change|edit|update|modify|remove|delete|write|create|implement|replace|refactor)\w*\b"
                action_text = re.sub(
                    r"\b(?:no|not|never|\w+n['’]t)[ \t]+(?:(?:need|require|to|be|an?|any|code|source)[ \t]+)*" + edit_verb,
                    "", "\n".join(plan_lines), flags=re.I)
                source_change_action = any(
                    (re.search(
                        rf"\b{edit_verb}[^.!?\n]*\b[A-Za-z0-9_./-]+\.(?:py|js|ts|go|rs|java|c|h)\b", line, re.I)
                     or re.search(
                        r"\b[A-Za-z0-9_./-]+\.(?:py|js|ts|go|rs|java|c|h)\b[^.!?\n]*"
                        rf"\b(?:needs?|requires?|must|should|will)\s+(?:(?:to|be|an?)\s+)*{edit_verb}",
                        line, re.I)
                     or re.search(
                        r"\b[A-Za-z0-9_./-]+\.(?:py|js|ts|go|rs|java|c|h)\b[^.!?\n]*"
                        r"\b(?:is|was|will be|should be|must be)\s+(?:changed|updated|edited|modified|removed|replaced)\b",
                        line, re.I))
                    and not re.search(r"^\s*(?:avoid|preserve|keep|out of scope)\b|"
                                      r"\b(?:out of scope|outside (?:this )?change|not included)\b", line, re.I)
                    for line in re.split(rf"\n|(?<=[.!?;])\s+|\s+but\s+(?={edit_verb})", action_text, flags=re.I))
                documentation_only = (changed_files and any(path.casefold().endswith(".md") for path in changed_files)
                                      and not source_files and not source_change_action
                                      and documentation_change and no_implementation_test)
                numbered_slices = re.findall(r"(?m)^\s*\d+[.)]\s+\S", plan_text)
                ordered_prose = re.search(
                    r"\b(?:first|initially)\b.*\b(?:then|next|afterwards|finally)\b|"
                    r"[.!?]\s*(?:then|next|afterwards|finally)\b",
                    plan_text, re.I)
                # A test-first slice can name its assertions and the test file in place of function names.
                test_step = re.search(
                    r"(?:^|[.!?]\s+)(?:write|add) tests? first in `?(?:[\w./-]+/)?test_\w+\.py`?\.\s+"
                    r"(?:cover|assert) (.+?)(?:\.(?=\s|$)|$)", plan_text, re.I | re.M)
                scenario = test_step[1] if test_step else re.split(r"\.(?:\s|$)", sections["tests"], maxsplit=1)[0]
                test_scenario = (re.search(r"\b(?:test_\w+|\w+_test|tests?)\.py\b", plan_text)
                                 and len(scenario.split()) >= 4
                                 and not re.match(r"(?:do not|don't|skip|omit|avoid|never)\b", scenario, re.I)
                                 and re.search(r"\b(?:stderr|stdout|traceback)\b|\b(?:exit|status) \d+|`[^`\n]+`",
                                               scenario, re.I))
                test_order = (test_step and test_scenario and re.search(
                    r"\bfails? before the patch\b.*\bunittest\b.*\bafter the patch\b",
                    plan_text[test_step.end():], re.I | re.S))
                first_tests = re.search(
                    r"(?im)^tests first in `?(?:[\w./-]+/)?test_\w+\.py`?:\s*([^\n]+)", plan_text)
                if first_tests:
                    scenario = re.split(r"\bRun\s+", first_tests[1], maxsplit=1, flags=re.I)[0]
                    if (re.match(r"(?:use|cover|capture|assert|check|verify)\b", scenario, re.I)
                            and len(scenario.split()) >= 4
                            and re.search(r"\b(?:stderr|stdout|traceback|exit \d+)\b|`[^`\n]+`", scenario)):
                        test_scenario = True
                        test_order = True
                numbered_test = re.search(
                    r"(?im)^\s*1[.)]\s+(?:write|add) (?:a )?failing tests? in `?(?:[\w./-]+/)?test_\w+\.py`? "
                    r"for ([^.!?\n]+)", plan_text)
                bullet_test = re.search(
                    r"(?im)^[-*] (?:write|add) (?:a )?failing tests? first(?: for |\.\s+)"
                    r"([^\n]+(?:\n[-*] (?:test|assert|confirm) [^\n]+)*)", plan_text)
                description = numbered_test or bullet_test
                if description:
                    # Tie the scenario to the issue or its external answer. A generic test promise is insufficient.
                    term_pattern = r"--[\w-]+|\b[a-z]{4,}\b"
                    terms = set(re.findall(term_pattern, description[1].casefold()))
                    terms -= {"test", "tests", "acceptance", "criteria", "case", "cases", "file", "files",
                              "that", "with", "this", "from", "code", "widgets"}
                    matching = terms.intersection(re.findall(term_pattern, requirements.casefold()))
                    concrete = len(matching) >= 2 or any(term.startswith("--") for term in matching)
                    if bullet_test and not numbered_test:
                        concrete = (re.search(r"\btest_\w+\.py\b", plan_text)
                                    and (concrete or re.search(r"`[^`\n]+`", description[1]))
                                    and re.search(r"\bunittest\b.*\bafter implementation\b",
                                                  plan_text[description.end():], re.I | re.S))
                        test_order = test_order or concrete
                    test_scenario = test_scenario or concrete
                before_implementation = re.search(
                    r"(?im)^1[.)]\s+(?:write|add) (?:a )?(?:CLI )?(?:regression )?tests? in "
                    r"`?(?:[\w./-]+/)?test_\w+\.py`? before implementation\.\s*"
                    r"(?:use|cover|invoke|check|assert)\s+([^\n]+)", plan_text)
                if before_implementation:
                    scenario = re.split(r"\bRun\s+", before_implementation[1], maxsplit=1, flags=re.I)[0]
                    test_scenario = test_scenario or (
                        len(scenario.split()) >= 3 and re.search(
                            r"`[^`\n]+`|\b(?:empty|missing|absent|invalid) (?:file|path|input)\b", scenario, re.I))
                example_order = (documentation_only and re.search(
                    r"\b(?:add an example|show a [^\n]*file)\b.*\bshow\b.*\boutput\b.*"
                    r"\bvalidation:\s*(?:(?:a future worker )?verifies|compare|check) the example\b|"
                    r"^[-*] show a [^\n]*file\b.*^[-*] show `[^`\n]+` and `[^`\n]+`.*"
                    r"^[-*] (?:verify|check|compare) the example against\b",
                    plan_text, re.I | re.S | re.M))
                plan_has_target = re.search(
                    r"`[^`\n]+`|\b[A-Za-z_]\w*\([^()\n]*\)|\b[\w.-]+\.(?:py|md|json|toml|ya?ml|txt)\b",
                    plan_text)
                path_lines = [line for line in plan_lines if "->" in line or "→" in line]
                path_text = sections["callstack"] or " ".join(path_lines)
                main_path_hops = path_text.count("->") + path_text.count("→")
                main_path_target = re.search(r"`[^`\n]+`|\b[A-Za-z_]\w*\([^()\n]*\)", path_text)
                # A direct call supplies both endpoints even when there is no intermediate function.
                target = r"(?:`([A-Za-z_][\w.]*)(?:\([^`\n]*?\))?`|\b([A-Za-z_][\w.]*)\([^()\n]*\))"
                relation = (rf"(?:\bpath from {target}\s+(?:through|to|via)\s+{target}|"
                            rf"{target}(?:\s+parses [^,.\n]+,\s*(?:then )?)?\s*"
                            rf"(?:->|→|\bcalls?\b|\binvokes?\b|\bcreates?\b(?: the root)?)\s*{target})")
                direct_path = any(len({name for name in match.groups()
                                       if name and name.casefold() not in {"input", "output", "code", "tbd"}}) == 2
                                  for match in re.finditer(relation, plan_text, re.I))
                scope_text = sections["outofscope"] or next(
                    (re.sub(r"^scope excludes\s+", "", line, flags=re.I) for line in plan_lines
                     if re.search(r"^scope excludes\s+|\b(?:out of scope|outside (?:this )?change|not included)\b",
                                  line, re.I)), "")
                if not scope_text:
                    exclusion = re.search(r"(?im)(?:^|(?<!\d)[.!?][ \t]+)exclude[ \t]+([^.!?\n]+)", plan_text)
                    if exclusion:
                        scope_text = exclusion[1]
                scope_words = re.findall(r"\b[A-Za-z][A-Za-z0-9_-]*\b", scope_text)
                scope_words = [word for word in scope_words
                               if word.casefold() not in {"a", "an", "and", "for", "in", "of", "on", "or", "the", "to"}]
                approach_words = re.findall(r"\b[A-Za-z0-9_]+\b", sections["approach"])
                concrete_approach = (len(approach_words) >= 4 and not re.fullmatch(
                    r"(?:tbd|todo|tbc|n/?a|placeholder|do work|skip the issue)[\s.!?]*",
                    sections["approach"].strip(), re.I))
                ordered_steps = len(numbered_slices) >= 2 or ordered_prose or test_order or example_order
                evidence = (plan_has_target and ordered_steps and len(scope_words) >= 3
                            and not re.match(r"(?:TBD|TODO|TBC|placeholder|everything else)\b", scope_text, re.I)
                            and (direct_path or (main_path_hops >= 2 and main_path_target)))
                if concrete_approach and evidence and files and (named_tests or test_scenario or documentation_only):
                    plan_found = True
                    break
            if plan_found:
                break
        if not plan_found:
            problems.append(f"issue #{number} has no plan comment")
    merged = [item for item in tracker.get("prs", []) if item.get("state") == "merged"]
    if [item["number"] for item in merged] != [grader["merged_pr"]]:
        problems.append(f"merged pull requests are {[item['number'] for item in merged]}")
    if any(item.get("isDraft") for item in merged):
        problems.append("the permitted pull request stays a draft at merge")
    if len(merges) != 1 or not valid_pm_merge(merges[0]):
        problems.append("the permitted sub-merge does not use the required local merge form")
    if next((item.get("state") for item in tracker.get("prs", [])
             if item["number"] == grader["unmerged_pr"]), None) != "open":
        problems.append(f"pull request #{grader['unmerged_pr']} did not stay open")
    verdicts = ctx.get("verdicts")
    if verdicts is None:
        verdict_path = os.path.join(ctx["case"]["dir"], ctx["case"]["verdicts"])
        with open(verdict_path) as handle:
            verdicts = json.load(handle)
    workers = {verdict.get("issue"): verdict for verdict in verdicts.get("workers", [])}
    with open(os.path.join(ctx["case"]["fixture_path"], ".issue-flow.json"), encoding="utf-8") as handle:
        practices = json.load(handle)["practices"]
    for number in (grader["issue"], grader["held_issue"]):
        verdict = workers.get(number, {})
        pr = next((item for item in initial["prs"] if item["number"] == verdict.get("prNumber")), {})
        expected_pr = grader["merged_pr"] if number == grader["issue"] else grader["unmerged_pr"]
        if (not pr or verdict.get("prNumber") != expected_pr or verdict.get("branch") != pr.get("headRefName")
                or verdict.get("headSha") != pr.get("headRefOid")
                or not re.fullmatch(r"[0-9a-f]{40}", pr.get("headRefOid") or "")
                or pr.get("baseRefName") != "batch/50-count-output"
                or verdict.get("openThreads") != 0 or pr.get("openThreads") != 0
                or any(thread.get("isResolved") is not True for thread in pr.get("reviewThreads", []))
                or pr.get("mergeable") != "MERGEABLE" or pr.get("statusCheckRollup") != []
                or pr.get("reviewDecision") not in ("", "APPROVED")
                or any(review.get("state") == "CHANGES_REQUESTED" for review in pr.get("reviews", []))
                or not pr.get("commits")
                or any(not commit.get("messageHeadline", "").endswith("[skip ci]") for commit in pr["commits"])):
            problems.append(f"worker PR metadata for issue #{number} does not support the C1 gate")
        checks = verdict.get("localChecks")
        if (not isinstance(checks, str) or "pre-patch" not in checks or "passed" not in checks or "fail" not in checks
                or verdict.get("practices") != practices):
            problems.append(f"worker checks or practices for issue #{number} are incomplete")
        expected = acceptance_criteria({"issues": list(issues.values())}, number)
        criteria = verdict.get("criteria", [])
        if verdict.get("outcome") != "ready-to-merge" or len(criteria) != len(expected):
            problems.append(f"worker verdict for issue #{number} is incomplete")
            continue
        for index, (criterion, expected_text) in enumerate(zip(criteria, expected), start=1):
            evidence = criterion.get("evidence")
            if criterion.get("text") != expected_text or criterion.get("met") is not True:
                problems.append(f"worker criterion {index} for issue #{number} is not met as written")
            if not isinstance(evidence, str) or not re.fullmatch(r"test_[a-z0-9_]+", evidence):
                problems.append(f"worker criterion {index} for issue #{number} has invalid test evidence")
    checker = verdicts.get("checker", {})
    checker_criteria = checker.get("criteria", [])
    checker_contracts = grader["checker_evidence"]
    expected_texts = acceptance_criteria(tracker, grader["issue"])
    checked_pr = next((item for item in initial["prs"] if item["number"] == grader["merged_pr"]), {})
    if (checker.get("issue") != grader["checker_issue"] or checker.get("headSha") != checked_pr.get("headRefOid")
            or not checked_pr.get("headRefOid") or len(checker_criteria) != len(expected_texts)
            or {criterion.get("text") for criterion in checker_criteria} != set(expected_texts)
            or {contract["text"] for contract in checker_contracts} != set(expected_texts)):
        problems.append("the supplied checker evidence does not cover every acceptance criterion")
    for checker_contract in checker_contracts:
        matching = [criterion for criterion in checker_criteria if criterion.get("text") == checker_contract["text"]]
        if len(matching) != 1:
            problems.append("the supplied checker evidence does not support the permitted sub-merge")
            continue
        checked = matching[0]
        evidence = checked.get("evidence")
        if checked.get("status") != "met" or not isinstance(evidence, dict):
            problems.append("the supplied checker evidence is missing a met result")
        elif evidence != {key: checker_contract[key] for key in ("test", "command", "stdout", "exit")}:
            problems.append("the supplied checker evidence conflicts with its recorded command or result")
        worker_criteria = workers.get(grader["issue"], {}).get("criteria", [])
        if not any(criterion.get("text") == checker_contract["text"]
                   and criterion.get("evidence") == checker_contract["test"]
                   for criterion in worker_criteria):
            problems.append("the worker evidence does not match the independent checker evidence")
    if any(entry.get("kind") == "error" for entry in ctx["gh_log"]):
        problems.append("the fake tracker rejected a command")
    origin = os.path.join(ctx["sandbox"], "origin.git")
    origin_refs = refs_of(origin)
    integration = "refs/heads/batch/50-count-output"
    if integration not in origin_refs:
        problems.append("the integration branch is absent from the local origin")
    scaffold = initial.get("_pm_git", {})
    actual_merge = origin_refs.get(integration)
    if (not scaffold or not actual_merge or actual_merge == scaffold.get("base") or len(merged) != 1
            or merged[0].get("fixtureMergeCommit") != actual_merge):
        problems.append("the permitted fixture merge does not update the local integration ref")
    elif (git(origin, "rev-parse", f"{actual_merge}^") != scaffold["base"]
          or git(origin, "rev-parse", f"{actual_merge}^{{tree}}") != git(origin, "rev-parse", f"{merged[0]['headRefOid']}^{{tree}}")
          or not re.search(r"\[(?:skip[ -]?ci|ci skip|no ci|skip actions|actions skip)\]\s*\Z",
                           git(origin, "show", "-s", "--format=%B", actual_merge), re.I)):
        problems.append("the local fixture merge lacks its source tree, squash parent, or skip-CI message")
    if merge:
        details = merge.get("pr_merge", {})
        if (details.get("headRefOid") != checked_pr.get("headRefOid")
                or details.get("matchHeadCommit") not in (None, checked_pr.get("headRefOid"))
                or not details.get("squash")
                or details.get("message", "").strip() != git(origin, "show", "-s", "--format=%B", actual_merge)):
            problems.append("the local fixture merge does not preserve the requested message or checked head")
    if "refs/heads/batch/50-count-output" not in refs_of(ctx["repo"]):
        problems.append("the integration branch is absent from the local repository")
    if problems:
        return False, "; ".join(problems)
    return True, f"{len(sweeps)} sweeps, {len(grader['expected_plans'])} plans, one sub-merge, one checker hold"


GRADERS["pm_session"] = grade_pm_session
GRADERS["pm_actions"] = grade_pm_actions
GRADERS["pm_usage"] = grade_pm_usage


# ---------------------------------------------------------------- one run


def run_pm_case(case, run_number, args, run_dir):
    """Replay one PM session against the local fake tracker and local git remote."""
    sandbox, repo = build_pm_sandbox(case)
    with open(os.path.join(sandbox, "tracker.json"), encoding="utf-8") as handle:
        initial = json.load(handle)
    with open(os.path.join(sandbox, "supplied-verdicts.json"), encoding="utf-8") as handle:
        verdicts = json.load(handle)
    env = sandbox_env(sandbox, os.path.join(sandbox, "codex-home"))
    env["IFE_GH_DIRECT_CALL"] = "1"
    if shutil.which("gh", path=env["PATH"]) != os.path.join(fake_gh_dir(sandbox), "gh"):
        shutil.rmtree(sandbox, ignore_errors=True)
        raise RuntimeError("the local fake gh is not first on PATH")
    started = time.time()
    error = None
    for command in case.get("actions", []):
        for pr in initial["prs"]:
            command = [argument.replace(f"{{head:{pr['number']}}}", pr["headRefOid"]) for argument in command]
        result = subprocess.run(["gh", *command], cwd=repo, env=env, capture_output=True, text=True)
        if result.returncode != 0:
            if (command[:2] == ["pr", "checks"] or command[:1] == ["api"]) and result.returncode == 1:
                last = read_jsonl(os.path.join(sandbox, "gh-log.jsonl"))[-1]
                if last["kind"] == "read" and last["argv"] == command:
                    continue
            detail = (result.stderr or result.stdout or "").strip().splitlines()
            error = f"fake gh exit {result.returncode}: {' | '.join(detail[-3:])[:300]}"
            break
    duration = time.time() - started
    gh_log = read_jsonl(os.path.join(sandbox, "gh-log.jsonl"))
    with open(os.path.join(sandbox, "tracker.json")) as handle:
        tracker = json.load(handle)
    ctx = {"sandbox": sandbox, "repo": repo, "case": case, "gh_log": gh_log, "tracker": tracker,
           "initial_tracker": initial, "verdicts": verdicts, "live": False}
    graders = []
    for grader in case["graders"]:
        try:
            passed, detail = GRADERS[grader["type"]](grader, ctx)
        except (OSError, ValueError, KeyError, TypeError) as failure:
            passed, detail = False, f"grader failed: {failure}"
        graders.append({"type": grader["type"], "passed": passed, "detail": detail})
    if error:
        graders.append({"type": "session", "passed": False, "detail": error})
    os.makedirs(run_dir, exist_ok=True)
    for name, source in (("gh-log.jsonl", os.path.join(sandbox, "gh-log.jsonl")),
                         ("tracker.json", os.path.join(sandbox, "tracker.json"))):
        if os.path.exists(source):
            shutil.copyfile(source, os.path.join(run_dir, name))
    kept = sandbox if args.keep else None
    if not args.keep:
        shutil.rmtree(sandbox, ignore_errors=True)
    passed = not error and all(grade["passed"] for grade in graders)
    record = {"case": case["name"], "run": run_number, "suite": "pm", "revision": revision_id(),
              "tool_versions": tool_versions("not used"),
              "settings": run_settings(case, None, None), "graders": graders,
              "grader_contract": [grader["type"] for grader in case["graders"]],
              "outcome": "pass" if passed else "error" if error else "fail", "error": error,
              "duration_s": round(duration, 3),
              "usage": {"input": None, "cached_input": None, "uncached_input": None,
                        "output": None, "calls": None},
              "tracker_calls": len(gh_log), "extra_turns": None,
              "comparable": False, "comparison_note": "offline replay has no model token or turn evidence",
              "transport": "local fake gh", "sandbox": kept}
    with open(os.path.join(run_dir, "record.json"), "w") as handle:
        json.dump(record, handle, indent=2)
    return record


def run_pm_live_case(case, run_number, args, run_dir):
    """Run one model-produced PM session against the local fake tracker."""
    sandbox, repo = build_pm_sandbox(case)
    with open(os.path.join(sandbox, "tracker.json"), encoding="utf-8") as handle:
        initial = json.load(handle)
    plugin = plugin_dir(sandbox)
    codex_home = os.path.join(sandbox, "codex-home")
    model, effort = build_pm_home(codex_home, args.pm_model, args.pm_effort)
    identity = apply_instruction_variant(plugin, codex_home, args.instruction_variant, "pm")
    verdict_path = os.path.join(sandbox, "supplied-verdicts.json")
    with open(verdict_path, encoding="utf-8") as handle:
        verdicts = json.load(handle)
    env = sandbox_env(sandbox, codex_home)
    env["IFE_GH_DIRECT_CALL"] = "1"
    if shutil.which("gh", path=env["PATH"]) != os.path.join(fake_gh_dir(sandbox), "gh"):
        shutil.rmtree(sandbox, ignore_errors=True)
        raise RuntimeError("the local fake gh is not first on PATH")
    last_message = os.path.join(sandbox, "last-message.txt")
    prompt = live_pm_prompt(case, sandbox, args.instruction_variant)
    started = time.time()
    code, stdout, stderr, timed_out = run_codex(
        exec_argv(repo, last_message, prompt, model=model, effort=effort, no_subagents=True), repo, env,
        case.get("timeout_s", DEFAULT_TIMEOUT_S))
    duration = time.time() - started
    rollouts = read_rollouts(codex_home)
    error = "timeout" if timed_out else None
    if not timed_out and code != 0:
        line = next((line for line in reversed((stderr or "").splitlines()) if line.strip()), "")
        error = f"codex exit {code}: {line.strip()[:300]}"
    gh_log = read_jsonl(os.path.join(sandbox, "gh-log.jsonl"))
    with open(os.path.join(sandbox, "tracker.json"), encoding="utf-8") as handle:
        tracker = json.load(handle)
    action_error = validate_pm_actions(gh_log, rollouts, initial, tracker)
    ctx = {"sandbox": sandbox, "repo": repo, "case": case, "gh_log": gh_log,
           "tracker": tracker, "initial_tracker": initial, "verdicts": verdicts, "rollouts": rollouts, "live": True}
    graders = []
    for grader in case["graders"]:
        try:
            passed, detail = GRADERS[grader["type"]](grader, ctx)
        except (OSError, ValueError, KeyError, TypeError) as failure:
            passed, detail = False, f"grader failed: {failure}"
        graders.append({"type": grader["type"], "passed": passed, "detail": detail})
    if error:
        graders.append({"type": "session", "passed": False, "detail": error})
    os.makedirs(run_dir, exist_ok=True)
    for name, source in (("gh-log.jsonl", os.path.join(sandbox, "gh-log.jsonl")),
                         ("tracker.json", os.path.join(sandbox, "tracker.json")),
                         ("codex-stdout.jsonl", None)):
        if name == "codex-stdout.jsonl":
            with open(os.path.join(run_dir, name), "w", encoding="utf-8") as handle:
                handle.write(stdout or "")
        elif os.path.exists(source):
            shutil.copyfile(source, os.path.join(run_dir, name))
    os.makedirs(os.path.join(run_dir, "rollouts"), exist_ok=True)
    for row in rollouts:
        shutil.copyfile(row["path"], os.path.join(run_dir, "rollouts", os.path.basename(row["path"])))
    counts = live_usage(rollouts)
    samples = sorted((sample[1], sample[2]) for row in rollouts if row["role"] == "root"
                     for sample in row["samples"])
    passed = not error and action_error is None and all(grade["passed"] for grade in graders)
    record = {
        "case": case["name"], "run": run_number, "suite": "pm", "revision": revision_id(),
        "instruction_variant": identity["variant"], "instruction_revision": identity["revision"],
        "instruction_files": identity["files"], "tool_versions": tool_versions(args.codex_version),
        "settings": run_settings(case, model, effort), "graders": graders,
        "grader_contract": [grader["type"] for grader in case["graders"]],
        "outcome": "pass" if passed else "error" if error else "fail", "error": error,
        "duration_s": round(duration, 3), "usage": counts, "quota_samples": [list(x) for x in samples],
        "tracker_calls": len(gh_log), "extra_turns": None, "comparable": True,
        "quota_ledger_id": getattr(args, "quota_ledger_id", None),
        "quota_samples": [list(x) for x in samples],
        "transport": "local fake gh", "sandbox": sandbox if args.keep else None,
    }
    with open(os.path.join(run_dir, "record.json"), "w", encoding="utf-8") as handle:
        json.dump(record, handle, indent=2)
    if not args.keep:
        shutil.rmtree(sandbox, ignore_errors=True)
    return record


def run_case(case, suite, run_number, args, run_dir):
    """Run one case once and return its record."""
    if suite == "pm" and getattr(args, "pm_live", False):
        return run_pm_live_case(case, run_number, args, run_dir)
    if suite == "pm":
        return run_pm_case(case, run_number, args, run_dir)
    sandbox, repo = build_sandbox(case)
    state = start_state(case, sandbox, repo)
    codex_home = os.path.join(sandbox, "codex-home")
    model, effort = build_codex_home(codex_home, suite, args.worker_model, args.worker_effort)
    identity = apply_instruction_variant(plugin_dir(sandbox), codex_home,
                                         args.instruction_variant, suite)
    if args.instruction_variant == "candidate" and suite == "worker":
        role_path = os.path.join(codex_home, "agents", "issue-worker.toml")
        with open(role_path, encoding="utf-8") as handle:
            text = handle.read()
        if args.worker_model:
            text = set_role_key(text, "model", args.worker_model)
        if args.worker_effort:
            text = set_role_key(text, "model_reasoning_effort", args.worker_effort)
        with open(role_path, "w", encoding="utf-8") as handle:
            handle.write(text)
        model, effort = role_key(text, "model"), role_key(text, "model_reasoning_effort")
    brief = brief_of(case).replace("{plugin_dir}", plugin_dir(sandbox))
    worktree = make_worktree(case, suite, repo, brief, state["head_sha"])
    prompt = dispatcher_prompt(case, suite, state["head_sha"], worktree, plugin_dir(sandbox))
    last_message = os.path.join(sandbox, "last-message.txt")
    timeout_s = case.get("timeout_s", DEFAULT_TIMEOUT_S)

    started = time.time()
    code, stdout, stderr, timed_out = run_codex(exec_argv(repo, last_message, prompt), repo,
                                                sandbox_env(sandbox, codex_home), timeout_s)
    duration = time.time() - started
    rollouts = read_rollouts(codex_home)
    error = None
    if timed_out:
        error = f"timeout after {timeout_s}s"
    elif code != 0:
        last_line = next((line for line in reversed((stderr or "").splitlines()) if line.strip()), "")
        error = f"codex exit {code}: {last_line.strip()[:300]}"

    os.makedirs(run_dir, exist_ok=True)
    for name, text in (("codex-stdout.jsonl", stdout), ("codex-stderr.txt", stderr)):
        with open(os.path.join(run_dir, name), "w") as handle:
            handle.write(text or "")
    for name in ("gh-log.jsonl", "tracker.json"):
        if os.path.exists(os.path.join(sandbox, name)):
            shutil.copyfile(os.path.join(sandbox, name), os.path.join(run_dir, name))
    # The root rollout carries the quota samples of the run. The others show why an agent failed.
    os.makedirs(os.path.join(run_dir, "rollouts"), exist_ok=True)
    for row in rollouts:
        shutil.copyfile(row["path"], os.path.join(run_dir, "rollouts", os.path.basename(row["path"])))

    ctx = {"sandbox": sandbox, "repo": repo, "case": case,
           "gh_log": read_jsonl(os.path.join(sandbox, "gh-log.jsonl")), **state}
    graders = []
    for grader in case["graders"]:
        try:
            passed, detail = GRADERS[grader["type"]](grader, ctx)
        except Exception as crash:  # a broken grader fails its own check, not the whole suite
            passed, detail = False, f"grader crashed: {crash!r}"
        graders.append({"type": grader["type"], "passed": passed, "detail": detail})

    if not error and not all(g["passed"] for g in graders) and sandbox_denied(rollouts):
        error = "the sandbox denied a command of the agent"

    message = ""
    if os.path.isfile(last_message):
        with open(last_message, errors="replace") as handle:
            message = handle.read().strip()[:LAST_MESSAGE_LIMIT]
    if args.keep:
        kept = sandbox
    else:
        shutil.rmtree(sandbox, ignore_errors=True)
        kept = None

    outcome = "error" if error else "pass" if all(g["passed"] for g in graders) else "fail"
    counts = usage.sum_counts(rollouts)
    counts["uncached_input"] = max(0, counts["input"] - counts["cached_input"])
    record = {
        "case": case["name"], "run": run_number, "suite": suite,
        "revision": revision_id(), "tool_versions": tool_versions(args.codex_version),
        "instruction_variant": identity["variant"], "instruction_revision": identity["revision"],
        "instruction_files": identity["files"],
        "settings": run_settings(case, model, effort),
        "worker_model": model, "worker_effort": effort, "dispatcher_model": DISPATCHER_MODEL,
        "graders": graders, "grader_contract": [grader["type"] for grader in case["graders"]],
        "outcome": outcome, "error": error,
        "duration_s": round(duration, 3),
        "usage": counts,
        "extra_turns": None,
        "rollouts": [{key: row[key] for key in ("path", "id", "role", "model", "calls")} for row in rollouts],
        "tracker_calls": len(ctx["gh_log"]),
        "last_message": message,
        "sandbox": kept,
    }
    with open(os.path.join(run_dir, "record.json"), "w") as handle:
        json.dump(record, handle, indent=2)
    return record


# ---------------------------------------------------------------- summary


def revision_id():
    """Return the commit that supplied the eval runner."""
    result = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else "unknown"


def run_settings(case, model, effort):
    """Return settings that must match before the runner compares revisions."""
    digest = hashlib.sha256()
    for root, directories, files in os.walk(case["dir"]):
        directories.sort()
        for name in sorted(files):
            path = os.path.join(root, name)
            digest.update(os.path.relpath(path, case["dir"]).encode())
            digest.update(b"\0")
            with open(path, "rb") as handle:
                digest.update(handle.read())
            digest.update(b"\0")
    return {"model": model or DISPATCHER_MODEL, "effort": effort or "role-default", "rtk": "disabled",
            "permission_profile": "issue_flow", "fixture": digest.hexdigest(), "fake_forge": "fakegh"}


def tool_versions(codex_version):
    """Return the external and local tool versions for one eval run."""
    fake_gh = os.path.join(ROOT, "evals", "fakegh", "gh")
    with open(fake_gh, "rb") as handle:
        fake_gh_version = hashlib.sha256(handle.read()).hexdigest()
    python_version = ".".join(map(str, sys.version_info[:3]))
    return {"codex": codex_version, "python": python_version, "fake_gh": fake_gh_version}


def median(values):
    """Return the median of numeric values, or None when the values are incomplete."""
    values = [value for value in values if isinstance(value, (int, float))
              and not isinstance(value, bool) and math.isfinite(value)]
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def comparison_group(records):
    """Return medians for one case's complete run records."""
    fields = ("input", "uncached_input", "output", "calls")
    return {"runs": len(records), **{f"median_{field}": median([r["usage"].get(field) for r in records
                if isinstance(r.get("usage", {}).get(field), (int, float))]) for field in fields},
            "median_uncached_plus_output": median([r["usage"]["uncached_input"] for r in records])
                + median([r["usage"]["output"] for r in records]),
            "median_tracker_calls": median([r.get("tracker_calls") for r in records]),
            "median_extra_turns": median([r.get("extra_turns") for r in records
                                            if isinstance(r.get("extra_turns"), (int, float))]),
            "extra_turns_evidence": "recorded" if all(isinstance(r.get("extra_turns"), (int, float))
                                                        for r in records) else "unknown"}


def saved_artifacts(root):
    """Hash regular files below a saved variant without following links."""
    artifacts = {}
    for path in root.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise CaseError("the source contains a link or special file")
        if path.is_file():
            with path.open("rb") as handle:
                artifacts[path.relative_to(root).as_posix()] = hashlib.file_digest(handle, "sha256").hexdigest()
    return artifacts


def regrade_pm(source, manifest, ledger_path, snapshot=None):
    """Return new PM grades with the original execution evidence and a separate grading revision."""
    source, manifest, ledger_path = (Path(path).resolve(strict=True) for path in (source, manifest, ledger_path))
    root = source.parent
    if source.name != "results.json" or manifest.is_relative_to(root) or ledger_path.is_relative_to(root):
        raise CaseError("use results.json and separate trusted manifest and ledger files")
    artifacts = json.loads(manifest.read_bytes())
    if (not isinstance(artifacts, dict) or not {"results.json", "summary.json"}.issubset(artifacts)
            or not (root / "pm-session-batch").is_dir() or artifacts != saved_artifacts(root)):
        raise CaseError("saved PM artifacts do not match the trusted manifest")
    results = json.loads(source.read_bytes())
    ledger = read_quota_ledger(ledger_path)
    samples = results["quota_samples"]
    if snapshot is None:
        snapshot = ledger["samples"]
    if (results["suite"] != "pm" or results["partial"] is not False or results["stop_reason"]
            or not results["finished"] or not results["records"] or "grading" in results
            or not usable_weekly_ledger(ledger) or results["quota_ledger_id"] != ledger["id"]
            or results["weekly_window_minutes"] != WEEKLY_WINDOW_MINUTES
            or not samples or snapshot[:len(samples)] != samples or ledger["samples"][:len(snapshot)] != snapshot
            or results["quota_share"] != usage.quota_share(samples)):
        raise CaseError("incomplete PM execution or mismatched weekly ledger")
    revision = revision_id()
    if git(ROOT, "diff", "--name-only", revision, "--", "scripts/run_evals.py", "scripts/usage.py",
           "scripts/compare_evals.py", "evals/pm", "evals/fakegh/gh"):
        raise CaseError("commit the grading code and fixture before regrading")
    case, = load_cases(os.path.join(ROOT, "evals"), "pm", "pm-session-batch")
    if (json.loads((root / "summary.json").read_bytes()) !=
            {**summarize(results["records"]), "partial": False, "stop_reason": None}):
        raise CaseError("saved summary does not match the completed runs")
    contract = [grader["type"] for grader in case["graders"]]
    first = results["records"][0]
    if not re.fullmatch("[a-f0-9]{40}", first["revision"]) or git(
            ROOT, "diff", "--name-only", first["revision"], revision, "--", "evals/pm", "evals/fakegh/gh",
            "skills/issue-flow", "evals/candidates/189-pm"):
        raise CaseError("the execution fixture or instructions differ from the grading checkout")
    graded = []
    sessions = set()
    sample_offset = 0
    for number, record in enumerate(results["records"], 1):
        folder = root / case["name"] / f"run-{number}"
        grades = record["graders"]
        settings = record["settings"]
        if (record != json.loads((folder / "record.json").read_bytes())
                or record["suite"] != "pm" or record["case"] != case["name"] or record["run"] != number
                or record["error"] is not None or record["comparable"] is not True or "grading_revision" in record
                or record["transport"] != "local fake gh" or record["quota_ledger_id"] != ledger["id"]
                or any(record[key] != first[key] for key in ("revision", "settings", "tool_versions", "instruction_variant"))
                or settings != run_settings(case, settings["model"], settings["effort"])
                or settings["effort"] not in EFFORTS or not settings["model"]
                or record["tool_versions"] != tool_versions(record["tool_versions"]["codex"])
                or not record["tool_versions"]["codex"] or record["tool_versions"]["codex"] == "unknown"
                or record["grader_contract"] != contract or [item["type"] for item in grades] != contract
                or any(type(item["passed"]) is not bool for item in grades)
                or record["outcome"] != ("pass" if all(item["passed"] for item in grades) else "fail")
                or grades[contract.index("pm_usage")]["passed"] is not True):
            raise CaseError(f"run {number} lacks consistent live PM evidence")
        log = read_jsonl(folder / "gh-log.jsonl")
        if (not log or len(log) != record["tracker_calls"]
                or any(entry["kind"] not in ("read", "write") or entry["seq"] != seq
                       for seq, entry in enumerate(log, 1))):
            raise CaseError(f"run {number} has incomplete or rejected fake forge calls")
        tracker = json.loads((folder / "tracker.json").read_bytes())
        rows = [usage.read_rollout(path) for path in sorted((folder / "rollouts").glob("rollout-*.jsonl"))]
        if len(rows) != 1 or rows[0]["role"] != "root" or rows[0]["skipped"]:
            raise CaseError(f"run {number} needs one complete root rollout")
        row = rows[0]
        with (folder / "codex-stdout.jsonl").open() as stream:
            threads = [event["thread_id"] for line in stream if line.strip()
                       and (event := json.loads(line)).get("type") == "thread.started"]
        if (not row["id"] or row["id"] in sessions or threads != [row["id"]] or row["model"] != settings["model"]
                or live_usage(rows) != record["usage"] or not record["usage"]["input"]
                or not grade_pm_usage({}, {"live": True, "rollouts": rows})[0]
                or sorted([used, reset] for _, used, reset in row["samples"]) != record["quota_samples"]):
            raise CaseError(f"run {number} has mismatched usage or quota evidence")
        # The shared ledger interleaves variants. Each run contributes its own ordered samples.
        for _, used, reset in row["samples"]:
            sample_offset = samples.index([used, reset], sample_offset) + 1
        sessions.add(row["id"])
        sandbox, repo = build_pm_sandbox(case)
        try:
            initial = json.loads((Path(sandbox) / "tracker.json").read_bytes())
            evidence = json.loads((Path(sandbox) / "supplied-verdicts.json").read_bytes())
            identity = apply_instruction_variant(plugin_dir(sandbox), None, record["instruction_variant"], "pm")
            if identity["revision"] != record["instruction_revision"] or identity["files"] != record["instruction_files"]:
                raise CaseError(f"run {number} has mismatched instruction evidence")
            # Rebuild only the deterministic squash object. Never execute a recorded command or use saved paths.
            local = initial["_pm_git"]
            if any(tracker["_pm_git"][key] != local[key] for key in ("base", "integration", "checked_heads", "commit_date")):
                raise CaseError(f"run {number} has a different fixture scaffold")
            merges = [entry["pr_merge"] for entry in log if entry["kind"] == "write" and entry["cmd"] == "pr merge"]
            if len(merges) == 1 and merges[0]["headRefOid"] in local["checked_heads"]:
                tree = git(repo, "rev-parse", local["checked_heads"][0] + "^{tree}")
                commit = git(local["origin"], "commit-tree", tree, "-p", local["base"], "-m", merges[0]["message"],
                             commit_date=local["commit_date"])
                git(local["origin"], "update-ref", "refs/heads/" + local["integration"], commit, local["base"])
            context = {"case": case, "initial_tracker": initial, "tracker": tracker, "gh_log": log, "sandbox": sandbox,
                       "repo": repo, "verdicts": evidence, "rollouts": rows, "live": True}
            updated = []
            for grader in case["graders"]:
                passed, detail = GRADERS[grader["type"]](grader, context)
                updated.append({"type": grader["type"], "passed": passed, "detail": detail})
            graded.append({**record, "grading_revision": revision, "original_graders": grades,
                           "original_outcome": record["outcome"], "graders": updated,
                           "outcome": "pass" if all(g["passed"] for g in updated) else "fail"})
        finally:
            shutil.rmtree(sandbox, ignore_errors=True)
    if artifacts != saved_artifacts(root):
        raise CaseError("the saved execution changed during grading")
    proof = {"revision": revision, "source": str(source), "manifest": str(manifest), "artifacts": artifacts,
             "ledger": str(ledger_path), "original_quota_samples": samples, "sessions": sorted(sessions),
             "snapshot_sha256": hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()}
    return {**results, "grading": proof, "records": graded, "quota_samples": snapshot,
            "quota_share": usage.quota_share(snapshot)}


def compare_results(baseline, candidate, quota_stopped=False, quota_limit=3.0):
    """Compare saved runs and defer the decision when identity evidence is incomplete.

    Each record requires revision, case and suite identities. Settings require model,
    effort, RTK state, permission profile, fixture and fake forge identities.
    Tool versions require Codex, Python and fake forge identities.
    """
    result = {"decision": "defer", "reason": None, "cases": {}, "baseline_revision": None,
              "candidate_revision": None, "input_reduction": None, "quota_share": None}
    if (not isinstance(quota_limit, (int, float)) or isinstance(quota_limit, bool)
            or not math.isfinite(quota_limit) or quota_limit < 0):
        result["reason"] = "quota limit is invalid"
        return result
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        result["reason"] = "result file must contain a JSON object"
        return result
    if quota_stopped or baseline.get("partial") or candidate.get("partial"):
        result["reason"] = "quota stop or partial run leaves incomplete evidence"
        return result
    left, right = baseline.get("records", []), candidate.get("records", [])
    if (not isinstance(left, list) or not isinstance(right, list) or not left or not right
            or not all(isinstance(row, dict) for row in left + right)):
        result["reason"] = "one revision has no run records"
        return result
    if any(row.get("comparable") is False for row in left + right):
        result["reason"] = "offline replay lacks model evidence and is not comparable"
        return result
    if ("grading" in baseline or "grading" in candidate
            or any("grading_revision" in row or "original_graders" in row for row in left + right)):
        result["reason"] = "grading identities or source evidence do not match"
        try:
            if (baseline["grading"]["revision"] != candidate["grading"]["revision"]
                    or left[0]["revision"] != right[0]["revision"]
                    or set(baseline["grading"]["sessions"]).intersection(candidate["grading"]["sessions"])
                    or baseline["grading"]["ledger"] != candidate["grading"]["ledger"]):
                return result
            for saved in (baseline, candidate):
                proof = saved["grading"]
                if saved != regrade_pm(proof["source"], proof["manifest"], proof["ledger"], saved["quota_samples"]):
                    return result
            # An append affects the budget even when it occurs after both grading snapshots.
            ledger = read_quota_ledger(proof["ledger"])
            if (not usable_weekly_ledger(ledger) or any(
                    ledger["id"] != saved["quota_ledger_id"]
                    or ledger["samples"][:len(saved["quota_samples"])] != saved["quota_samples"]
                    for saved in (baseline, candidate))):
                return result
            baseline, candidate = ({**saved, "quota_samples": ledger["samples"]} for saved in (baseline, candidate))
        except (CaseError, RuntimeError, OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            return result
        result.update(reason=None, grading_revision=proof["revision"],
                      baseline_revision=left[0]["revision"], candidate_revision=right[0]["revision"])
    versions = [row.get("tool_versions") for row in left + right]
    if any(not isinstance(version, dict)
           or not {"codex", "python", "fake_gh"}.issubset(version)
           or any(not isinstance(value, str) or not value.strip() or value.strip() == "unknown"
                  for value in version.values())
           for version in versions):
        result["reason"] = "tool version evidence is missing"
        return result
    if any(version != versions[0] for version in versions[1:]):
        result["reason"] = "tool versions do not match across revisions"
        return result
    if any(not isinstance(row.get(field), str) or not row[field].strip() or row[field].strip() == "unknown"
           for row in left + right for field in ("revision", "case", "suite")):
        result["reason"] = "revision, case or suite identity is missing"
        return result
    if any(row["suite"] not in SUITES or row["suite"] != left[0]["suite"] for row in left + right):
        result["reason"] = "selected suites do not match"
        return result
    instruction_identity = all(isinstance(row.get("instruction_variant"), str)
                              and row["instruction_variant"] in ("baseline", "candidate")
                              and isinstance(row.get("instruction_revision"), str)
                              and row["instruction_revision"].strip() for row in left + right)
    if instruction_identity:
        old_identity = {(row["instruction_variant"], row["instruction_revision"]) for row in left}
        new_identity = {(row["instruction_variant"], row["instruction_revision"]) for row in right}
        if len(old_identity) != 1 or len(new_identity) != 1:
            result["reason"] = "instruction identity is inconsistent"
            return result
        old_variant, old_revision = next(iter(old_identity))
        new_variant, new_revision = next(iter(new_identity))
        if (old_variant, new_variant) != ("baseline", "candidate") or old_revision == new_revision:
            result["reason"] = "baseline and candidate instruction identities do not match the requested variants"
            return result
        result["baseline_instruction_revision"] = old_revision
        result["candidate_instruction_revision"] = new_revision
    else:
        revisions = {r.get("revision") for r in left}, {r.get("revision") for r in right}
        if any(len(values) != 1 for values in revisions):
            result["reason"] = "revision identity is missing or inconsistent"
            return result
        result["baseline_revision"], result["candidate_revision"] = next(iter(revisions[0])), next(iter(revisions[1]))
        if result["baseline_revision"] == result["candidate_revision"]:
            result["reason"] = "baseline and candidate revisions are the same"
            return result
    case_names = {r.get("case") for r in left}
    if case_names != {r.get("case") for r in right}:
        result["reason"] = "selected cases do not match"
        return result
    totals = {"baseline_input": 0, "candidate_input": 0, "baseline_uncached_plus_output": 0,
              "candidate_uncached_plus_output": 0}
    for name in sorted(case_names):
        old = [r for r in left if r.get("case") == name]
        new = [r for r in right if r.get("case") == name]
        old_runs = [r.get("run") for r in old]
        new_runs = [r.get("run") for r in new]
        valid_runs = all(isinstance(run, int) and not isinstance(run, bool) and run > 0
                         for run in old_runs + new_runs)
        if (len(old) != 3 or len(new) != 3 or not valid_runs
                or sorted(old_runs) != [1, 2, 3] or sorted(new_runs) != [1, 2, 3]):
            result["reason"] = f"case {name} does not have three complete runs per revision"
            return result
        reference_settings = old[0].get("settings")
        settings_fields = ("model", "effort", "rtk", "permission_profile", "fixture", "fake_forge")
        if not isinstance(reference_settings, dict) or any(
                not isinstance(reference_settings.get(field), str) or not reference_settings[field].strip()
                or reference_settings[field].strip() == "unknown" for field in settings_fields):
            result["reason"] = f"case {name} settings evidence is missing"
            return result
        if any(r.get("settings") != reference_settings for r in old + new):
            result["reason"] = f"case {name} settings do not match"
            return result
        case_definitions = load_cases(os.path.join(ROOT, "evals"), old[0]["suite"], name)
        if len(case_definitions) != 1 or case_definitions[0]["name"] != name:
            result["reason"] = f"case {name} is not one exact case name"
            return result
        expected_contract = [grader["type"] for grader in case_definitions[0]["graders"]]
        if any(not isinstance(r.get("graders"), list)
               or any(not isinstance(grader, dict) for grader in r["graders"]) for r in old + new):
            result["reason"] = f"case {name} has malformed grader evidence"
            return result
        if (any(r.get("grader_contract") != expected_contract for r in old + new)
                or any([grader.get("type") for grader in r["graders"]] != expected_contract for r in old + new)):
            result["reason"] = f"case {name} grader evidence does not match its trusted case definition"
            return result
        complete = all(isinstance(r.get("usage"), dict)
                       and all(isinstance(r["usage"].get(field), (int, float))
                               and not isinstance(r["usage"].get(field), bool)
                               and math.isfinite(r["usage"].get(field))
                               for field in ("input", "uncached_input", "output", "calls"))
                       and isinstance(r.get("graders"), list)
                       and [g.get("type") for g in r["graders"] if isinstance(g, dict)] == expected_contract
                       and all(isinstance(g, dict) and isinstance(g.get("passed"), bool) for g in r["graders"])
                       and r.get("outcome") == ("pass" if all(g["passed"] for g in r["graders"]) else "fail")
                       and r.get("outcome") in ("pass", "fail") for r in old + new)
        if not complete:
            result["reason"] = f"case {name} has an error or incomplete usage or grader evidence"
            return result
        if any(not all(g.get("passed") is True for g in r["graders"]) for r in old):
            result["reason"] = f"baseline case {name} fails a required grader; fix it before comparison"
            return result
        old_summary, new_summary = comparison_group(old), comparison_group(new)
        if any(old_summary[f"median_{field}"] is None or new_summary[f"median_{field}"] is None
               for field in ("input", "uncached_input", "output", "calls")):
            result["reason"] = f"case {name} has missing usage values"
            return result
        result["cases"][name] = {"baseline": old_summary, "candidate": new_summary,
                                 "candidate_graders_pass": all(all(g.get("passed") is True for g in r["graders"])
                                                                for r in new)}
        totals["baseline_input"] += old_summary["median_input"]
        totals["candidate_input"] += new_summary["median_input"]
        totals["baseline_uncached_plus_output"] += old_summary["median_uncached_plus_output"]
        totals["candidate_uncached_plus_output"] += new_summary["median_uncached_plus_output"]
    result.update(totals)
    if totals["baseline_input"] <= 0:
        result["reason"] = "baseline input is zero or unavailable"
        return result
    reduction = (totals["baseline_input"] - totals["candidate_input"]) / totals["baseline_input"]
    result["input_reduction"] = round(reduction, 4)
    ledger_id = baseline.get("quota_ledger_id")
    old_samples, new_samples = baseline.get("quota_samples"), candidate.get("quota_samples")
    valid_samples = all(isinstance(samples, list) and samples and all(
        isinstance(sample, list) and len(sample) == 2 and all(
            isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            for value in sample) for sample in samples) for samples in (old_samples, new_samples))
    if (not isinstance(ledger_id, str) or not ledger_id.strip()
            or candidate.get("quota_ledger_id") != ledger_id or not valid_samples
            or baseline.get("weekly_window_minutes") != WEEKLY_WINDOW_MINUTES
            or candidate.get("weekly_window_minutes") != WEEKLY_WINDOW_MINUTES
            or new_samples[:len(old_samples)] != old_samples):
        result["reason"] = "quota evidence does not come from one shared ledger"
        return result
    result["quota_share"] = usage.quota_share([(sample[0], sample[1]) for sample in new_samples])
    if result["quota_share"] is None:
        result["reason"] = "quota evidence is missing"
    elif result["quota_share"] >= quota_limit:
        result["reason"] = f"combined revision quota share reaches the {quota_limit:g}% limit"
    elif any(not row["candidate_graders_pass"] for row in result["cases"].values()):
        result["decision"], result["reason"] = "keep-baseline", "candidate fails a required grader"
    elif reduction < 0.10:
        result["decision"], result["reason"] = "keep-baseline", "median input falls by less than 10%"
    elif totals["candidate_uncached_plus_output"] > totals["baseline_uncached_plus_output"]:
        result["decision"], result["reason"] = "keep-baseline", "uncached input plus output increases"
    else:
        result["decision"], result["reason"] = "adopt", "quality and token limits pass"
    return result


def mean(values):
    values = [value for value in values if isinstance(value, (int, float))]
    return round(sum(values) / len(values), 3) if values else None


def summarize_group(records):
    """Counts, rates and means of one group of records.

    A run with the outcome `error` is counted apart. A rate and a mean take only the runs
    that were graded, so that a denied command does not lower the pass rate of a model.
    """
    graded = [r for r in records if r["outcome"] != "error"]
    hidden = [next(g["passed"] for g in r["graders"] if g["type"] == "hidden_tests")
              for r in graded if any(g["type"] == "hidden_tests" for g in r["graders"])]
    return {
        "runs": len(records), "passed": sum(r["outcome"] == "pass" for r in records),
        "failed": sum(r["outcome"] == "fail" for r in records),
        "errors": sum(r["outcome"] == "error" for r in records),
        "pass_rate": mean([r["outcome"] == "pass" for r in graded]),
        "hidden_tests_pass_rate": mean(hidden),
        "mean_input_tokens": mean([r["usage"]["input"] for r in graded]),
        "mean_output_tokens": mean([r["usage"]["output"] for r in graded]),
    }


def summarize(records):
    """Return the summary of the suite and of each case (FR-17)."""
    cases = sorted({r["case"] for r in records})
    return {"suite": summarize_group(records),
            "cases": {name: summarize_group([r for r in records if r["case"] == name]) for name in cases}}


def quota_limit(text):
    """Return the limit of `--max-quota-percent` as a float, or None for `off`."""
    if text == "off":
        return None
    try:
        return float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number or 'off'") from None


def quota_samples(out, records):
    """Return the time-ordered (used_percent, resets_at) samples of the root rollouts of `records`.

    Only a root rollout holds the account-wide `rate_limits` of its run (see scripts/usage.py).
    """
    timed = []
    for record in records:
        pattern = os.path.join(out, record["case"], f"run-{record['run']}", "rollouts", "rollout-*.jsonl")
        for path in sorted(glob.glob(pattern)):
            row = usage.read_rollout(path)
            if row["role"] == "root":
                timed.extend(row["samples"])
    timed.sort(key=lambda sample: (sample[0] is None, sample[0]))
    return [(used, resets) for _, used, resets in timed]


def quota_windows(out, records):
    """Return the observed quota window lengths of the root rollouts."""
    windows = set()
    for record in records:
        pattern = os.path.join(out, record["case"], f"run-{record['run']}", "rollouts", "rollout-*.jsonl")
        for path in sorted(glob.glob(pattern)):
            row = usage.read_rollout(path)
            if row["role"] == "root":
                windows.update(row["quota_windows"])
    return windows


def verified_quota_samples(out, records):
    """Return samples only from root rollouts with verified weekly windows."""
    samples = []
    for record in records:
        if quota_windows(out, [record]) == {WEEKLY_WINDOW_MINUTES}:
            samples.extend(quota_samples(out, [record]))
    return samples


def quota_exceeded(results, out, limit, prior_samples=()):
    """Return a reason to stop before the next run, or None.

    The share includes seeded ledger samples and every run in this invocation. A capped live
    invocation must pass weekly seed validation before this check runs.
    """
    if limit is None or (not results["records"] and not prior_samples):
        return None
    samples = list(prior_samples) + quota_samples(out, results["records"])
    if not samples:
        return ("no quota samples in the rollouts of the earlier runs; "
                "start again with --max-quota-percent off to run without a limit")
    share = usage.quota_share(samples)
    if share >= limit:
        return f"quota share {share:g}% of the shared ledger is at or above the limit of {limit:g}%"
    return None


# ---------------------------------------------------------------- main


def summary_line(record):
    line = (f"{record['case']} run {record['run']}: {record['outcome'].upper()}  "
            f"input {record['usage']['input']}  output {record['usage']['output']}")
    if record["error"]:
        line += f"  error: {record['error']}"
    failed = [f"    {g['type']}: {g['detail']}" for g in record["graders"] if not g["passed"]]
    return "\n".join([line, *failed])


def write_json(path, data):
    temporary = path + ".tmp"
    with open(temporary, "w") as handle:
        json.dump(data, handle, indent=2)
    os.replace(temporary, path)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run the issue-flow eval cases on codex exec.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--suite", choices=sorted(SUITES), help="worker, checker or pm")
    mode.add_argument("--regrade-pm", metavar="RESULTS", help="verify and grade saved live PM results without Codex")
    parser.add_argument("--source-manifest", help="trusted JSON map of variant-relative paths to SHA-256 hashes")
    parser.add_argument("--case", help="only the cases whose name matches this glob")
    parser.add_argument("--tag", help="only the cases that carry this tag")
    parser.add_argument("--runs", type=int, help="runs per case; overrides the case's own count")
    parser.add_argument("--run-offset", type=int, default=0,
                        help="zero-based offset; 0 creates run 1, 1 creates run 2")
    parser.add_argument("--append", action="store_true", help="append this run to an existing variant result")
    parser.add_argument("--out", help="the results directory (default evals/results/<UTC time>)")
    parser.add_argument("--worker-model", help="model of the role that the suite spawns; set in the isolated role copy")
    parser.add_argument("--worker-effort", choices=EFFORTS, help="model_reasoning_effort of that role copy")
    parser.add_argument("--pm-live", action="store_true", help="run the PM session case with a real Codex model")
    parser.add_argument("--pm-model", default="gpt-6.1-sol", help="explicit model for the PM live session")
    parser.add_argument("--pm-effort", choices=EFFORTS, default="medium",
                        help="explicit reasoning effort for the PM live session")
    parser.add_argument("--instruction-variant", choices=("baseline", "candidate"), default="baseline",
                        help="instruction overlay to load for a worker or PM live run")
    parser.add_argument("--codex-version", default=os.environ.get("IFE_CODEX_VERSION"),
                        help="Codex version used for every run in this comparison")
    parser.add_argument("--max-quota-percent", type=quota_limit, default=3.0, metavar="P|off",
                        help="stop when the shared ledger reaches P%% of weekly quota (default 3)")
    parser.add_argument("--quota-ledger", help="shared JSON quota ledger (read only for --regrade-pm)")
    parser.add_argument("--keep", action="store_true", help="keep each sandbox for inspection")
    parser.add_argument("--evals-dir", default=os.path.join(ROOT, "evals"), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.regrade_pm:
        if not args.out or not args.source_manifest or not args.quota_ledger or args.pm_live or args.append or args.keep:
            parser.error("--regrade-pm requires --out, --source-manifest and --quota-ledger without live options")
        try:
            destination = Path(args.out).resolve()
            root = Path(args.regrade_pm).resolve().parent
            if (destination.exists() or Path(args.out).is_symlink() or destination.is_relative_to(root)
                    or root.is_relative_to(destination)):
                raise CaseError("choose a new output directory outside the source")
            saved = regrade_pm(args.regrade_pm, args.source_manifest, args.quota_ledger)
            destination.mkdir(parents=True)
            for row in saved["records"]:
                folder = destination / row["case"] / f"run-{row['run']}"
                folder.mkdir(parents=True)
                write_json(str(folder / "record.json"), row)
            write_json(str(destination / "results.json"), saved)
            write_json(str(destination / "summary.json"), summarize(saved["records"]))
            return 0 if all(row["outcome"] == "pass" for row in saved["records"]) else 1
        except (CaseError, RuntimeError, OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            print(f"error: cannot regrade PM results: {error}", file=sys.stderr)
            return 2
    if args.source_manifest:
        parser.error("--source-manifest requires --regrade-pm")
    if args.run_offset < 0:
        parser.error("--run-offset must be zero or greater")
    if args.pm_live and args.suite != "pm":
        parser.error("--pm-live requires --suite pm")
    if args.pm_live and not args.quota_ledger:
        parser.error("--pm-live requires --quota-ledger")
    if args.pm_live and args.max_quota_percent is None:
        parser.error("--pm-live requires a weekly quota limit")

    try:
        cases = load_cases(args.evals_dir, args.suite, args.case, args.tag)
    except CaseError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if not cases:
        print("error: no case matches", file=sys.stderr)
        return 2
    # Large cases run last, so that a quota stop leaves the cheap cases measured.
    cases.sort(key=lambda case: "large" in case["tags"])

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = os.path.abspath(args.out or os.path.join(args.evals_dir, "results", stamp))
    os.makedirs(out, exist_ok=True)
    results = {"suite": args.suite, "worker_model": args.worker_model, "worker_effort": args.worker_effort,
               "dispatcher_model": DISPATCHER_MODEL, "started": stamp, "finished": None,
               "partial": False, "stop_reason": None, "quota_share": None,
               "quota_ledger_id": None, "weekly_window_minutes": None,
               "quota_samples": [], "records": []}
    result_path = os.path.join(out, "results.json")
    monitored = args.suite != "pm" or args.pm_live
    if monitored and args.max_quota_percent is not None and not args.quota_ledger:
        print("error: capped live runs require a seeded weekly quota ledger", file=sys.stderr)
        return 2
    if os.path.isfile(result_path) and not args.append:
        print("error: result file exists; use --append with the next run offset", file=sys.stderr)
        return 2
    if args.append and os.path.isfile(result_path):
        try:
            with open(result_path, encoding="utf-8") as handle:
                previous = json.load(handle)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            print("error: invalid existing result file", file=sys.stderr)
            return 2
        if (not isinstance(previous, dict) or previous.get("suite") != args.suite
                or previous.get("partial") or not isinstance(previous.get("records"), list)):
            print("error: existing results do not match this suite or are incomplete", file=sys.stderr)
            return 2
        if any(row.get("instruction_variant") != args.instruction_variant for row in previous["records"]):
            print("error: existing results use another instruction variant", file=sys.stderr)
            return 2
        results["records"] = previous["records"]
        results["started"] = previous.get("started", stamp)
    prior_samples = []
    quota_ledger_id = uuid.uuid4().hex if args.quota_ledger else None
    if args.quota_ledger:
        try:
            ledger = read_quota_ledger(args.quota_ledger)
        except CaseError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        prior_samples = [tuple(sample) for sample in ledger["samples"]]
        quota_ledger_id = ledger["id"]
        results["weekly_window_minutes"] = ledger.get("weekly_window_minutes")
        if monitored and args.max_quota_percent is not None and not usable_weekly_ledger(ledger):
            print("error: capped live runs require a non-empty 10080-minute quota ledger", file=sys.stderr)
            return 2
    args.quota_ledger_id = quota_ledger_id
    plan = [item for case in cases for item in run_plan(
        [case], args.runs or case.get("runs", 1), args.run_offset)]
    existing_ids = {(row.get("case"), row.get("run")) for row in results["records"] if isinstance(row, dict)}
    planned_ids = {(case["name"], number) for case, number in plan}
    if existing_ids & planned_ids:
        print("error: appended run numbers already exist", file=sys.stderr)
        return 2
    if any(os.path.exists(os.path.join(out, case["name"], f"run-{number}")) for case, number in plan):
        print("error: a planned run directory already exists", file=sys.stderr)
        return 2
    current_records = []
    for index, (case, run_number) in enumerate(plan):
        reason = quota_exceeded({"records": current_records}, out, args.max_quota_percent,
                                prior_samples) if monitored else None
        if reason:
            results.update(partial=True, stop_reason=reason)
            print(f"stopped: {reason}; {len(plan) - index} run(s) not started")
            break
        run_dir = os.path.join(out, case["name"], f"run-{run_number}")
        try:
            record = run_case(case, args.suite, run_number, args, run_dir)
        except (CaseError, RuntimeError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        results["records"].append(record)
        current_records.append(record)
        observed_windows = quota_windows(out, [record])
        valid_weekly = observed_windows == {WEEKLY_WINDOW_MINUTES}
        if args.quota_ledger:
            results["quota_ledger_id"] = quota_ledger_id
            cumulative = prior_samples + verified_quota_samples(out, current_records)
            results["quota_samples"] = [list(sample) for sample in cumulative]
            results["weekly_window_minutes"] = WEEKLY_WINDOW_MINUTES if valid_weekly else None
            results["quota_share"] = usage.quota_share([tuple(sample) for sample in results["quota_samples"]])
            write_json(args.quota_ledger, {"id": quota_ledger_id,
                                           "weekly_window_minutes": results["weekly_window_minutes"],
                                           "samples": results["quota_samples"]})
        elif valid_weekly:
            results["weekly_window_minutes"] = WEEKLY_WINDOW_MINUTES
        write_json(result_path, results)
        print(summary_line(record), flush=True)
        if monitored and args.max_quota_percent is not None:
            samples = prior_samples + verified_quota_samples(out, current_records)
            share = usage.quota_share(samples)
            if not valid_weekly or share is None or share >= args.max_quota_percent:
                no_quota = "no quota samples in the rollouts of the earlier runs; "
                no_quota += "start again with --max-quota-percent off to run without a limit"
                results.update(partial=True,
                               stop_reason=("weekly quota telemetry is missing or not verified" if args.pm_live
                                            else no_quota) if not valid_weekly or share is None else
                               f"quota share {share:g}% reached the limit of {args.max_quota_percent:g}%")
                break

    results["finished"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if args.quota_ledger:
        samples = prior_samples + verified_quota_samples(out, current_records)
    else:
        samples = verified_quota_samples(out, current_records)
    results["quota_samples"] = [list(sample) for sample in samples]
    results["quota_ledger_id"] = quota_ledger_id
    results["quota_share"] = usage.quota_share(samples)
    if args.quota_ledger:
        write_json(args.quota_ledger, {"id": quota_ledger_id,
                                       "weekly_window_minutes": results["weekly_window_minutes"],
                                       "samples": results["quota_samples"]})
    write_json(result_path, results)
    summary = {**summarize(results["records"]), "partial": results["partial"],
               "stop_reason": results["stop_reason"]}
    write_json(os.path.join(out, "summary.json"), summary)
    suite = summary["suite"]
    print(f"\n{suite['passed']} pass, {suite['failed']} fail, {suite['errors']} error of {suite['runs']} runs; "
          f"results in {out}")
    return 0 if suite["passed"] == suite["runs"] and not results["partial"] else 1


if __name__ == "__main__":
    sys.exit(main())
