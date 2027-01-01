#!/usr/bin/env python3
"""SessionStart hook: hand the issue-flow PM its mechanical preflight for free.

Wired by `hooks/hooks.json`. Phase 0 of the issue-flow skill opens with a
dozen steps, and several are pure bookkeeping — detect the remote, fetch it, list the
live integration branches, list worktrees from an earlier session, compare the labels against the
standard set, list what is parked. Re-deriving those with tool calls costs inference
every session; a hook costs CPU once, before the first turn. The fetch it runs is also
the mechanical fix for the stale-ref failure class the skill documents (a locate pass
reading a checkout one merge behind the remote).

Scope, deliberately narrow:

* **The digest only in an issue-flow project.** Every session gets the `ran` and
  `source` lines, because the PM reads a missing `ran` line as "hooks not trusted" and
  a first run has no config yet. The digest, the fetch, and the forge calls need a
  repository root that carries a committed `.issue-flow.json` — the file the run
  configuration writes.
* **Read-only, plus one `git fetch --prune`.** Nothing is created, labeled, or pushed.
  Label *creation* stays in Phase 0 where the PM can act on it; the hook only reports
  what is missing.
* **Forge queries are best-effort and GitHub-only for now.** They run through `gh` and
  are skipped — with a note saying so — when the CLI is absent, unauthenticated, or
  slow. Gitea sessions get the git-side digest and run their own `tea` queries in
  Phase 0.
* **A 40 s time budget.** `hooks/hooks.json` kills the hook at 55 s, and the slowest
  path takes about 75 s. Each subprocess timeout is the lesser of its own limit and the
  time left. After the budget is spent, the hook skips the remaining fetch, forge, and
  git steps and adds a truncation line. The `ran` and `source` lines still appear.
* **Fail open.** Any error, timeout, or unexpected payload exits 0, silently or with
  whatever partial digest was gathered. A convenience hook must never be the reason a
  session cannot start.

`ISSUE_FLOW_PREFLIGHT=off` disables it completely: no output at all. The PM's hook check
then cannot pass, because the `ran` line is missing, and the PM stops. Codex reads the
environment at session start.
"""

import json
import os
import shutil
import subprocess
import sys
import time

# Keep in sync with the bootstrap block in
# skills/issue-flow/references/labels.md — tests/test_preflight.py asserts this.
STANDARD_LABELS = (
    "status:ready",
    "status:in-progress",
    "status:in-review",
    "status:batched",
    "status:deploying",
    "status:deploy-failed",
    "status:awaiting-review",
    "status:blocked",
    "status:needs-feedback",
    "type:epic",
    "type:batch",
    "type:hotfix",
    "type:spec-update",
    "review:finding",
    "flow:status",
    "priority:high",
    "priority:low",
)

PARKED_LABELS = ("status:awaiting-review", "status:deploy-failed", "flow:status")

FETCH_TIMEOUT = 20
FORGE_TIMEOUT = 10
LIST_CAP = 10
TIME_BUDGET = 40
RECONCILE_LINE = "issue-flow: context compacted \u2014 reconcile before the next step"
TRUNCATED_LINE = "issue-flow preflight: digest truncated (time budget)"

# Monotonic deadline of the current digest, and whether a step was skipped for lack of time.
_deadline = None
_truncated = False


def budget_spent():
    return _deadline is not None and time.monotonic() >= _deadline


def off():
    setting = os.environ.get("ISSUE_FLOW_PREFLIGHT", "").strip().lower()
    return setting in {"off", "0", "false", "no"}


def run(cmd, cwd, timeout=5):
    """Command stdout, or None on any failure — the hook never raises over a tool."""
    global _truncated
    if _deadline is not None:
        left = _deadline - time.monotonic()
        if left <= 0:
            _truncated = True
            return None
        timeout = min(timeout, left)
    try:
        result = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout
        )
    except Exception:
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def repo_root(cwd):
    out = run(["git", "rev-parse", "--show-toplevel"], cwd)
    return out.strip() if out else None


def detect_remote(root):
    out = run(["git", "remote"], root)
    if not out:
        return None
    remotes = out.split()
    return "origin" if "origin" in remotes else (remotes[0] if remotes else None)


def default_branch(root, remote):
    out = run(["git", "symbolic-ref", "--short", f"refs/remotes/{remote}/HEAD"], root)
    if out:
        return out.strip().removeprefix(f"{remote}/")
    return None


def remote_branches(root, remote, patterns):
    args = ["git", "branch", "-r", "--format=%(refname:short)", "--list"]
    args += [f"{remote}/{p}" for p in patterns]
    out = run(args, root)
    return [line.strip() for line in out.splitlines() if line.strip()] if out else []


def leftover_worktrees(root):
    """Worktrees on issue/* or worktree-agent-* branches — a previous session's."""
    out = run(["git", "worktree", "list", "--porcelain"], root)
    if not out:
        return []
    leftovers, path = [], None
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree "):]
        elif line.startswith("branch "):
            branch = line[len("branch "):].removeprefix("refs/heads/")
            if branch.startswith("issue/") or branch.startswith("worktree-agent-"):
                leftovers.append(f"{path} ({branch})")
    return leftovers


def spec_branch_model(root):
    spec = os.path.join(root, "docs", "specs", "spec.md")
    try:
        with open(spec, encoding="utf-8") as handle:
            head = handle.read(4096)
    except OSError:
        return None
    if not head.startswith("---"):
        return None
    for line in head.split("\n---", 1)[0].splitlines():
        if line.strip().startswith("branch_model:"):
            return line.split(":", 1)[1].strip() or None
    return None


def plugin_version():
    """The installed plugin's version, from the manifest beside this hook."""
    manifest = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        os.pardir,
        ".codex-plugin",
        "plugin.json",
    )
    try:
        with open(manifest, encoding="utf-8") as handle:
            version = json.load(handle).get("version")
        return version if isinstance(version, str) and version else None
    except Exception:
        return None


def rtk_lines():
    """Report RTK installation and Codex hook evidence without changing configuration."""
    executable = shutil.which("rtk")
    if not executable:
        return ["- RTK: not installed"]
    try:
        version = subprocess.run([executable, "--version"], capture_output=True,
                                 text=True, timeout=3)
        if version.returncode:
            return ["- RTK: installed; hook status uncertain"]
        show = subprocess.run([executable, "init", "--codex", "--show"],
                              capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return ["- RTK: installed; hook status uncertain"]
    if show.returncode:
        return ["- RTK: installed; hook status uncertain"]
    if not all(f"{scope} hook:" in show.stdout for scope in ("Global", "Local")):
        return ["- RTK: installed; hook status uncertain"]
    scopes = [label for scope, label in (("Global", "globally"), ("Local", "locally"))
              if f"[ok] {scope} hook:" in show.stdout]
    if scopes:
        return [f"- RTK: Codex hook configured {' and '.join(scopes)}; execution unverified"]
    return ["- RTK: installed; Codex hook not configured"]


def version_line(root):
    """Report drift from the version that the Codex config records."""
    current = plugin_version()
    if not current:
        return None
    path = os.path.join(root, ".issue-flow.codex.json")
    try:
        with open(path, encoding="utf-8") as handle:
            codex_config = json.load(handle)
        last = codex_config.get("pluginVersion") if isinstance(codex_config, dict) else None
    except (OSError, json.JSONDecodeError):
        last = None
    if not isinstance(last, str) or not last:
        return (
            f"- plugin version: {current} (no pluginVersion recorded in "
            ".issue-flow.codex.json — first run or a pre-tracking config)"
        )
    if last == current:
        return f"- plugin version: {current} (matches the last run)"
    return (
        f"- plugin version: {current}, project last ran {last} — the plugin changed "
        "since this project's previous session. In step 11, walk the config against "
        "the current option tables: ask about any field the saved file lacks instead "
        "of silently defaulting it, then stamp the new version."
    )


def unattended_line(config):
    """Report saved approval only when the scheduler enables unattended work."""
    setting = os.environ.get("ISSUE_FLOW_UNATTENDED", "")
    if not setting or setting == "0":
        return None
    profile = config.get("unattended")
    if not isinstance(profile, dict):
        return "- unattended: STOP (no approved profile is saved)"
    if profile.get("approved") is not True:
        return "- unattended: STOP (operator approval is missing)"
    approver = profile.get("approvedBy")
    if not isinstance(approver, str) or not approver.strip():
        return "- unattended: STOP (approvedBy is blank)"
    run_length = profile.get("runLength")
    if not isinstance(run_length, dict):
        return "- unattended: STOP (runLength is missing)"
    mode = run_length.get("mode")
    if not isinstance(mode, str) or mode not in {"backlog", "open", "issues", "batches"}:
        return "- unattended: STOP (runLength mode is invalid)"
    if mode in {"issues", "batches"}:
        value = run_length.get("value")
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            return "- unattended: STOP (runLength value must be a positive integer)"
        limit = f"{mode}={value}"
    else:
        limit = mode
    return f"- unattended: approved by {approver.strip()}; runLength {limit}"


def committed_config(root):
    """Return the committed project configuration, or an empty value on failure."""
    try:
        result = subprocess.run(["git", "show", "HEAD:.issue-flow.json"], cwd=root,
                                capture_output=True, text=True, timeout=3)
        config = json.loads(result.stdout) if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        config = None
    return config if isinstance(config, dict) else {}


def gh_json(root, args):
    out = run(["gh"] + args, root, timeout=FORGE_TIMEOUT)
    if out is None:
        return None
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return None


def forge_lines(root, config):
    """Best-effort tracker facts via gh. Returns display lines; says when skipped."""
    if budget_spent():
        return []
    forge_type = (config.get("forge") or {}).get("type", "github")
    if forge_type != "github":
        return [f"- forge queries: skipped (forge is {forge_type} — run them in Phase 0)"]

    lines = []
    labels = gh_json(root, ["label", "list", "--limit", "200", "--json", "name"])
    if labels is None:
        return ["- forge queries: skipped (gh missing, unauthenticated, or slow — run them in Phase 0)"]
    have = {entry.get("name") for entry in labels}
    missing = [name for name in STANDARD_LABELS if name not in have]
    lines.append(
        "- missing standard labels: " + (", ".join(missing) if missing else "none")
    )

    prs = gh_json(
        root,
        ["pr", "list", "--state", "open", "--limit", "50",
         "--json", "number,title,isDraft,headRefName,baseRefName"],
    )
    if prs is not None:
        if prs:
            shown = [
                "#{number} {draft}{head} → {base}".format(
                    number=p.get("number"),
                    draft="(draft) " if p.get("isDraft") else "",
                    head=p.get("headRefName"),
                    base=p.get("baseRefName"),
                )
                for p in prs[:LIST_CAP]
            ]
            extra = f" (+{len(prs) - LIST_CAP} more)" if len(prs) > LIST_CAP else ""
            lines.append("- open PRs: " + "; ".join(shown) + extra)
        else:
            lines.append("- open PRs: none")

    issues = gh_json(
        root,
        ["issue", "list", "--state", "open", "--limit", "100",
         "--json", "number,title,labels"],
    )
    if issues is not None:
        parked = []
        for issue in issues:
            names = {label.get("name") for label in issue.get("labels", [])}
            hits = names.intersection(PARKED_LABELS)
            if hits:
                parked.append(f"#{issue.get('number')} [{', '.join(sorted(hits))}]")
        lines.append(
            "- parked/status issues: " + ("; ".join(parked[:LIST_CAP]) if parked else "none")
        )
    return lines


def ran_lines(source):
    """The lines the PM's hook check looks for (FR-plugin-packaging-26, -28)."""
    lines = [f"issue-flow preflight: ran {plugin_version() or 'unknown'}"]
    if source:
        lines.append(f"issue-flow preflight: source={source}")
    if source == "compact":
        # The PM loses track of live workers when Codex compacts its context.
        lines.append(RECONCILE_LINE)
    return lines


def digest(cwd, source):
    global _deadline, _truncated
    _deadline, _truncated = time.monotonic() + TIME_BUDGET, False
    root = repo_root(cwd)
    config_path = os.path.join(root, ".issue-flow.json") if root else None
    if not config_path or not os.path.isfile(config_path):
        # A first run has no config yet. The `ran` line must still appear, or the PM
        # reads the silence as "hooks not trusted". No fetch and no forge call here.
        lines = ran_lines(source)
        lines.extend(rtk_lines())
        if os.environ.get("ISSUE_FLOW_UNATTENDED", "") not in {"", "0"}:
            lines.append("- unattended: STOP (no committed .issue-flow.json)")
        if _truncated:
            lines.append(TRUNCATED_LINE)
        return "\n".join(lines)
    try:
        with open(config_path, encoding="utf-8") as handle:
            config = json.load(handle)
        if not isinstance(config, dict):
            config = {}
    except Exception:
        config = {}

    lines = ran_lines(source)
    lines.append("issue-flow preflight (mechanical facts, gathered by the SessionStart hook):")
    lines.extend(rtk_lines())

    unattended_enabled = bool(os.environ.get("ISSUE_FLOW_UNATTENDED", "") not in {"", "0"})
    unattended = unattended_line(committed_config(root) if unattended_enabled else config)
    if unattended:
        lines.append(unattended)
        if unattended.startswith("- unattended: STOP"):
            return "\n".join(lines)

    drift = version_line(root)
    if drift:
        lines.append(drift)

    remote = detect_remote(root)
    if remote:
        fetched = run(["git", "fetch", remote, "--prune", "--quiet"], root, FETCH_TIMEOUT)
        state = "fetched, refs current" if fetched is not None else "fetch FAILED — refs may be stale"
        lines.append(f"- remote: {remote} ({state})")
        branch = default_branch(root, remote)
        dev = bool(remote_branches(root, remote, ["dev", "develop", "development"]))
        model = spec_branch_model(root)
        lines.append(
            "- default branch: {d}; dev branch: {dev}; spec branch_model: {m}".format(
                d=branch or "unknown", dev="present" if dev else "absent", m=model or "none"
            )
        )
        integration = remote_branches(root, remote, ["epic/*", "batch/*"])
        lines.append(
            "- live integration branches: " + (", ".join(integration) if integration else "none")
        )
    else:
        lines.append("- remote: none detected (no fetch run)")

    leftovers = leftover_worktrees(root)
    # Not "leftovers": a parked issue's tree is kept on purpose (SKILL.md Phase 0
    # step 12), and only the tracker knows which issues are parked.
    lines.append(
        "- worktrees from an earlier session: "
        + (
            "; ".join(leftovers)
            + " — check each issue's status before removing: a parked issue's tree"
            " is kept on purpose (SKILL.md Phase 0 step 12)"
            if leftovers
            else "none"
        )
    )
    lines.extend(forge_lines(root, config))
    if _truncated or budget_spent():
        lines.append(TRUNCATED_LINE)
    lines.append(
        "(read-only snapshot — verify anything surprising; the judgment steps of "
        "Phase 0 are still yours)"
    )
    return "\n".join(lines)


def main():
    if off():
        return
    try:
        try:
            payload = json.load(sys.stdin)
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        source = payload.get("source")
        context = digest(
            payload.get("cwd") or os.getcwd(), source if isinstance(source, str) else None
        )
    except Exception:  # fail open — see the module docstring
        return
    if not context:
        return
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": context,
            }
        },
        sys.stdout,
    )


if __name__ == "__main__":
    main()
