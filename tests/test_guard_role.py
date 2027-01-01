"""Tests for hooks/guard-role.py.

Runs the hook as a subprocess fed a PreToolUse payload on stdin. The `Bash` and
`apply_patch` payloads are recorded from a live subagent (Codex 0.166.0, gpt-6-luna). The
spawn payloads copy the live `collaborationspawn_agent` tool name and field names.
"""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "guard-role.py"
FIXTURES = ROOT / "tests" / "fixtures" / "hooks"
APPLY_PATCH = json.loads((FIXTURES / "pre_tool_use_apply_patch.json").read_text())
OUTSIDE = json.loads((FIXTURES / "apply_patch_outside_worktree.json").read_text())
INSIDE = json.loads((FIXTURES / "apply_patch_inside_worktree.json").read_text())
BASH = json.loads((FIXTURES / "pre_tool_use_bash.json").read_text())


def payload(base, role, **changes):
    result = copy.deepcopy(base)
    if role is None:
        del result["agent_type"]
        del result["agent_id"]
    else:
        result["agent_type"] = role
    result.update(changes)
    return result


def bash(role, command):
    return payload(BASH, role, tool_input={"command": command})


def patch(role, *paths):
    text = "*** Begin Patch\n" + "".join(f"*** Add File: {p}\n+x\n" for p in paths) + "*** End Patch"
    return payload(APPLY_PATCH, role, tool_input={"command": text})


def worker_patch(*directives, **changes):
    """Build a worker apply_patch payload. A spawned worker's cwd is the PM's project root."""
    text = "*** Begin Patch\n" + "\n".join(directives) + "\n*** End Patch"
    return payload(OUTSIDE, "issue_worker", tool_input={"command": text}, **changes)


def spawn(role, spawned):
    return payload(BASH, role, tool_name="collaborationspawn_agent",
                   tool_input={"task_name": "t", "agent_type": spawned, "fork_turns": "none",
                               "message": "brief"})


def run(stdin, **env):
    if not isinstance(stdin, str):
        stdin = json.dumps(stdin)
    environment = {k: v for k, v in os.environ.items() if k != "ISSUE_FLOW_ROLE_GUARD"}
    environment.update(env)
    return subprocess.run([sys.executable, str(HOOK)], capture_output=True, text=True,
                          input=stdin, env=environment, timeout=30)


def decision(result):
    """Return (permissionDecision, reason) of a result, or (None, None) for an allow."""
    if not result.stdout:
        return None, None
    output = json.loads(result.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == "PreToolUse"
    return output["permissionDecision"], output["permissionDecisionReason"]


class RoleGuardTest(unittest.TestCase):
    def assertDenied(self, stdin, *words, **env):
        result = run(stdin, **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        kind, reason = decision(result)
        self.assertEqual(kind, "deny", result.stdout)
        for word in words:
            self.assertIn(word, reason)

    def assertAllowed(self, stdin, **env):
        result = run(stdin, **env)
        self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_denies_apply_patch_for_code_auditor(self):
        self.assertDenied(patch("code_auditor", "note.txt"), "code_auditor", "apply_patch")

    def test_denies_role_blocked_commands_with_and_without_rtk(self):
        for prefix in ("", "rtk "):
            with self.subTest(prefix=prefix):
                self.assertDenied(bash("code_auditor", prefix + "gh issue view 7 --json body"),
                                  "code_auditor", "gh issue")

    def test_denies_issue_worker_patch_outside_the_worktrees_by_absolute_path(self):
        self.assertDenied(OUTSIDE, "worktree", "/home/user/project/README.md")

    def test_allows_issue_worker_patch_inside_a_worktree_by_absolute_path(self):
        self.assertAllowed(INSIDE)

    def test_denies_issue_worker_patch_by_relative_path_into_the_project_checkout(self):
        self.assertDenied(worker_patch("*** Update File: README.md"),
                          "worktree", "README.md", ".worktrees/")

    def test_allows_issue_worker_patch_by_relative_path_under_worktrees(self):
        self.assertAllowed(worker_patch("*** Update File: .worktrees/worker_1/README.md"))

    def test_allows_issue_worker_patch_into_the_system_temp_directory(self):
        for root in (tempfile.gettempdir(), "/tmp", "/private/tmp", "/var/folders/ab/cd"):
            with self.subTest(root=root):
                self.assertAllowed(worker_patch(f"*** Add File: {root}/pr-body.md"))

    def test_denies_a_patch_to_the_project_checkout_when_the_project_lives_under_a_temp_dir(self):
        # On macOS, /tmp is a link to /private/tmp. On Linux, it is not.
        project = os.path.realpath("/tmp/proj")
        for path in (f"{project}/README.md", "/tmp/proj/README.md", "README.md"):
            with self.subTest(path=path):
                self.assertDenied(worker_patch(f"*** Update File: {path}", cwd=project),
                                  "worktree", "README.md")

    def test_allows_a_patch_to_a_worktree_when_the_project_lives_under_a_temp_dir(self):
        self.assertAllowed(worker_patch(
            "*** Update File: /private/tmp/proj/.worktrees/worker_1/README.md",
            cwd="/private/tmp/proj"))

    def test_allows_a_scratch_patch_in_a_temp_dir_outside_the_project(self):
        self.assertAllowed(worker_patch("*** Add File: /private/tmp/scratch/pr-body.md",
                                        cwd="/private/tmp/proj"))

    def test_denies_a_scratch_looking_path_that_is_inside_the_project(self):
        self.assertDenied(worker_patch("*** Add File: /private/tmp/proj/scratch/pr-body.md",
                                       cwd="/private/tmp/proj"), "worktree", "pr-body.md")

    def test_denies_issue_worker_patch_that_climbs_out_of_the_worktrees(self):
        for directive in ("Add File", "Update File", "Delete File", "Move to"):
            with self.subTest(directive=directive):
                self.assertDenied(worker_patch(
                    f"*** {directive}: /home/user/project/.worktrees/worker_1/../../README.md"),
                    "worktree", "README.md")

    def test_denies_issue_worker_move_out_of_the_worktrees(self):
        self.assertDenied(worker_patch(
            "*** Update File: .worktrees/worker_1/a.md", "*** Move to: skills/a.md"),
            "skills/a.md")

    def test_denies_spawn_of_issue_worker_from_issue_worker(self):
        self.assertDenied(spawn("issue_worker", "issue_worker"), "issue_worker", "spawn")

    def test_escalation_role_has_the_issue_worker_policy(self):
        policy = json.loads((ROOT / "hooks" / "role-policy.json").read_text(encoding="utf-8"))
        self.assertEqual(policy["issue_worker_escalated"], policy["issue_worker"])

    def test_denies_spawn_of_the_escalation_role_from_issue_worker(self):
        self.assertDenied(spawn("issue_worker", "issue_worker_escalated"), "issue_worker_escalated", "spawn")

    def test_denies_patch_outside_the_worktrees_for_the_escalation_role(self):
        self.assertDenied(payload(OUTSIDE, "issue_worker_escalated"), "worktree", "/home/user/project/README.md")
        self.assertAllowed(payload(INSIDE, "issue_worker_escalated"))

    def test_allows_spawn_of_another_role_from_issue_worker(self):
        self.assertAllowed(spawn("issue_worker", "code_auditor"))

    def test_allows_every_call_with_no_agent_type(self):
        for stdin in (patch(None, "note.txt"), bash(None, "git push origin main"),
                      spawn(None, "issue_worker")):
            self.assertAllowed(stdin)

    def test_off_allows_a_denied_call(self):
        stdin = patch("code_auditor", "note.txt")
        self.assertDenied(stdin)
        self.assertAllowed(stdin, ISSUE_FLOW_ROLE_GUARD="off")

    def test_allows_the_recorded_bash_call_of_code_auditor(self):
        self.assertAllowed(BASH)

    def test_denies_playwright_tools_for_code_auditor(self):
        self.assertDenied(payload(BASH, "code_auditor", tool_name="mcp__playwright__browser_click"),
                          "code_auditor", "mcp__playwright__")

    def test_denies_playwright_tools_for_review_scribe(self):
        self.assertDenied(payload(BASH, "review_scribe",
                                  tool_name="mcp__playwright__browser_click"),
                          "review_scribe", "mcp__playwright__")

    def test_denies_apply_patch_for_each_read_only_review_role(self):
        for role in ("code_auditor", "deploy_verifier"):
            with self.subTest(role=role):
                self.assertDenied(patch(role, "note.txt"), role, "apply_patch")

    def test_denies_apply_patch_for_criteria_checker(self):
        self.assertDenied(patch("criteria_checker", "note.txt"), "criteria_checker", "apply_patch")

    def test_denies_bash_prefixes_for_criteria_checker(self):
        for command in ("git commit -m x", "git push origin x", "git rebase main", "git reset --hard",
                        "git stash", "gh pr view 1", "tea pr list", "  git commit -m x"):
            with self.subTest(command=command):
                self.assertDenied(bash("criteria_checker", command), "criteria_checker")

    def test_allows_git_diff_for_criteria_checker(self):
        for command in ("git diff --stat origin/dev...HEAD", "git checkout -q --detach abc123",
                        "git -C . fetch origin", "teapot --help"):
            with self.subTest(command=command):
                self.assertAllowed(bash("criteria_checker", command))

    def test_allows_playwright_tools_for_ux_explorer(self):
        self.assertAllowed(payload(BASH, "ux_explorer", tool_name="mcp__playwright__browser_click"))

    def test_denies_bash_prefixes_for_each_role(self):
        cases = {
            "code_auditor": ["git commit -m x", "git push", "gh issue list", "gh pr view 1",
                             "tea issues", "  git commit -m x"],
            "review_scribe": ["git push --force origin x", "gh pr merge 3", "tea pr merge 3"],
            "deploy_verifier": ["git commit -m x", "git push"],
            "ux_explorer": ["git status"],
        }
        for role, commands in cases.items():
            for command in commands:
                with self.subTest(role=role, command=command):
                    self.assertDenied(bash(role, command), role)

    def test_allows_bash_commands_outside_the_prefixes(self):
        cases = [("code_auditor", "git status --short"), ("code_auditor", "teapot --help"),
                 ("review_scribe", "git push origin x"), ("review_scribe", "gh pr view 1"),
                 ("deploy_verifier", "gh pr view 1"), ("ux_explorer", "gitk"),
                 ("issue_worker", "git push origin x")]
        for role, command in cases:
            with self.subTest(role=role, command=command):
                self.assertAllowed(bash(role, command))

    def test_denies_apply_patch_and_spawn_for_ci_watcher(self):
        self.assertDenied(patch("ci_watcher", "note.txt"), "ci_watcher")
        self.assertDenied(spawn("ci_watcher", "code_auditor"), "ci_watcher")

    def test_denies_apply_patch_for_deploy_verifier(self):
        self.assertDenied(patch("deploy_verifier", "note.txt"), "deploy_verifier")

    def test_denies_ux_explorer_patch_outside_its_scratch_directory(self):
        self.assertDenied(patch("ux_explorer", ".worktrees/review/t1/a.md", "src/app.py"),
                          "ux_explorer", ".worktrees/review/")
        self.assertDenied(patch("ux_explorer", ".worktrees/review/../../src/app.py"), "ux_explorer")
        self.assertDenied(patch("ux_explorer", "/etc/passwd"), "ux_explorer")

    def test_allows_ux_explorer_patch_inside_its_scratch_directory(self):
        self.assertAllowed(patch("ux_explorer", ".worktrees/review/t1/a.md"))
        self.assertAllowed(patch("ux_explorer", "/home/user/project/.worktrees/review/t1/a.md"))

    def test_allows_an_unknown_role(self):
        self.assertAllowed(patch("default", "note.txt"))

    def test_allows_a_payload_that_is_not_json(self):
        self.assertAllowed("not json")

    def test_allows_a_payload_whose_tool_input_is_a_string(self):
        self.assertAllowed(payload(APPLY_PATCH, "ux_explorer", tool_input="raw"))
        self.assertAllowed(payload(BASH, "code_auditor", tool_input="git push"))


if __name__ == "__main__":
    unittest.main()
