"""Tests for hooks/preflight.py. Ported from upstream scripts/test-preflight.py.

Runs the hook as a subprocess fed a SessionStart payload on stdin, against throwaway git
repositories. Three properties matter: the hook prints the `ran` line in every session and
the digest only in a repository that carries `.issue-flow.json`, the digest reports the
facts Phase 0 would otherwise re-derive, and the hook fails open on anything it does not
understand. Forge queries run only
through their skip path, so the suite passes offline and unauthenticated.
"""

import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "preflight.py"
LABELS_MD = ROOT / "skills" / "issue-flow" / "references" / "labels.md"
# The Codex manifest path.
MANIFEST = ROOT / ".codex-plugin" / "plugin.json"
PAYLOAD = {"hook_event_name": "SessionStart", "source": "startup"}
FIXTURE = ROOT / "tests" / "fixtures" / "hooks" / "session_start.json"
HOOKS_JSON = ROOT / "hooks" / "hooks.json"
GUARD_ROLE = ROOT / "hooks" / "guard-role.py"


def git(repo, *args):
    result = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def make_project(base):
    """Return a repository with a local bare remote, an epic branch, and an issue-flow config."""
    remote = os.path.join(base, "remote.git")
    subprocess.run(["git", "init", "--bare", "-q", "-b", "main", remote], check=True)
    repo = os.path.join(base, "project")
    subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "test")
    with open(os.path.join(repo, "README.md"), "w", encoding="utf-8") as handle:
        handle.write("test\n")
    write_config(repo, {"version": 1, "forge": {"type": "gitea"}})
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    git(repo, "remote", "add", "origin", remote)
    git(repo, "push", "-q", "origin", "main")
    git(repo, "push", "-q", "origin", "main:refs/heads/dev")
    git(repo, "push", "-q", "origin", "main:refs/heads/epic/42-auth")
    return repo


def write_config(repo, config):
    with open(os.path.join(repo, ".issue-flow.json"), "w", encoding="utf-8") as handle:
        json.dump(config, handle)
    if os.path.isdir(os.path.join(repo, ".git")):
        git(repo, "add", ".issue-flow.json")
        git(repo, "commit", "-q", "-m", "save test config")


class PreflightTest(unittest.TestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.base = base.name
        self.project = make_project(self.base)

    def run_hook(self, payload, cwd, env=None):
        """Return the digest text the hook emitted, or None when it stayed silent."""
        environment = dict(os.environ)
        environment.pop("ISSUE_FLOW_PREFLIGHT", None)
        environment.update(env or {})
        result = subprocess.run(
            [sys.executable, str(HOOK)],
            input=payload if isinstance(payload, str) else json.dumps(payload),
            capture_output=True, text=True, cwd=cwd, env=environment, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        if not result.stdout.strip():
            return None
        specific = json.loads(result.stdout).get("hookSpecificOutput", {})
        self.assertEqual(specific.get("hookEventName"), "SessionStart")
        return specific.get("additionalContext")

    def digest(self):
        return self.run_hook(dict(PAYLOAD, cwd=self.project), self.project) or ""

    def not_a_repo(self):
        path = os.path.join(self.base, "notrepo")
        os.makedirs(path)
        return path

    def installed(self):
        return json.loads(MANIFEST.read_text(encoding="utf-8"))["version"]

    def test_prints_the_ran_line_in_a_project_without_an_issue_flow_config(self):
        plain = os.path.join(self.base, "plain")
        subprocess.run(["git", "init", "-q", "-b", "main", plain], check=True)
        out = self.run_hook(dict(PAYLOAD, cwd=plain), plain)
        self.assertEqual(out.splitlines()[:2], [
            f"issue-flow preflight: ran {self.installed()}",
            "issue-flow preflight: source=startup"])
        self.assertEqual(sum(line.startswith("- RTK:") for line in out.splitlines()), 1)

    def test_stops_an_unattended_run_without_a_project_config(self):
        plain = os.path.join(self.base, "unconfigured")
        subprocess.run(["git", "init", "-q", "-b", "main", plain], check=True)
        out = self.run_hook(dict(PAYLOAD, cwd=plain), plain, {"ISSUE_FLOW_UNATTENDED": "1"})
        self.assertIn("- unattended: STOP (no committed .issue-flow.json)", out)

    def test_prints_the_ran_line_in_a_directory_that_is_not_a_repository(self):
        not_repo = self.not_a_repo()
        out = self.run_hook(dict(PAYLOAD, cwd=not_repo), not_repo)
        self.assertEqual(out.splitlines()[0], f"issue-flow preflight: ran {self.installed()}")

    def test_makes_no_fetch_or_forge_call_without_an_issue_flow_config(self):
        plain = os.path.join(self.base, "plain")
        subprocess.run(["git", "init", "-q", "-b", "main", plain], check=True)
        log = os.path.join(self.base, "calls.log")
        fakes = os.path.join(self.base, "fakes")
        os.makedirs(fakes)
        for tool in ("git", "gh", "tea"):
            fake = os.path.join(fakes, tool)
            with open(fake, "w", encoding="utf-8") as handle:
                handle.write(f'#!/bin/sh\necho "{tool} $*" >> "{log}"\n')
            os.chmod(fake, 0o755)
        path = fakes + os.pathsep + os.environ["PATH"]
        self.run_hook(dict(PAYLOAD, cwd=plain), plain, env={"PATH": path})
        calls = Path(log).read_text(encoding="utf-8") if os.path.exists(log) else ""
        self.assertNotRegex(calls, r"fetch|^gh |^tea ")

    def test_stays_silent_when_the_kill_switch_is_off(self):
        out = self.run_hook(dict(PAYLOAD, cwd=self.project), self.project,
                            env={"ISSUE_FLOW_PREFLIGHT": "off"})
        self.assertIsNone(out)

    def test_reports_rtk_absent_when_no_executable_is_available(self):
        path = os.path.join(self.base, "empty-path")
        os.makedirs(path)
        digest = self.run_hook(dict(PAYLOAD, cwd=self.project), self.project,
                               env={"PATH": path})
        self.assertIn("- RTK: not installed", digest)

    def test_reports_rtk_installed_without_a_codex_hook(self):
        digest = self.rtk_digest("[--] Global hook: not found\n[--] Local hook: not found")
        self.assertIn("- RTK: installed; Codex hook not configured", digest)

    def test_reports_a_configured_rtk_hook_as_unverified(self):
        digest = self.rtk_digest("[ok] Global hook: /fixture/hooks.json\n"
                                 "[--] Local hook: not found")
        self.assertIn("- RTK: Codex hook configured globally; execution unverified", digest)

    def test_reports_a_project_rtk_hook_as_unverified(self):
        digest = self.rtk_digest("[--] Global hook: not found\n"
                                 "[ok] Local hook: /fixture/hooks.json")
        self.assertIn("- RTK: Codex hook configured locally; execution unverified", digest)

    def test_reports_uncertain_rtk_hook_status_once_when_show_fails(self):
        digest = self.rtk_digest(None)
        self.assertEqual(digest.count("- RTK: installed; hook status uncertain"), 1)

    def test_reports_uncertain_rtk_hook_status_when_show_output_is_unknown(self):
        digest = self.rtk_digest("RTK config output changed")
        self.assertEqual(digest.count("- RTK: installed; hook status uncertain"), 1)

    def rtk_digest(self, show_output):
        bindir = os.path.join(self.base, "rtk-bin")
        os.makedirs(bindir)
        executable = os.path.join(bindir, "rtk")
        result = "" if show_output is None else f"printf '%s\\n' '{show_output}'\n"
        with open(executable, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\n"
                         "if [ \"$1\" = --version ]; then echo 'rtk 1.4.0'; exit 0; fi\n"
                         "if [ \"$1\" = init ]; then\n"
                         + result +
                         ("exit 1\n" if show_output is None else "exit 0\n") +
                         "fi\nexit 2\n")
        os.chmod(executable, 0o755)
        return self.run_hook(dict(PAYLOAD, cwd=self.project), self.project,
                             env={"PATH": bindir + os.pathsep + os.environ["PATH"]})

    def test_reports_the_facts_phase_0_would_re_derive(self):
        digest = self.digest()
        for expected in ("issue-flow preflight", "remote: origin (fetched", "epic/42-auth",
                         "dev branch: present", "worktrees from an earlier session: none",
                         "forge queries: skipped (forge is gitea"):
            self.assertIn(expected, digest)

    def test_says_so_when_the_config_records_no_plugin_version(self):
        self.assertIn("no pluginVersion recorded", self.digest())

    def test_reads_the_codex_plugin_version_from_the_codex_config(self):
        installed = self.installed()
        with open(os.path.join(self.project, ".issue-flow.codex.json"), "w", encoding="utf-8") as handle:
            json.dump({"pluginVersion": installed}, handle)
        self.assertIn(f"plugin version: {installed} (matches the last run)", self.digest())

    def test_leaves_the_shared_plugin_version_unchanged(self):
        config_path = os.path.join(self.project, ".issue-flow.json")
        write_config(self.project, {"version": 1, "forge": {"type": "gitea"},
                                    "pluginVersion": "0.17.0"})
        before = Path(config_path).read_bytes()
        digest = self.digest()
        self.assertEqual(Path(config_path).read_bytes(), before)
        self.assertNotIn("project last ran 0.17.0", digest)

    def test_reports_a_matching_plugin_version(self):
        installed = json.loads(MANIFEST.read_text(encoding="utf-8"))["version"]
        with open(os.path.join(self.project, ".issue-flow.codex.json"), "w", encoding="utf-8") as handle:
            json.dump({"pluginVersion": installed}, handle)
        self.assertIn(f"plugin version: {installed} (matches the last run)", self.digest())

    def test_flags_a_stale_plugin_version_as_drift(self):
        installed = json.loads(MANIFEST.read_text(encoding="utf-8"))["version"]
        with open(os.path.join(self.project, ".issue-flow.codex.json"), "w", encoding="utf-8") as handle:
            json.dump({"pluginVersion": "0.0.1"}, handle)
        self.assertIn(f"plugin version: {installed}, project last ran 0.0.1", self.digest())

    def test_reports_the_saved_unattended_approval_and_run_length(self):
        write_config(self.project, {"version": 1, "forge": {"type": "gitea"},
                                    "unattended": {"approved": True, "approvedBy": "operator",
                                                   "runLength": {"mode": "batches", "value": 1}}})
        out = self.run_hook(dict(PAYLOAD, cwd=self.project), self.project,
                            {"ISSUE_FLOW_UNATTENDED": "1"})
        self.assertIn("- unattended: approved by operator; runLength batches=1", out)

    def test_stops_in_preflight_for_a_boolean_run_count(self):
        write_config(self.project, {"version": 1, "forge": {"type": "gitea"},
                                    "unattended": {"approved": True, "approvedBy": "operator",
                                                   "runLength": {"mode": "batches", "value": True}}})
        out = self.run_hook(dict(PAYLOAD, cwd=self.project), self.project,
                            {"ISSUE_FLOW_UNATTENDED": "1"})
        self.assertIn("- unattended: STOP (runLength value must be a positive integer)", out)

    def test_ignores_an_uncommitted_approval(self):
        with open(os.path.join(self.project, ".issue-flow.json"), "w", encoding="utf-8") as handle:
            json.dump({"version": 1, "unattended": {"approved": True, "approvedBy": "operator",
                                                      "runLength": {"mode": "batches", "value": 1}}}, handle)
        out = self.run_hook(dict(PAYLOAD, cwd=self.project), self.project,
                            {"ISSUE_FLOW_UNATTENDED": "1"})
        self.assertIn("- unattended: STOP (no approved profile is saved)", out)

    def test_disables_unattended_preflight_for_zero(self):
        write_config(self.project, {"version": 1, "forge": {"type": "gitea"},
                                    "unattended": {"approved": True, "approvedBy": "operator",
                                                   "runLength": {"mode": "batches", "value": 1}}})
        out = self.run_hook(dict(PAYLOAD, cwd=self.project), self.project,
                            {"ISSUE_FLOW_UNATTENDED": "0"})
        self.assertNotIn("- unattended:", out)

    def test_reads_the_branch_model_from_the_spec_front_matter(self):
        specs = os.path.join(self.project, "docs", "specs")
        os.makedirs(specs)
        with open(os.path.join(specs, "spec.md"), "w", encoding="utf-8") as handle:
            handle.write("---\nbranch_model: dev-and-live\n---\n# Spec\n")
        self.assertIn("spec branch_model: dev-and-live", self.digest())

    def test_reports_a_worktree_left_by_an_earlier_session_without_calling_it_removable(self):
        worktree = os.path.join(self.base, "leftover")
        git(self.project, "worktree", "add", "-q", "-b", "issue/7-fix", worktree)
        digest = self.digest()
        self.assertIn("issue/7-fix", digest)
        self.assertIn("check each issue's status before removing", digest)
        # "leftover" tells the PM to remove a tree that Phase 0 may keep.
        self.assertNotIn("leftover worktrees", digest)

    def test_output_starts_with_the_ran_line_and_the_plugin_version(self):
        installed = json.loads(MANIFEST.read_text(encoding="utf-8"))["version"]
        first = self.digest().splitlines()[0]
        self.assertEqual(first, f"issue-flow preflight: ran {installed}")

    def test_adds_the_source_line_for_compact(self):
        out = self.run_hook(dict(PAYLOAD, source="compact", cwd=self.project), self.project)
        self.assertIn("issue-flow preflight: source=compact", out.splitlines())

    def test_adds_the_reconcile_line_for_compact(self):
        out = self.run_hook(dict(PAYLOAD, source="compact", cwd=self.project), self.project)
        lines = out.splitlines()
        self.assertEqual(
            lines[2], "issue-flow: context compacted \u2014 reconcile before the next step")

    def test_adds_no_reconcile_line_for_startup(self):
        self.assertNotIn("reconcile", self.digest())

    def test_adds_the_source_line_for_the_recorded_live_payload(self):
        recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(recorded["hook_event_name"], "SessionStart")
        out = self.run_hook(dict(recorded, cwd=self.project), self.project)
        self.assertIn(f"issue-flow preflight: source={recorded['source']}", out.splitlines())

    def test_omits_the_source_line_when_the_payload_has_no_source(self):
        out = self.run_hook({"cwd": self.project}, self.project)
        self.assertNotIn("source=", out)

    def test_allows_and_exits_0_on_a_payload_of_not_json(self):
        out = self.run_hook("{not json", self.project)
        self.assertTrue(out.startswith("issue-flow preflight: ran "))

    def test_reports_rtk_for_malformed_stdin_outside_a_project(self):
        out = self.run_hook("", self.not_a_repo())
        self.assertTrue(out.startswith(f"issue-flow preflight: ran {self.installed()}"))
        self.assertEqual(sum(line.startswith("- RTK:") for line in out.splitlines()), 1)

    def test_keeps_the_git_side_digest_when_the_config_is_unreadable(self):
        with open(os.path.join(self.project, ".issue-flow.json"), "w", encoding="utf-8") as handle:
            handle.write("{broken json")
        self.assertIn("issue-flow preflight", self.digest())


class TimeBudgetTest(unittest.TestCase):
    """Drives preflight.digest in-process with a fake subprocess runner and a fake clock."""

    def setUp(self):
        spec = importlib.util.spec_from_file_location("preflight_under_test", HOOK)
        self.preflight = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.preflight)
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.root = base.name
        write_config(self.root, {"version": 1, "forge": {"type": "github"}})
        self.now = 0.0
        self.calls = []
        # The module object is private to this test, so patching its imports is safe.
        self.preflight.time = types.SimpleNamespace(monotonic=lambda: self.now)
        self.preflight.subprocess = types.SimpleNamespace(run=self.fake_run)

    def fake_run(self, cmd, **kwargs):
        self.calls.append(cmd)
        out = ""
        if cmd[:2] == ["git", "rev-parse"]:
            out = self.root + "\n"
        elif cmd[:2] == ["git", "remote"]:
            out = "origin\n"
        elif cmd[:2] == ["git", "fetch"]:
            self.now += 41  # the fetch spends the whole budget
        elif cmd[0] == "gh":
            out = "[]"
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    def digest(self):
        return self.preflight.digest(self.root, "startup")

    def test_emits_the_ran_line_when_the_time_budget_is_spent(self):
        lines = self.digest().splitlines()
        self.assertTrue(lines[0].startswith("issue-flow preflight: ran "))
        self.assertEqual(lines[1], "issue-flow preflight: source=startup")
        self.assertIn("issue-flow preflight: digest truncated (time budget)", lines)

    def test_skips_forge_calls_after_the_time_budget_is_spent(self):
        self.digest()
        self.assertEqual([c for c in self.calls if c[0] == "gh"], [])


class HooksFileTest(unittest.TestCase):
    def registrations(self):
        hooks = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))["hooks"]
        return {
            (event, entry.get("matcher")): [h["command"] for h in entry["hooks"]]
            for event, entries in hooks.items() for entry in entries
        }

    def test_registers_the_preflight_hook_on_session_start(self):
        self.assertEqual(self.registrations()[("SessionStart", None)],
                         ['python3 "$PLUGIN_ROOT/hooks/preflight.py"'])

    def test_registers_the_unattended_merge_guard_for_bash(self):
        self.assertIn('python3 "$PLUGIN_ROOT/hooks/guard-unattended-merge.py"',
                      self.registrations()[("PreToolUse", "Bash$")])

    def test_registers_the_spawn_guard_on_spawn_agent(self):
        self.assertEqual(self.registrations()[("PreToolUse", "spawn_agent$")],
                         ['python3 "$PLUGIN_ROOT/hooks/guard-spawn.py"'])

    def test_registers_the_role_guard_on_every_tool(self):
        self.assertEqual(self.registrations()[("PreToolUse", "*")],
                         ['python3 "$PLUGIN_ROOT/hooks/guard-role.py"'])

    def test_role_guard_allows_a_call_with_no_agent_type(self):
        result = subprocess.run([sys.executable, str(GUARD_ROLE)], capture_output=True,
                                text=True, input='{"tool_name": "Bash"}', timeout=30)
        self.assertEqual((result.returncode, result.stdout), (0, ""))


class LabelSyncTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("preflight", HOOK)
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)

    def test_keeps_the_standard_labels_in_sync_with_labels_md(self):
        documented = re.findall(r'^gh label create "([^"]+)"',
                                LABELS_MD.read_text(encoding="utf-8"), re.MULTILINE)
        self.assertTrue(documented, "could not parse the bootstrap labels out of labels.md")
        self.assertEqual(set(documented), set(self.module.STANDARD_LABELS))

    def test_keeps_every_parked_label_in_the_standard_labels(self):
        for parked in self.module.PARKED_LABELS:
            self.assertIn(parked, self.module.STANDARD_LABELS)


if __name__ == "__main__":
    unittest.main()
