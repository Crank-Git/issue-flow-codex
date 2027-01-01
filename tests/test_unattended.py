"""Test saved unattended approval and merge limits with recorded hook payloads."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
PREFLIGHT = ROOT / "hooks" / "preflight.py"
MERGE_GUARD = ROOT / "hooks" / "guard-unattended-merge.py"
PAYLOAD = ROOT / "tests" / "fixtures" / "hooks" / "pre_tool_use_bash.json"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class UnattendedProfileTest(unittest.TestCase):
    def test_reports_a_valid_profile_without_changing_it(self):
        preflight = load(PREFLIGHT, "preflight")
        config = {"unattended": {"approved": True, "approvedBy": "operator",
                                 "runLength": {"mode": "batches", "value": 1}}}
        before = json.dumps(config, sort_keys=True)
        with patch.dict(os.environ, {"ISSUE_FLOW_UNATTENDED": "1"}):
            line = preflight.unattended_line(config)
        self.assertEqual(line, "- unattended: approved by operator; runLength batches=1")
        self.assertEqual(json.dumps(config, sort_keys=True), before)

    def test_stops_when_approval_is_missing_or_invalid(self):
        preflight = load(PREFLIGHT, "preflight")
        cases = [None,
                 {"approved": False, "approvedBy": "operator", "runLength": {"mode": "batches", "value": 1}},
                 {"approved": True, "approvedBy": " ", "runLength": {"mode": "batches", "value": 1}},
                 {"approved": True, "approvedBy": "operator", "runLength": {"mode": "batches", "value": True}}]
        with patch.dict(os.environ, {"ISSUE_FLOW_UNATTENDED": "1"}):
            for profile in cases:
                with self.subTest(profile=profile):
                    self.assertTrue(preflight.unattended_line({"unattended": profile}).startswith(
                        "- unattended: STOP ("))

    def test_valid_profile_does_not_add_a_line_to_attended_preflight(self):
        preflight = load(PREFLIGHT, "preflight")
        with patch.dict(os.environ, {"ISSUE_FLOW_UNATTENDED": "0"}):
            self.assertIsNone(preflight.unattended_line({"unattended": {"approved": True}}))


class MergeGuardTest(unittest.TestCase):
    def setUp(self):
        self.guard = load(MERGE_GUARD, "merge_guard")
        self.payload = json.loads(PAYLOAD.read_text(encoding="utf-8"))

    def decision(self, command, base="epic/178-upstream-022", lookup_ok=True, setting="1"):
        self.payload["tool_input"] = {"command": command}
        with patch.dict(os.environ, {"ISSUE_FLOW_UNATTENDED": setting}), \
                patch.object(self.guard, "lookup_base", return_value=(base, lookup_ok)):
            return self.guard.decide(self.payload)

    def test_allows_a_numbered_merge_into_an_integration_branch(self):
        self.assertIsNone(self.decision("gh pr merge 52 --squash --body '[skip ci]'"))

    def test_denies_unknown_dev_and_live_bases(self):
        for base in (None, "dev", "main"):
            with self.subTest(base=base):
                reason = self.decision("gh pr merge 52", base=base)
                self.assertIn("integration branch", reason)

    def test_denies_a_merge_when_base_lookup_fails(self):
        reason = self.decision("gh pr merge 52", lookup_ok=False)
        self.assertIn("could not confirm", reason)

    def test_denies_direct_api_merge_writes(self):
        reason = self.decision("gh api repos/a/b/pulls/52/merge -X PUT")
        self.assertIn("merge", reason)

    def test_checks_a_merge_called_through_rtk(self):
        self.assertIsNone(self.decision("rtk gh pr merge 52 --squash"))

    def test_checks_a_merge_called_through_environment_wrappers(self):
        for command in ("env gh pr merge 52", "command gh pr merge 52", "rtk gh pr merge 52",
                        "bash -c 'gh pr merge 52'",
                        "time -p gh pr merge 52", "builtin gh pr merge 52"):
            with self.subTest(command=command):
                self.assertIn("integration branch", self.decision(command, base="dev"))
        for command in ("GH_REPO=owner/repo gh pr merge 52",
                        "env GH_REPO=owner/repo gh pr merge 52"):
            with self.subTest(command=command):
                self.assertIn("repository", self.decision(command))

    def test_checks_a_merge_after_global_repository_flags(self):
        reason = self.decision("gh --repo owner/repo pr merge 52", base="dev")
        self.assertIn("integration branch", reason)

    def test_denies_a_graphql_merge_write(self):
        command = "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'"
        self.assertIn("merge", self.decision(command))

    def test_allows_a_numbered_gitea_merge(self):
        self.assertIsNone(self.decision("tea pr merge 52 --style squash"))

    def test_checks_each_numbered_gitea_merge_form(self):
        for command in ("tea pulls merge 52", "tea pull merge 52", "tea pulls m 52", "tea m 52"):
            with self.subTest(command=command):
                self.assertIsNone(self.decision(command))

    def test_denies_an_api_merge_on_either_forge(self):
        for command in ("gh api repos/a/b/pulls/52/merge -X PUT",
                        "gh --repo a/b api repos/a/b/pulls/52/merge -X PUT",
                        "tea api -f state=closed /repos/a/b/pulls/52/merge",
                        "tea api graphql -f query='mutation { mergePullRequest(input: {}) { id } }'"):
            with self.subTest(command=command):
                self.assertIn("merge", self.decision(command))

    def test_allows_a_read_of_a_merge_endpoint(self):
        self.assertIsNone(self.decision("gh api repos/a/b/pulls/52/merge"))

    def test_allows_merge_help_and_auto_merge_disable_forms(self):
        for command in ("gh pr merge --help", "gh pr merge -h", "gh pr merge 52 --disable-auto",
                        "tea pr merge --help", "tea pr merge -h", "tea pr merge 52 --disable-auto"):
            with self.subTest(command=command):
                self.assertIsNone(self.decision(command))

    def test_denies_unsupported_merge_switches(self):
        for flag in ("--admin", "--rebase", "--auto"):
            with self.subTest(flag=flag):
                self.assertIn("numbered", self.decision(f"gh pr merge 52 {flag}"))

    def test_denies_a_merge_command_with_extra_positionals(self):
        self.assertIn("numbered", self.decision("gh pr merge 52 53"))

    def test_false_enables_the_guard(self):
        self.assertIn("integration branch", self.decision("gh pr merge 52", base="live",
                                                           setting="false"))

    def test_reads_a_github_base_from_the_forge(self):
        completed = subprocess.CompletedProcess([], 0, "epic/178-upstream-022\n", "")
        with patch.object(self.guard.subprocess, "run", return_value=completed) as run:
            base, confirmed = self.guard.lookup_base("gh", "52", "/tmp/worktree")
        self.assertTrue(confirmed)
        self.assertEqual(base, "epic/178-upstream-022")
        self.assertEqual(run.call_args.args[0][:4], ["gh", "pr", "view", "52"])

    def test_looks_up_the_base_in_the_selected_repository(self):
        completed = subprocess.CompletedProcess([], 0, "epic/178-upstream-022\n", "")
        with patch.object(self.guard.subprocess, "run", return_value=completed) as run:
            self.assertIsNone(self.guard.reason("gh --repo owner/repo pr merge 52", "/tmp/worktree"))
        self.assertEqual(run.call_args.args[0][-2:], ["--repo", "owner/repo"])

    def test_allows_unrecognized_payloads_and_attended_calls(self):
        self.assertIsNone(self.decision("git status --short"))
        with patch.dict(os.environ, {"ISSUE_FLOW_UNATTENDED": "0"}):
            self.assertIsNone(self.guard.decide(self.payload))


if __name__ == "__main__":
    unittest.main()
