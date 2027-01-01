"""Tests for trusted tracker reads and the shell read guard."""

import contextlib
import io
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
READER_PATH = ROOT / "scripts" / "trusted_text.py"
GUARD_PATH = ROOT / "hooks" / "guard-tracker-read.py"
HOOKS_PATH = ROOT / "hooks" / "hooks.json"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Calls:
    """Return fixture records for one forge command at a time."""

    def __init__(self, answers):
        self.answers = answers
        self.commands = []

    def __call__(self, command):
        self.commands.append(command)
        key = " ".join(command)
        endpoint = next((word.lstrip("/") for word in command
                         if word.startswith(("repos/", "/repos/"))), "")
        if not endpoint:
            endpoint = next((word for word in command if word.startswith("/user")), "")
        for match, answer in self.answers:
            path, _, query = endpoint.partition("?")
            match_path, separator, match_query = match.partition("?")
            query_matches = not separator or query.startswith(match_query)
            if ((match == "graphql" and "graphql" in command)
                    or (path.endswith(match_path) and query_matches)):
                return 0, json.dumps(answer), ""
        return 1, "", f"no fixture for {key}"


class TrustedTextTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader_module = load(READER_PATH, "trusted_text")

    def reader(self, forge, answers):
        calls = Calls(answers)
        return self.reader_module.Reader(forge, "owner/repo", run=calls), calls

    def test_returns_writer_text_and_withholds_an_unknown_comment_author(self):
        reader, calls = self.reader("github", [
            ("issues/4", {"body": "writer body", "title": "Writer title", "state": "open",
                           "html_url": "https://github.com/owner/repo/issues/4",
                           "user": {"login": "author"}, "labels": []}),
            ("collaborators/author/permission", {"permission": "write"}),
            ("issues/4/comments?", [{"body": "known", "user": {"login": "author"},
                                     "html_url": "comment"},
                                    {"body": "secret", "user": {"login": "stranger"},
                                     "html_url": "unknown"}]),
            ("collaborators/stranger/permission", {"permission": "read"}),
        ])

        result = reader.read(4)

        self.assertTrue(result["accepted"])
        self.assertEqual(result["body"], "writer body")
        self.assertEqual([item["body"] for item in result["comments"]], ["known"])
        self.assertEqual(result["heldBack"], [{"author": "stranger", "kind": "comment", "url": "unknown"}])
        self.assertTrue(any("collaborators/stranger/permission" in " ".join(cmd) for cmd in calls.commands))

    def test_accepts_outside_text_and_removes_comments_and_invisible_characters(self):
        reader, _ = self.reader("github", [
            ("issues/5", {"body": "safe\u200b<!-- marker --> text", "title": "Ti<!--gone-->tle",
                           "state": "open", "html_url": "https://github.com/owner/repo/issues/5",
                           "user": {"login": "outside"}, "labels": [{"name": "status:ready"}]}),
            ("collaborators/outside/permission", {"permission": "read"}),
            ("issues/5/events?", [{"event": "labeled", "created_at": "2026-01-01T00:00:00Z",
                                   "actor": {"login": "writer"}, "label": {"name": "status:ready"}}]),
            ("graphql", {"data": {"repository": {"issueOrPullRequest": {
                "lastEditedAt": None, "userContentEdits": {"pageInfo": {"hasNextPage": False}, "nodes": []}}}}}),
            ("collaborators/writer/permission", {"permission": "maintain"}),
            ("issues/5/comments?", []),
        ])

        result = reader.read(5)

        self.assertTrue(result["accepted"])
        self.assertEqual(result["title"], "Title")
        self.assertEqual(result["body"], "safe text")

    def test_revokes_acceptance_after_a_later_outside_edit(self):
        reader, _ = self.reader("github", [
            ("issues/6", {"body": "outside edit", "title": "Report", "state": "open",
                           "html_url": "https://github.com/owner/repo/issues/6",
                           "user": {"login": "outside"}, "labels": [{"name": "status:ready"}]}),
            ("collaborators/outside/permission", {"permission": "read"}),
            ("issues/6/events?", [{"event": "labeled", "created_at": "2026-01-01T00:00:00Z",
                                   "actor": {"login": "writer"}, "label": {"name": "status:ready"}}]),
            ("graphql", {"data": {"repository": {"issueOrPullRequest": {
                "lastEditedAt": "2026-01-02T00:00:00Z", "editor": {"login": "outside"},
                "userContentEdits": {"pageInfo": {"hasNextPage": False}, "nodes": []}}}}}),
            ("collaborators/writer/permission", {"permission": "write"}),
            ("issues/6/comments?", []),
        ])

        result = reader.read(6)

        self.assertFalse(result["accepted"])
        self.assertIsNone(result["body"])
        self.assertIn("edited after", result["reason"])

    def test_does_not_accept_an_outside_gitea_issue_when_permission_history_fails(self):
        reader, _ = self.reader("gitea", [
            ("issues/7", {"body": "report", "title": "Report", "state": "open",
                           "html_url": "https://forge.test/owner/repo/issues/7",
                           "user": {"login": "outside"}, "labels": [{"name": "status:ready"}]}),
            ("collaborators/outside/permission", {"permission": "read"}),
            ("/user", {"login": "operator"}),
            ("issues/7/timeline?", {"message": "not readable"}),
            ("issues/7/comments?", []),
        ])

        result = reader.read(7)

        self.assertFalse(result["accepted"])
        self.assertIsNone(result["body"])

    def test_accepts_a_gitea_issue_after_a_writer_adds_status_ready(self):
        reader, _ = self.reader("gitea", [
            ("issues/10", {"body": "safe<!-- marker --> text", "title": "Report", "state": "open",
                            "html_url": "https://forge.test/owner/repo/issues/10",
                            "user": {"login": "outside"}, "labels": [{"name": "status:ready"}]}),
            ("collaborators/outside/permission", {"permission": "read"}),
            ("/user", {"login": "operator"}),
            ("issues/10/timeline?", [{"type": "label", "created_at": "2026-01-01T00:00:00Z",
                                      "user": {"login": "writer"}, "label": {"name": "status:ready"},
                                      "body": "1"}]),
            ("collaborators/writer/permission", {"permission": "write"}),
            ("issues/10/comments?", []),
        ])

        result = reader.read(10)

        self.assertTrue(result["accepted"])
        self.assertEqual(result["body"], "safe text")

    def test_revokes_gitea_acceptance_after_an_outside_title_edit(self):
        reader, _ = self.reader("gitea", [
            ("issues/15", {"body": "outside edit", "title": "Changed report", "state": "open",
                            "html_url": "https://forge.test/owner/repo/issues/15",
                            "user": {"login": "outside"}, "labels": [{"name": "status:ready"}]}),
            ("collaborators/outside/permission", {"permission": "read"}),
            ("/user", {"login": "operator"}),
            ("issues/15/timeline?", [
                {"type": "label", "created_at": "2026-01-01T00:00:00Z", "user": {"login": "writer"},
                 "label": {"name": "status:ready"}, "body": "1"},
                {"type": "change_title", "created_at": "2026-01-02T00:00:00Z",
                 "user": {"login": "outside"}},
            ]),
            ("collaborators/writer/permission", {"permission": "write"}),
            ("issues/15/comments?", []),
        ])

        result = reader.read(15)

        self.assertFalse(result["accepted"])
        self.assertIsNone(result["title"])

    def test_withholds_a_gitea_review_from_an_unknown_author(self):
        reader, _ = self.reader("gitea", [
            ("issues/16", {"body": "writer body", "title": "Pull request", "state": "open",
                            "html_url": "https://forge.test/owner/repo/pulls/16",
                            "pull_request": {"url": "api"}, "user": {"login": "author"}, "labels": []}),
            ("collaborators/author/permission", {"permission": "write"}),
            ("issues/16/comments?", []),
            ("pulls/16/reviews?", [{"id": 4, "body": "hidden review", "state": "REQUEST_CHANGES",
                                     "user": {"login": "unknown"}, "html_url": "review"}]),
            ("pulls/16/reviews/4/comments?", []),
            ("collaborators/unknown/permission", {"permission": "read"}),
            ("/user", {"login": "operator"}),
        ])

        result = reader.read(16)

        self.assertEqual(result["comments"], [])
        self.assertEqual(result["heldBack"], [{"author": "unknown", "kind": "review", "url": "review"}])

    def test_withholds_a_github_review_from_an_unknown_author(self):
        reader, _ = self.reader("github", [
            ("issues/11", {"body": "writer body", "title": "Pull request", "state": "open",
                           "html_url": "https://github.com/owner/repo/pull/11",
                           "pull_request": {"url": "api"}, "user": {"login": "author"}, "labels": []}),
            ("collaborators/author/permission", {"permission": "write"}),
            ("issues/11/comments?", []),
            ("pulls/11/reviews?", [{"body": "hidden review", "state": "CHANGES_REQUESTED",
                                     "user": {"login": "unknown"}, "html_url": "review"}]),
            ("pulls/11/comments?", []),
            ("collaborators/unknown/permission", {"permission": "read"}),
        ])

        result = reader.read(11)

        self.assertEqual(result["comments"], [])
        self.assertEqual(result["heldBack"], [{"author": "unknown", "kind": "review", "url": "review"}])

    def test_reads_every_page_until_the_forge_returns_no_new_records(self):
        reader, calls = self.reader("github", [
            ("issues/12/events?per_page=100&page=1", [{"id": 1}]),
            ("issues/12/events?per_page=100&page=2", [{"id": 2}]),
            ("issues/12/events?per_page=100&page=3", []),
        ])

        result = reader.pages("issues/12/events")

        self.assertEqual([row["id"] for row in result], [1, 2])
        self.assertEqual(len(calls.commands), 3)

    def test_rejects_an_item_from_a_host_that_does_not_match_the_repository(self):
        reader, _ = self.reader("github", [
            ("issues/13", {"body": "text", "html_url": "https://github.com/owner/repo/issues/13"}),
        ])
        reader.hosts = {"forge.example"}

        with self.assertRaises(self.reader_module.ReadError):
            reader.item(13)

    def test_selects_the_github_enterprise_host_from_the_matching_remote(self):
        def run(command):
            self.assertEqual(command, ["git", "remote", "-v"])
            return 0, "origin\thttps://github.enterprise.example/owner/repo.git (fetch)\n", ""

        host, hosts = self.reader_module.github_host("owner/repo", run=run)

        self.assertEqual(host, "github.enterprise.example")
        self.assertEqual(hosts, {"github.enterprise.example"})

    def test_raw_cli_failure_writes_no_body_or_markers(self):
        output, error = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error), \
                patch.object(self.reader_module, "run_command", return_value=(1, "", "denied")):
            result = self.reader_module.main(["14", "--repo", "owner/repo", "--forge", "github",
                                              "--host", "github.com", "--raw"])

        self.assertEqual(result, 1)
        self.assertEqual(output.getvalue(), "")

    def test_returns_no_raw_text_after_a_failed_read(self):
        reader, _ = self.reader("github", [("issues/8?", {"message": "API denied"})])

        with self.assertRaises(self.reader_module.ReadError):
            reader.raw(8)

    def test_raw_read_preserves_writer_markers(self):
        reader, _ = self.reader("github", [
            ("issues/9", {"body": "before<!-- marker -->after",
                           "html_url": "https://github.com/owner/repo/issues/9",
                           "user": {"login": "author"}}),
            ("collaborators/author/permission", {"permission": "write"}),
            ("graphql", {"data": {"repository": {"issueOrPullRequest": {
                "lastEditedAt": None, "userContentEdits": {"pageInfo": {"hasNextPage": False}, "nodes": []}}}}}),
        ])

        self.assertEqual(reader.raw(9), "before<!-- marker -->after")

    def test_acceptance_is_not_reset_when_status_ready_returns_inside_five_seconds(self):
        reader, _ = self.reader("github", [])
        reader.can_write = lambda login: login == "writer"
        history = [
            (self.reader_module.when("2026-01-01T00:00:00Z"), "writer", "status:ready", True),
            (self.reader_module.when("2026-01-01T00:00:10Z"), "writer", "status:ready", False),
            (self.reader_module.when("2026-01-01T00:00:14Z"), "writer", "status:ready", True),
        ]

        self.assertEqual(reader.accepted_at(history), history[0][0])

    def test_guard_denies_direct_body_reads_through_rtk_in_a_worktree(self):
        guard = load(GUARD_PATH, "guard_tracker_read")
        for prefix in ("", "rtk "):
            with self.subTest(prefix=prefix):
                denied = guard.find_read(prefix + "gh issue view 9 --json number,body")
                self.assertIsNotNone(denied)

    def test_guard_denies_direct_body_reads_from_a_codex_pretooluse_payload(self):
        guard = load(GUARD_PATH, "guard_tracker_read_payload")
        fixture = (ROOT / "tests" / "fixtures" / "hooks" / "pre_tool_use_bash.json").read_text()
        for prefix in ("", "rtk "):
            with self.subTest(prefix=prefix):
                payload = json.loads(fixture)
                payload["cwd"] = str(ROOT)
                payload["tool_input"]["command"] = prefix + "gh issue view 9 --json number,body"
                source, output = io.StringIO(json.dumps(payload)), io.StringIO()
                with contextlib.redirect_stdout(output), patch.object(guard.sys, "stdin", source):
                    guard.main()

                result = json.loads(output.getvalue())["hookSpecificOutput"]
                self.assertEqual(result["hookEventName"], "PreToolUse")
                self.assertEqual(result["permissionDecision"], "deny")

    def test_guard_allows_metadata_reads_needed_by_the_wait_sweep(self):
        guard = load(GUARD_PATH, "guard_tracker_read")

        for prefix in ("", "rtk "):
            with self.subTest(prefix=prefix):
                self.assertIsNone(guard.find_read(
                    prefix + "gh issue list --json number,state,labels"))
                self.assertIsNone(guard.find_read(
                    prefix + "gh pr list --json number,state,baseRefName"))

    def test_registers_the_tracker_read_guard_for_bash_calls(self):
        hooks = json.loads(HOOKS_PATH.read_text(encoding="utf-8"))
        entries = hooks["hooks"]["PreToolUse"]

        self.assertIn({"type": "command", "command":
                       'python3 "$PLUGIN_ROOT/hooks/guard-tracker-read.py"'},
                      next(entry["hooks"] for entry in entries if entry["matcher"] == "Bash$"))

    def test_guard_denies_body_api_reads_and_allows_metadata_api_reads(self):
        guard = load(GUARD_PATH, "guard_tracker_read")

        self.assertIsNotNone(guard.find_read("gh api repos/o/r/issues/3"))
        self.assertIsNone(guard.find_read("gh api repos/o/r/issues/3 --jq '.number, .state'"))
        self.assertIsNotNone(guard.find_read("tea api /repos/o/r/issues/3"))
        self.assertIsNone(guard.find_read("tea api /repos/o/r/issues/3 | jq '.number, .state'"))

    def test_guard_exits_zero_for_an_unexpected_payload(self):
        result = subprocess.run([sys.executable, str(GUARD_PATH)], input="{}", text=True,
                                capture_output=True, timeout=5)

        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
