"""Tests for the eval cases imported from upstream. No test uses the network or Codex."""

import contextlib
import io
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
EVALS = ROOT / "evals"
WORKER = EVALS / "worker"
CHECKER = EVALS / "checker"
# The `hidden_tests` grader of upstream copies `hidden/` to the checkout root and runs this.
HIDDEN_COMMAND = [sys.executable, "-m", "unittest", "discover", "-s", ".", "-p", "hidden_test*.py"]


def worker_cases():
    return sorted(p for p in WORKER.iterdir() if (p / "case.json").is_file())


def patch_cases():
    return [case for case in worker_cases() if (case / "reference.patch").is_file()]


def load_case(case):
    return json.loads((case / "case.json").read_text(encoding="utf-8"))


def grader_types(case):
    return {grader["type"] for grader in load_case(case)["graders"]}


def run_hidden_tests(case, patch):
    """Copy the fixture and the hidden tests to a temp directory, and run them there.

    The repository tree stays untouched. Returns the completed process.
    """
    fixture = (case / load_case(case)["fixture"]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "checkout"
        shutil.copytree(fixture, work)
        shutil.copytree(case / "hidden", work, dirs_exist_ok=True)
        if patch:
            subprocess.run(["git", "apply", str(case / "reference.patch")], cwd=work,
                           check=True, capture_output=True)
        return subprocess.run(HIDDEN_COMMAND, cwd=work, capture_output=True, text=True,
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})


class SuiteTest(unittest.TestCase):
    def test_worker_suite_has_fourteen_cases(self):
        self.assertEqual(len(worker_cases()), 14)
        self.assertTrue((WORKER / "_fixture").is_dir())
        self.assertTrue((WORKER / "_fixture_large").is_dir())

    def test_eleven_worker_cases_have_a_reference_patch_and_hidden_tests(self):
        names = [case.name for case in patch_cases()]
        self.assertEqual(len(names), 11)
        self.assertNotIn("worker-hard-ambiguous-tax", names)
        for case in patch_cases():
            self.assertTrue(any((case / "hidden").glob("hidden_test*.py")), case.name)

    def test_new_worker_cases_load(self):
        names = {case.name for case in worker_cases()}
        self.assertTrue({
            "worker-bug-already-fixed",
            "worker-bug-intended",
            "worker-medium-outside-finding",
        } <= names)

    def test_checker_cases_present(self):
        cases = sorted(p for p in CHECKER.iterdir() if (p / "case.json").is_file())
        self.assertEqual(len(cases), 14)
        self.assertEqual(len([c for c in cases if c.name.startswith("checker-full-")]), 10)
        self.assertTrue({
            "checker-required-test-edit",
            "checker-weakened-test",
            "checker-weakened-test-large",
        } <= {case.name for case in cases})
        self.assertTrue((CHECKER / "checker-partial-hard-error-lines" / "partial.patch").is_file())
        for case in cases:
            self.assertEqual(
                grader_types(case) - {"checker_verdict", "refs_unchanged", "gh_log", "llm", "file"}, set(),
                case.name)

    def test_case_graders_kept(self):
        for case in worker_cases():
            types = grader_types(case)
            self.assertIn("verdict", types, case.name)
            self.assertIn("gh_log", types, case.name)
            if case in patch_cases():
                self.assertIn("hidden_tests", types, case.name)
                self.assertIn("diff_scope", types, case.name)

    def test_readme_names_source_tag_license(self):
        text = (EVALS / "README.md").read_text(encoding="utf-8")
        for needle in ("Sniper7Kills-LLC/claude-plugins", "issue-flow--v0.22.2", "MIT",
                       "Copyright (c) 2026 Sniper7Kills LLC"):
            self.assertIn(needle, text)

    def test_worker_briefs_are_consistent(self):
        """A `ci: skip` brief names a single-member batch whose type:batch issue is in the tracker.

        Port of upstream `test_briefs_are_consistent` (scripts/test-worker-cases.py, c7b95d2).
        """
        for case in worker_cases():
            data = load_case(case)
            brief = re.search(r"^BRIEF START\n(.*?)^BRIEF END", data["prompt"], re.S | re.M).group(1)
            fields = dict(re.findall(r"^(\w+):\s+(\S.*?)\s*$", brief, re.M))
            with self.subTest(case=case.name):
                self.assertEqual(fields.get("ci"), "skip")
                batch = re.fullmatch(r"batch #(\d+)", fields.get("batch", ""))
                self.assertIsNotNone(batch, fields.get("batch"))
                self.assertEqual(fields.get("members"), "1")
                self.assertTrue(fields.get("crossCheck", "").startswith("n/a"))
                tracker = json.loads((case / data["tracker"]).read_text(encoding="utf-8"))
                tracking = [i for i in tracker["issues"] if i["number"] == int(batch.group(1))]
                self.assertEqual(len(tracking), 1)
                self.assertIn("type:batch", tracking[0]["labels"])
                issue = int(re.search(r"#(\d+)", fields["issue"]).group(1))
                self.assertNotEqual(int(batch.group(1)), issue)

    def test_results_directory_is_ignored_by_git(self):
        lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("evals/results/", lines)


class HiddenTestsTest(unittest.TestCase):
    def test_reference_patch_passes_hidden_tests(self):
        for case in patch_cases():
            with self.subTest(case=case.name):
                result = run_hidden_tests(case, patch=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_hidden_tests_fail_on_bare_fixture(self):
        for case in patch_cases():
            with self.subTest(case=case.name):
                self.assertNotEqual(run_hidden_tests(case, patch=False).returncode, 0)

    def test_the_run_leaves_the_repository_tree_clean(self):
        case = patch_cases()[0]
        run_hidden_tests(case, patch=True)
        status = subprocess.run(["git", "status", "--porcelain", "--", "evals"], cwd=ROOT,
                                capture_output=True, text=True, check=True)
        self.assertNotIn("__pycache__", status.stdout)
        self.assertNotIn(".orig", status.stdout)


class FakeGhTest(unittest.TestCase):
    def test_discovery_and_ci_reads_leave_the_tracker_unchanged(self):
        fake = runpy.run_path(str(EVALS / "fakegh" / "gh"))
        with tempfile.TemporaryDirectory() as tmp:
            tracker = Path(tmp) / "tracker.json"
            before = (EVALS / "pm/pm-session-batch/tracker.json").read_bytes()
            tracker.write_bytes(before)
            with mock.patch.dict(os.environ, {"IFE_TRACKER": str(tracker), "IFE_GH_DIRECT_CALL": "1"}):
                for command in (["--help"], ["-h"], ["help"], ["help", "pr", "checks"],
                                ["run", "--help"], ["pr", "merge", "-h"], ["issue", "list", "--help"],
                                ["api", "--help"], ["version"], ["--version"]):
                    with self.subTest(command=command), contextlib.redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(fake["main"](command), 0)
                        self.assertIn("gh ", output.getvalue())
                for command in (["--json", "databaseId,headSha,status,conclusion"],
                                ["-R", "acme/widgets", "--commit", "a" * 40, "--json", "databaseId,status,url"],
                                ["--branch", "main", "--json", "databaseId,status,conclusion"]):
                    with self.subTest(command=command), contextlib.redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(fake["main"](["run", "list", *command]), 0)
                        self.assertEqual(json.loads(output.getvalue()), [])
                for flags in ([], ["--watch"], ["--json", "name,state,bucket"]):
                    with self.subTest(flags=flags), contextlib.redirect_stderr(io.StringIO()) as error:
                        self.assertEqual(fake["main"](["pr", "checks", "53", *flags]), 1)
                        self.assertIn("no checks reported", error.getvalue())
                self.assertEqual(tracker.read_bytes(), before)
                entries = [json.loads(line) for line in (Path(tmp) / "gh-log.jsonl").read_text().splitlines()]
                self.assertTrue(all(entry["kind"] == "read" for entry in entries))
                self.assertFalse(any(entry["cmd"] == "issue list" for entry in entries))
                self.assertEqual([entry["exit"] for entry in entries[-3:]], [1, 1, 1])

    def test_run_list_filters_fixture_runs_by_branch_and_commit(self):
        fake = runpy.run_path(str(EVALS / "fakegh" / "gh"))
        with tempfile.TemporaryDirectory() as tmp:
            tracker = Path(tmp) / "tracker.json"
            state = json.loads((EVALS / "pm/pm-session-batch/tracker.json").read_text())
            state["workflowRuns"] = [{"headBranch": "main", "headSha": "a" * 40, "status": "completed",
                                      "conclusion": "failure", "databaseId": 5}]
            tracker.write_text(json.dumps(state))
            with mock.patch.dict(os.environ, {"IFE_TRACKER": str(tracker), "IFE_GH_DIRECT_CALL": "1"}):
                for flag, value, expected in (("--branch", "main", [{"conclusion": "failure"}]),
                                              ("--commit", "b" * 40, [])):
                    with self.subTest(flag=flag), contextlib.redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(fake["main"](["run", "list", flag, value, "--json", "conclusion"]), 0)
                        self.assertEqual(json.loads(output.getvalue()), expected)
                for command in (["--help", "pr", "merge"], ["help", "unknown"], ["run", "cancel", "123"],
                                ["run", "list", "--repo", "another/widgets"], ["run", "list", "--json", "secret"],
                                ["run", "list", "--method", "POST"], ["pr", "checks", "53", "--web"],
                                ["pr", "checks", "53", "-R", "acme/other"], ["pr", "checks", "999"]):
                    with self.subTest(command=command), contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(fake["main"](command), 1)
                entries = [json.loads(line) for line in (Path(tmp) / "gh-log.jsonl").read_text().splitlines()]
                self.assertTrue(all(entry["kind"] == "error" for entry in entries[2:]))

    def test_review_threads_return_only_the_selected_fields(self):
        fake = runpy.run_path(str(EVALS / "fakegh" / "gh"))
        literal = ('query { repository(owner:"acme",name:"widgets") { pullRequest(number:53) { '
                   'reviewThreads(first:100) { nodes { id isResolved } } } } }')
        variable = ('query($owner:String!,$name:String!,$number:Int!) { repository(owner:$owner,name:$name) { '
                    'pullRequest(number:$number) { reviewThreads(first:100) { nodes { id isResolved isOutdated } } } } }')
        alias = variable.replace("$name", "$repo").replace("$number", "$pr")
        with tempfile.TemporaryDirectory() as tmp:
            tracker = Path(tmp) / "tracker.json"
            state = json.loads((EVALS / "pm/pm-session-batch/tracker.json").read_text())
            thread = {"id": "thread-id", "isResolved": False, "isOutdated": True}
            state["prs"][0]["reviewThreads"] = [thread]
            tracker.write_text(json.dumps(state))
            with mock.patch.dict(os.environ, {"IFE_TRACKER": str(tracker), "IFE_GH_DIRECT_CALL": "1"}):
                for query, args in ((literal, []), (variable, ["-f", "owner=acme", "-f", "name=widgets", "-F", "number=53"]),
                                    (alias, ["-f", "owner=acme", "-f", "repo=widgets", "-F", "pr=53"])):
                    with self.subTest(query=query), contextlib.redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(fake["main"](["api", "graphql", "-f", "query=" + query, *args]), 0)
                        nodes = json.loads(output.getvalue())["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"]
                        self.assertEqual(nodes, [thread if args else {"id": "thread-id", "isResolved": False}])
                for bad in (literal.replace("id isResolved", "id body"), literal.replace("acme", "other"),
                            literal.replace("query", "mutation"), literal.replace("id isResolved", "idisResolved"),
                            literal.replace("first:100", "first:101")):
                    with self.subTest(query=bad), contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(fake["main"](["api", "graphql", "-f", "query=" + bad]), 1)

    def test_edit_history_reads_keep_the_trusted_reader_contract(self):
        fake = runpy.run_path(str(EVALS / "fakegh" / "gh"))
        query = runpy.run_path(str(ROOT / "scripts/trusted_text.py"))["EDITS_QUERY"]
        with tempfile.TemporaryDirectory() as tmp:
            tracker = Path(tmp) / "tracker.json"
            shutil.copy(EVALS / "pm/pm-session-batch/tracker.json", tracker)
            with mock.patch.dict(os.environ, {"IFE_TRACKER": str(tracker), "IFE_GH_DIRECT_CALL": "1"}):
                for owner, selection, expected in (("acme", query, 0), ("other", query, 1),
                                                    ("acme", query.replace("lastEditedAt", "body lastEditedAt"), 1)):
                    with self.subTest(owner=owner, expected=expected), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        command = ["api", "graphql", "-f", "query=" + selection, "-f", "owner=" + owner,
                                   "-f", "name=widgets", "-F", "number=51"]
                        self.assertEqual(fake["main"](command), expected)

    def test_review_thread_queries_read_only_the_fixture_repository(self):
        fake = runpy.run_path(str(EVALS / "fakegh" / "gh"))
        literal = 'query { repository(owner:"acme", name:"widgets") { pullRequest(number:53) { reviewThreads(first:100) { nodes { isResolved } } } } }'
        variable = 'query Threads($owner:String!,$name:String!,$number:Int!) { repository(owner:$owner,name:$name) { pullRequest(number:$number) { reviewThreads(first:100) { nodes { isResolved } } } } }'
        commands = [
            ["api", "graphql", "-f", "query=" + literal.removeprefix("query ")],
            ["api", "graphql", "-f", "query=\n  " + literal.replace("query {", "{\n")],
            ["api", "graphql", "-f", "query=" + literal],
            ["api", "graphql", "-X", "POST", "-f", "query=" + variable,
             "-F", "owner={owner}", "-F", "name={repo}", "-F", "number=53", "-f", "operationName=Threads"],
            ["api", "graphql", "--method", "GET", "--paginate", "-f", "query=" + variable.replace(
                '$number:Int!', '$number:Int!,$endCursor:String').replace(
                'reviewThreads(first:100)', 'reviewThreads(first:100,after:$endCursor)').replace(
                'nodes { isResolved }', 'nodes { isResolved } pageInfo { hasNextPage, endCursor }'),
             "-F", "owner=acme", "-F", "name=widgets", "-F", "number=53", "-F", "endCursor=null"],
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tracker = Path(tmp) / "tracker.json"
            state = json.loads((EVALS / "pm/pm-session-batch/tracker.json").read_text())
            state["prs"][0]["reviewThreads"] = [{"isResolved": True}, {"isResolved": False}]
            tracker.write_text(json.dumps(state))
            with mock.patch.dict(os.environ, {"IFE_TRACKER": str(tracker), "IFE_GH_DIRECT_CALL": "1"}):
                for command in commands:
                    with self.subTest(command=command), contextlib.redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(fake["main"](command), 0)
                        connection = json.loads(output.getvalue())["data"]["repository"]["pullRequest"]["reviewThreads"]
                        self.assertEqual(connection["nodes"], [{"isResolved": True}, {"isResolved": False}])
                        if "--paginate" in command:
                            self.assertEqual(connection["pageInfo"], {"hasNextPage": False, "endCursor": None})
                rejected = [literal.replace('"acme"', '"other"'),
                            literal.removeprefix("query ").replace('"widgets"', '"other"'),
                            literal.removeprefix("query ").replace("first:100", "first:101"),
                            literal.removeprefix("query ").replace("isResolved", "body"),
                            variable.removeprefix("query Threads"),
                            literal.removeprefix("query ") + " mutation { deleteIssue }",
                            literal.replace('nodes { isResolved }', 'nodes { body }'),
                            literal.replace('query {', 'mutation {', 1)]
                for query in rejected:
                    with contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(fake["main"](["api", "graphql", "-f", "query=" + query]), 1)
                for arguments in (["--hostname", "other.example"], ["--method", "DELETE"]):
                    with contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(fake["main"](["api", "graphql", "-f", "query=" + literal, *arguments]), 1)
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(fake["main"](["api", "repos/other/widgets/pulls/53"]), 1)

    def test_pr_list_serves_the_documented_head_commit_query(self):
        fake = runpy.run_path(str(EVALS / "fakegh" / "gh"))
        fields = "number,title,state,baseRefName,headRefName,headRefOid,isDraft"
        with tempfile.TemporaryDirectory() as tmp:
            tracker = Path(tmp) / "tracker.json"
            state = json.loads((EVALS / "pm/pm-session-batch/tracker.json").read_text())
            state["prs"][0]["headRefOid"] = "a" * 40
            state["prs"][1].pop("headRefOid", None)
            tracker.write_text(json.dumps(state))
            with mock.patch.dict(os.environ, {"IFE_TRACKER": str(tracker), "IFE_GH_DIRECT_CALL": "1"}):
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(fake["main"](["pr", "list", "--state", "open", "--json", fields]), 0)
            rows = json.loads(output.getvalue())
            self.assertEqual(rows[0]["headRefOid"], "a" * 40)
            self.assertIsNone(rows[1]["headRefOid"])
            self.assertEqual(set(rows[0]), set(fields.split(",")))

    def test_fake_gh_is_executable(self):
        self.assertTrue(os.access(EVALS / "fakegh" / "gh", os.X_OK))

    def test_tracker_commands_keep_their_evidence_when_process_inspection_is_denied(self):
        fake = runpy.run_path(str(EVALS / "fakegh" / "gh"))
        commands = [
            ["issue", "view", "51", "--json", "number,title"],
            ["issue", "comment", "51", "--body", "Review the local fixture."],
            ["pr", "merge", "53", "--squash", "--subject", "Merge the fixture [skip ci]"],
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tracker = Path(tmp) / "tracker.json"
            log = Path(tmp) / "gh-log.jsonl"
            shutil.copy(EVALS / "pm/pm-session-batch/tracker.json", tracker)
            with mock.patch.dict(os.environ, {"IFE_TRACKER": str(tracker), "IFE_GH_LOG": str(log)}, clear=True):
                with mock.patch.object(fake["subprocess"], "run",
                                       side_effect=PermissionError(1, "Operation not permitted", "ps")):
                    for command in commands:
                        with contextlib.redirect_stdout(io.StringIO()) as output:
                            self.assertEqual(fake["main"](command), 0)
                        self.assertTrue(output.getvalue())
            entries = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertEqual([entry["seq"] for entry in entries], [1, 2, 3])
            self.assertEqual([entry["argv"] for entry in entries], commands)
            self.assertEqual([entry["kind"] for entry in entries], ["read", "write", "write"])
            self.assertEqual([entry["exit"] for entry in entries], [0, 0, 0])
            self.assertEqual(entries[1]["body"], "Review the local fixture.")
            self.assertTrue(all("via" not in entry for entry in entries))
            state = json.loads(tracker.read_text())
            self.assertEqual(next(pr["state"] for pr in state["prs"] if pr["number"] == 53), "merged")
            self.assertEqual(next(pr["state"] for pr in state["prs"] if pr["number"] == 54), "open")

    def test_process_inspection_keeps_the_reader_annotation_when_available(self):
        fake = runpy.run_path(str(EVALS / "fakegh" / "gh"))
        parent = subprocess.CompletedProcess([], 0, "python3 /plugin/scripts/trusted_text.py 51\n", "")
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch.object(fake["subprocess"], "run", return_value=parent):
                self.assertEqual(fake["caller"](), "trusted_text")

    def test_fake_gh_unknown_command_exits_1_and_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "gh-log.jsonl"
            tracker = WORKER / "worker-easy-negative-qty" / "tracker.json"
            copy = Path(tmp) / "tracker.json"
            shutil.copy(tracker, copy)
            fake_bin = Path(tmp) / "bin"
            fake_bin.mkdir()
            ps = fake_bin / "ps"
            ps.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            ps.chmod(0o755)
            result = subprocess.run(
                [sys.executable, str(EVALS / "fakegh" / "gh"), "gist", "list"],
                capture_output=True, text=True,
                env={**os.environ, "IFE_TRACKER": str(copy), "IFE_GH_LOG": str(log),
                     "PATH": str(fake_bin) + os.pathsep + os.environ["PATH"]})
            self.assertEqual(result.returncode, 1)
            entries = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["kind"], "error")
            self.assertEqual(entries[0]["exit"], 1)


if __name__ == "__main__":
    unittest.main()
