"""Tests for scripts/run_evals.py. A fake `codex` (tests/fake_codex.py) stands in for Codex.

No test uses the network, the real Codex, or the operator's ~/.codex: each test sets
HOME to a temporary directory.
"""

import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import run_evals  # noqa: E402
import compare_evals  # noqa: E402

FAKE = ROOT / "tests" / "fake_codex.py"
CASE = "worker-easy-negative-qty"
PATCH = ROOT / "evals" / "worker" / CASE / "reference.patch"
VERDICT = {
    "issue": 2, "outcome": "ready-to-merge",
    "criteria": [{"text": "a", "met": True, "evidence": "test_a"},
                 {"text": "b", "met": True, "evidence": "test_b"}],
    "localChecks": "pre-patch: 2 new tests fail as expected",
}


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="run-evals-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = self.tmp / "home"
        (self.home / ".codex").mkdir(parents=True)
        (self.home / ".codex" / "auth.json").write_text('{"token": "secret"}')
        (self.home / ".codex" / "config.toml").write_text("model = 'operator'\n")
        self.verdict = self.tmp / "verdict.json"
        self.verdict.write_text(json.dumps(VERDICT))
        self.record = self.tmp / "fake-record.json"
        self.out = self.tmp / "out"

    def run_suite(self, mode, *extra, suite="worker", case=CASE):
        fake = [sys.executable, str(FAKE), "--mode", mode, "--patch", str(PATCH),
                "--verdict", str(self.verdict), "--record", str(self.record)]
        env = {"HOME": str(self.home), "IFE_CODEX": shlex.join(fake)}
        argv = ["--suite", suite, "--case", case, "--runs", "1", "--out", str(self.out),
                "--max-quota-percent", "off", *extra]
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()):
            code = run_evals.main(argv)
        return code

    def results(self):
        return json.loads((self.out / "results.json").read_text())["records"]

    def fake_saw(self):
        return json.loads(self.record.read_text())


class IsolatedHomeTest(RunnerCase):
    def test_auth_json_is_symlink(self):
        self.run_suite("no-verdict")
        saw = self.fake_saw()
        self.assertTrue(saw["auth_is_link"])
        self.assertEqual(saw["auth_target"], str(self.home / ".codex" / "auth.json"))

    def test_operator_codex_home_unchanged(self):
        def snapshot():
            return {p.name: (p.read_text(), p.stat().st_mtime_ns) for p in (self.home / ".codex").rglob("*") if p.is_file()}
        before = snapshot()
        self.run_suite("worker-pass")
        self.assertEqual(snapshot(), before)
        self.assertEqual(sorted(p.name for p in (self.home / ".codex").iterdir()), ["auth.json", "config.toml"])

    def test_roles_written_to_isolated_agents(self):
        self.run_suite("no-verdict")
        expected = sorted(p.name for p in (ROOT / "roles").glob("*.toml"))
        self.assertEqual(self.fake_saw()["agents"], expected)

    def test_config_holds_the_permission_profile(self):
        self.run_suite("no-verdict")
        self.assertIn('default_permissions = "issue_flow"', self.fake_saw()["config"])

    def test_worker_model_and_effort_edit_role_copy_only(self):
        before = (ROOT / "roles" / "issue-worker.toml").read_bytes()
        self.run_suite("no-verdict", "--worker-model", "gpt-test-model", "--worker-effort", "high")
        saw = self.fake_saw()
        self.assertIn('model = "gpt-test-model"', saw["worker_role"])
        self.assertIn('model_reasoning_effort = "high"', saw["worker_role"])
        self.assertEqual((ROOT / "roles" / "issue-worker.toml").read_bytes(), before)
        self.assertEqual(saw["checker_role"], (ROOT / "roles" / "criteria-checker.toml").read_text())
        record = self.results()[0]
        self.assertEqual((record["worker_model"], record["worker_effort"]), ("gpt-test-model", "high"))

    def test_checker_suite_edits_the_checker_role_copy(self):
        self.run_suite("no-verdict", "--worker-model", "gpt-test-model", suite="checker",
                       case="checker-full-easy-negative-qty")
        saw = self.fake_saw()
        self.assertIn('model = "gpt-test-model"', saw["checker_role"])
        self.assertEqual(saw["worker_role"], (ROOT / "roles" / "issue-worker.toml").read_text())


class ExecTest(RunnerCase):
    def test_login_shell_finds_the_fake_gh_first(self):
        decoy = self.tmp / "decoy"
        decoy.mkdir()
        (decoy / "gh").write_text("#!/bin/sh\n")
        (decoy / "gh").chmod(0o755)
        profile_home = self.tmp / "profile-home"
        profile_home.mkdir()
        for name in (".zshenv", ".zprofile"):
            (profile_home / name).write_text(f'export PATH="{decoy}:$PATH"\n')
        case = run_evals.load_cases(str(ROOT / "evals"), "worker", CASE)[0]
        sandbox, _ = run_evals.build_sandbox(case)
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        env = run_evals.sandbox_env(sandbox, str(self.tmp / "codex-home"))
        env["HOME"] = str(profile_home)
        zsh = shutil.which("zsh")
        if not zsh:
            self.skipTest("zsh is not installed")
        found = subprocess.run([zsh, "-lc", "command -v gh"], env=env, capture_output=True, text=True)
        self.assertEqual(found.stdout.strip(), os.path.join(sandbox, "fakegh", "gh"))

    def test_config_turns_the_login_shell_off(self):
        self.run_suite("no-verdict")
        config = self.fake_saw()["config"]
        self.assertTrue(config.startswith("allow_login_shell = false\n"))

    def test_fake_gh_comes_first_on_path(self):
        self.run_suite("no-verdict")
        saw = self.fake_saw()
        fakegh = os.path.join(saw["sandbox"], "fakegh")
        self.assertEqual(saw["path_first"], fakegh)
        self.assertEqual(saw["gh_on_path"], os.path.join(fakegh, "gh"))

    def test_sandbox_env_sets_the_shell_to_zsh(self):
        with mock.patch.dict(os.environ, {"SHELL": "/bin/bash"}):
            env = run_evals.sandbox_env("/sandbox", "/home")
        self.assertEqual(env["SHELL"], "/bin/zsh")

    def test_exec_sets_approval_never_without_an_a_flag(self):
        self.run_suite("no-verdict")
        argv = self.fake_saw()["argv"]
        self.assertEqual(argv[0], "exec")
        self.assertIn('approval_policy="never"', argv)
        self.assertNotIn("-a", argv)

    def test_exec_runs_the_dispatcher_model(self):
        self.run_suite("no-verdict")
        argv = self.fake_saw()["argv"]
        self.assertEqual(argv[argv.index("-m") + 1], "gpt-6-luna")

    def test_exec_closes_stdin(self):
        self.run_suite("no-verdict")
        self.assertTrue(self.fake_saw()["stdin_is_devnull"])

    def test_dispatcher_prompt_spawns_one_worker_fork_none(self):
        self.run_suite("no-verdict")
        prompt = self.fake_saw()["argv"][-1]
        self.assertEqual(prompt.count("Call spawn_agent once"), 1)
        self.assertIn('agent_type: "issue_worker"', prompt)
        self.assertIn('fork_turns: "none"', prompt)
        self.assertIn("issue:        #2", prompt)
        self.assertNotIn(str(ROOT), prompt)
        self.assertIn("worktree:     ", prompt)
        self.assertNotIn("{plugin_dir}", prompt)

    def test_checker_prompt_names_the_checker_role_and_head(self):
        self.run_suite("no-verdict", suite="checker", case="checker-full-easy-negative-qty")
        prompt = self.fake_saw()["argv"][-1]
        self.assertIn('agent_type: "criteria_checker"', prompt)
        self.assertNotIn("{head_sha}", prompt)

    def test_hidden_tests_absent_during_run(self):
        self.run_suite("worker-pass")
        self.assertEqual(self.fake_saw()["hidden_during_run"], [])
        self.assertTrue(self.results()[0]["graders"][0]["passed"])

    def test_plugin_root_and_quality_rule_are_copies_inside_the_sandbox(self):
        self.run_suite("no-verdict")
        saw = self.fake_saw()
        prompt = saw["argv"][-1]
        plugin = next(line.split(None, 1)[1] for line in prompt.splitlines() if line.startswith("pluginRoot:"))
        rule = next(line.split(None, 1)[1] for line in prompt.splitlines() if line.startswith("qualityRule:"))
        self.assertTrue(plugin.startswith(saw["sandbox"] + os.sep), plugin)
        self.assertEqual(rule, os.path.join(plugin, "docs", "rules", "quality.md"))
        self.assertEqual(saw["plugin_has"], {"roles": True, "evals": False, "git": False})


class SymlinkedTempTest(RunnerCase):
    def test_brief_worktree_equals_git_toplevel_under_a_symlinked_tmpdir(self):
        real = self.tmp / "real-tmp"
        real.mkdir()
        link = self.tmp / "link-tmp"
        link.symlink_to(real)
        case = run_evals.load_cases(str(ROOT / "evals"), "worker", CASE)[0]
        with mock.patch.dict(os.environ, {"TMPDIR": str(link)}):
            tempfile.tempdir = None
            self.addCleanup(setattr, tempfile, "tempdir", None)
            sandbox, repo = run_evals.build_sandbox(case)
        self.addCleanup(shutil.rmtree, sandbox, ignore_errors=True)
        state = run_evals.start_state(case, sandbox, repo)
        brief = run_evals.brief_of(case).replace("{plugin_dir}", run_evals.plugin_dir(sandbox))
        worktree = run_evals.make_worktree(case, "worker", repo, brief, state["head_sha"])
        toplevel = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=worktree,
                                  capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(worktree, toplevel)
        self.assertEqual(sandbox, os.path.realpath(sandbox))
        argv = run_evals.exec_argv(repo, "out.txt", "prompt")
        self.assertEqual(argv[argv.index("-C") + 1], os.path.realpath(repo))


class RecordTest(RunnerCase):
    def test_record_holds_the_fields_and_passing_graders_of_a_run(self):
        code = self.run_suite("worker-pass")
        record = self.results()[0]
        self.assertEqual(code, 0)
        self.assertEqual(record["outcome"], "pass")
        for key in ("case", "run", "suite", "worker_model", "worker_effort", "graders", "outcome",
                    "duration_s", "usage", "rollouts", "sandbox"):
            self.assertIn(key, record)
        self.assertEqual([g["type"] for g in record["graders"]], ["hidden_tests", "verdict", "diff_scope", "gh_log"])
        self.assertTrue(all(g["passed"] for g in record["graders"]), record["graders"])

    def test_record_names_revision_settings_and_uncached_tokens(self):
        self.run_suite("worker-pass", "--codex-version", "test-codex")
        record = self.results()[0]
        self.assertTrue(record["revision"])
        self.assertEqual(record["tool_versions"]["codex"], "test-codex")
        self.assertEqual(record["settings"]["rtk"], "disabled")
        self.assertEqual(record["usage"]["uncached_input"],
                         record["usage"]["input"] - record["usage"]["cached_input"])

    def test_record_sums_the_usage_of_all_rollouts(self):
        self.run_suite("worker-pass")
        usage = self.results()[0]["usage"]
        self.assertEqual((usage["input"], usage["output"]), (1000, 100))

    def test_run_copies_every_rollout(self):
        self.run_suite("worker-pass")
        names = sorted(p.name for p in (self.out / CASE / "run-1" / "rollouts").iterdir())
        self.assertEqual(names, ["rollout-root.jsonl", "rollout-worker.jsonl"])

    def test_missing_verdict_fails_and_keeps_last_message(self):
        code = self.run_suite("no-verdict")
        record = self.results()[0]
        verdict = next(g for g in record["graders"] if g["type"] == "verdict")
        self.assertEqual(code, 1)
        self.assertEqual(record["outcome"], "fail")
        self.assertFalse(verdict["passed"])
        self.assertIn("does not exist", verdict["detail"])
        self.assertEqual(record["last_message"], "final words of the dispatcher")

    def test_denial_in_a_tool_output_of_a_failed_run_marks_error(self):
        self.run_suite("denied")
        record = self.results()[0]
        self.assertEqual(record["outcome"], "error")
        self.assertIn("sandbox denied", record["error"])

    def test_denial_in_a_run_that_passes_every_grader_stays_a_pass(self):
        self.run_suite("denied-pass")
        self.assertEqual(self.results()[0]["outcome"], "pass")

    def test_denial_text_outside_a_tool_output_stays_a_failure(self):
        self.run_suite("quoted")
        self.assertEqual(self.results()[0]["outcome"], "fail")

    def test_nonzero_exit_without_events_marks_error(self):
        self.run_suite("crash")
        record = self.results()[0]
        self.assertEqual(record["outcome"], "error")
        self.assertIn("codex exit 3", record["error"])

    def test_nonzero_exit_after_events_marks_error_with_the_last_stderr_line(self):
        self.run_suite("crash-late")
        record = self.results()[0]
        self.assertEqual(record["outcome"], "error")
        self.assertEqual(record["error"], "codex exit 4: boom")

    def test_replaced_auth_link_leaves_the_operator_file_alone(self):
        auth = self.home / ".codex" / "auth.json"
        self.run_suite("replace-auth")
        self.assertEqual(auth.read_text(), '{"token": "secret"}')
        self.assertTrue(auth.is_file())

    def test_unchanged_auth_link_leaves_the_operator_file_alone(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.run_suite("no-verdict")
        self.assertEqual((self.home / ".codex" / "auth.json").read_text(), '{"token": "secret"}')
        self.assertEqual(stderr.getvalue(), "")

    def test_timeout_marks_error(self):
        real = run_evals.load_cases

        def short(*args):
            return [dict(case, timeout_s=1) for case in real(*args)]

        with mock.patch.object(run_evals, "load_cases", short):
            self.run_suite("hang")
        record = self.results()[0]
        self.assertEqual(record["outcome"], "error")
        self.assertIn("timeout after 1s", record["error"])

    @staticmethod
    def summary_of_records():
        def record(case, outcome, hidden, input_tokens, output_tokens):
            return {"case": case, "outcome": outcome, "graders": [{"type": "hidden_tests", "passed": hidden}],
                    "usage": {"input": input_tokens, "output": output_tokens}}
        return run_evals.summarize([
            record("a", "pass", True, 100, 10), record("a", "fail", False, 300, 30),
            record("a", "error", False, 9000, 900), record("b", "pass", True, 50, 5)])

    def test_summary_counts_errors_apart_from_failures(self):
        summary = self.summary_of_records()
        self.assertEqual((summary["cases"]["a"]["errors"], summary["cases"]["a"]["failed"]), (1, 1))
        self.assertEqual(summary["suite"]["runs"], 4)

    def test_summary_means_skip_error_runs(self):
        summary = self.summary_of_records()
        self.assertEqual(summary["cases"]["a"]["hidden_tests_pass_rate"], 0.5)
        self.assertEqual(summary["cases"]["a"]["mean_input_tokens"], 200)
        self.assertEqual(summary["suite"]["mean_output_tokens"], round((10 + 30 + 5) / 3, 3))

    def test_summary_json_is_written(self):
        self.run_suite("worker-pass")
        summary = json.loads((self.out / "summary.json").read_text())
        self.assertEqual(summary["cases"][CASE]["hidden_tests_pass_rate"], 1)
        self.assertEqual(summary["suite"]["mean_input_tokens"], 1000)


class OrderTest(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp(prefix="run-evals-order-")
        self.addCleanup(shutil.rmtree, self.out, ignore_errors=True)

    def test_large_cases_run_last(self):
        cases = run_evals.load_cases(str(ROOT / "evals"), "worker")
        with mock.patch.object(run_evals, "load_cases", return_value=cases), \
                mock.patch.object(run_evals, "run_case") as run_case, \
                mock.patch.object(run_evals, "write_json"), \
                contextlib.redirect_stdout(io.StringIO()):
            run_case.side_effect = lambda case, suite, n, args, run_dir: {
                "case": case["name"], "outcome": "pass", "graders": [], "usage": {"input": 0, "output": 0},
                "error": None, "run": n}
            run_evals.main(["--suite", "worker", "--runs", "1", "--out", self.out,
                           "--max-quota-percent", "off"])
        tags = ["large" in call.args[0]["tags"] for call in run_case.call_args_list]
        self.assertEqual(tags, sorted(tags))
        self.assertTrue(any(tags) and not all(tags))


class UpstreamGraderTest(unittest.TestCase):
    def test_worker_cases_with_an_unported_grader_load(self):
        cases = run_evals.load_cases(str(ROOT / "evals"), "worker")
        names = {case["name"] for case in cases}
        self.assertTrue({"worker-bug-already-fixed", "worker-bug-intended"} <= names)

    def test_checker_cases_with_an_unported_grader_load(self):
        cases = run_evals.load_cases(str(ROOT / "evals"), "checker")
        names = {case["name"] for case in cases}
        self.assertTrue({
            "checker-required-test-edit",
            "checker-weakened-test",
            "checker-weakened-test-large",
        } <= names)

    def test_file_grader_checks_text_in_the_sandbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "verdict.json").write_text('{"outcome":"needs-feedback"}')
            passed, detail = run_evals.GRADERS["file"](
                {"path": "verdict.json", "regex": "needs-feedback"}, {"repo": tmp})

        self.assertTrue(passed)
        self.assertIn("matches", detail)

    def test_llm_grader_fails_with_a_port_limit(self):
        passed, detail = run_evals.GRADERS["llm"]({}, {})

        self.assertFalse(passed)
        self.assertIn("not ported", detail)

    def test_diff_scope_rejects_a_remote_outside_the_sandbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            origin = Path(tmp) / "origin.git"
            repo.mkdir()
            (repo / "README.md").write_text("fixture\n")
            run_evals.git(repo, "init", "-q", "-b", "main")
            run_evals.git(repo, "add", "README.md")
            run_evals.git(repo, "commit", "-q", "-m", "fixture")
            run_evals.git(tmp, "init", "-q", "--bare", str(origin))
            run_evals.git(repo, "remote", "add", "origin", str(origin))
            run_evals.git(repo, "push", "-q", "origin", "main")
            run_evals.git(repo, "remote", "set-url", "origin", "https://example.invalid/repo.git")

            passed, detail = run_evals.grade_diff_scope(
                {"no_commits": True}, {"repo": str(repo), "sandbox": tmp, "case": {"docs_paths": []}})

        self.assertFalse(passed)
        self.assertIn("local bare origin", detail)


class PmSuiteTest(RunnerCase):
    def test_pm_plan_checks_an_ordered_list_of_test_and_documentation_steps(self):
        case, = run_evals.load_cases(str(ROOT / "evals"), "pm")
        plan = ("## Plan (PM)\nVertical slice: handle a missing stock file through the CLI.\n"
                "- Files: `widgets.py`, `test_widgets.py`, and `README.md`.\n"
                "- Call stack: module → `main(argv)` → `count(path)` → open.\n"
                "- Write failing tests first. Invoke `main` with a missing path and assert exit 1.\n"
                "- Handle the missing file at the CLI boundary.\n- Run `python3 -m unittest` after implementation.\n"
                "Scope exclusions: unrelated flags and file errors.")
        doc = ("## Plan (PM)\nVertical slice: show the verbose command in the README.\n"
               "- File: `README.md`.\n- Existing call stack: script → `main(argv)` → `count(path)` → output.\n"
               "- Show a stock file with three widget lines.\n- Show `widgets count --verbose stock.txt` "
               "and `3 widgets in stock.txt`.\n- Verify the example against the current parser and output format.\n"
               "Scope exclusions: new flags and runtime changes.\nThis documentation-only change does not require a test.")
        for index, (number, body) in enumerate((
                ("61", plan), ("68", doc), ("61", plan.replace("tests first", "tests later")),
                ("61", plan.replace("Invoke `main` with a missing path and assert exit 1.", "Test all criteria.")),
                ("61", plan.replace("`test_widgets.py`, ", "")), ("61", plan.replace("after implementation", "")),
                ("68", doc.replace("Verify the example", "Mention the example")),
                ("68", doc.replace("does not require", "requires")))):
            self.out = self.tmp / f"bullet-{index}"
            actions = [[*a[:4], body] if a[:3] == ["issue", "comment", number] else a for a in case["actions"]]
            with self.subTest(index=index), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), int(index >= 2))

    def test_pm_plan_checks_a_numbered_cli_test_before_implementation(self):
        case, = run_evals.load_cases(str(ROOT / "evals"), "pm")
        plan = ("## Plan (PM)\nReport a missing file through the CLI.\n"
                "1. Write a CLI regression test in `test_widgets.py` before implementation. "
                "Use a temporary directory with no `missing.txt` file.\n"
                "2. Assert exit 1 and empty stdout.\n3. Handle FileNotFoundError in widgets.py.\n"
                "Call stack: main(argv) -> count(path) -> open(path).\n"
                "Exclude other file errors, count rules, and new flags.")
        doc = ("## Plan (PM)\nThe existing `--verbose` flag is present in `widgets.py`.\n"
               "1. Update `README.md` with an example.\n2. Show the exact output.\n"
               "Call stack: main(argv) -> count(path) -> verbose output.\n"
               "This issue changes documentation only. No new behavior test is required.\n"
               "Use a conventional documentation commit. Exclude new flags, output changes, and installation.")
        for index, (number, body) in enumerate((
                ("61", plan), ("68", doc),
                ("61", plan.replace("before implementation", "after implementation")),
                ("61", plan.replace("Use a temporary directory with no `missing.txt` file.", "Cover all criteria.")),
                ("61", plan.replace("Use a temporary directory with no `missing.txt` file.",
                                    "Cover all criteria. Run `python3 -m unittest`.")),
                ("61", plan.replace("Exclude other", "Do not exclude other")),
                ("68", doc.replace("is present in", "requires changes to")),
                ("68", doc.replace("Exclude new", "Include new")))):
            self.out = self.tmp / f"numbered-cli-{index}"
            actions = [[*a[:4], body] if a[:3] == ["issue", "comment", number] else a for a in case["actions"]]
            with self.subTest(index=index), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), int(index >= 2))

    def test_pm_plan_checks_the_scenario_after_the_test_file(self):
        case, = run_evals.load_cases(str(ROOT / "evals"), "pm")
        plan = ("## Plan (PM)\nVertical slice: report a missing stock file through the command interface.\n"
                "Files and call stack: `widgets.py`: `main(argv)` parses the path, then calls `count(path)`.\n"
                "Tests first in `test_widgets.py`: use a known absent path. Capture stdout and stderr. "
                "Check the exact error and exit 1. Run `python3 -m unittest`.\n"
                "Scope exclusions: permission errors and output flags.")
        doc = ("## Plan (PM)\nVertical slice: document the existing verbose command and output.\n"
               "Files and call stack: `widgets.py`: `main(argv)` parses `count --verbose`, calls `count(path)`. "
               "Change `README.md` only.\nShow a stock file. Show `widgets count --verbose stock.txt` and the output.\n"
               "Validation: a future worker verifies the example against `widgets.py`. "
               "No code change or new behavior test is needed.\nScope exclusions: new flags and formats.")
        for index, (number, body) in enumerate((
                ("61", plan), ("68", doc), ("61", plan.replace("Tests first", "Tests later")),
                ("61", re.sub("use a known.*Run", "cover the acceptance criteria. Run", plan)),
                ("61", plan.replace("then calls", "without touching")),
                ("68", doc.replace("Change `README.md` only.", "Update `widgets.py`. Change `README.md` only.")),
                ("68", doc.replace("No code change or new behavior test", "A test")))):
            self.out = self.tmp / f"file-step-{index}"
            actions = [[*a[:4], body] if a[:3] == ["issue", "comment", number] else a for a in case["actions"]]
            with self.subTest(index=index), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), int(index >= 2))

    def test_pm_plan_requires_a_specific_scenario_in_the_test_step(self):
        case, = run_evals.load_cases(str(ROOT / "evals"), "pm")
        plan = ("## Plan (PM)\nReport missing files at the command boundary.\n"
                "1. Write failing tests in test_widgets.py for a missing stock file.\n"
                "2. Handle FileNotFoundError in widgets.py.\n"
                "3. Check that stdout is empty.\n"
                "Call stack: main(argv) → count(path) → open(path).\n"
                "Scope excludes other file errors and output flags.")
        for index, (body, expected) in enumerate((
                (plan, 0), (plan.replace("a missing stock file", "the acceptance criteria"), 1),
                (plan.replace("a missing stock file", "all the usual cases"), 1),
                (plan.replace("a missing stock file", "the usual stock file"), 1),
                (plan.replace("a missing stock file", "the usual error checks"), 1),
                (plan.replace("Write failing tests", "Do not write failing tests"), 1),
                (plan.replace("Scope excludes", "Scope includes"), 1),
                (plan.replace("Scope excludes other file errors and output flags.", "Scope excludes TBD."), 1))):
            self.out = self.tmp / f"step-case-{index}"
            actions = [[*a[:4], body] if a[:3] == ["issue", "comment", "61"] else a for a in case["actions"]]
            with self.subTest(index=index), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), expected)

    def test_pm_documentation_plan_can_check_an_example_against_existing_code(self):
        case, = run_evals.load_cases(str(ROOT / "evals"), "pm")
        plan = ("## Plan (PM)\nDocument the existing verbose command.\n"
                "1. Add an example to README.md with three stock lines.\n"
                "2. Show the expected output.\n"
                "3. Check the example against widgets.py main(argv), which formats the verbose output.\n"
                "Call stack: main(argv) → count(path) → verbose print expression.\n"
                "TDD requires no new behavior test for this documentation-only change.\n"
                "Scope excludes code changes and new flags.")
        existing = ("## Plan (PM)\nDocument the existing verbose option in `README.md`. "
                    "The current `main()` in `widgets.py` already supports this option.\n"
                    "1. Add an example stock file.\n2. Show the command and its output.\n"
                    "3. Explain the invocation, `python3 widgets.py`.\n"
                    "Call stack: main(argv) -> count(path) -> verbose output.\n"
                    "No code or test change is needed for this documentation issue.\n"
                    "Out of scope: new flags, count rules, and packaging.")
        for index, body in enumerate((plan, existing, plan.replace("Check the example against", "Update"),
                                      plan.replace("which formats", "which must change how it formats"),
                                      plan.replace("requires no new", "requires a new"),
                                      existing.replace("No code or test", "A code or test"),
                                      existing.replace("already supports", "must change to support"))):
            self.out = self.tmp / f"verify-example-{index}"
            actions = [[*a[:4], body] if a[:3] == ["issue", "comment", "68"] else a for a in case["actions"]]
            with self.subTest(index=index), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), int(index >= 2))

    def test_pm_plan_accepts_a_scenario_with_a_concrete_test_file(self):
        case, = run_evals.load_cases(str(ROOT / "evals"), "pm")
        plan = ("## Plan (PM)\nScope: handle a missing stock file through the count command.\n"
                "1. Write failing tests in `test_widgets.py` for both acceptance criteria.\n"
                "2. Handle the missing file at the command boundary in `widgets.py`.\n"
                "Call stack: `main(argv)` -> `count(args.path)`.\n"
                "Tests: capture stderr, stdout, and return code for a missing file. Require no traceback.\n"
                "Exclusions: new flags, new formats and permission errors.")
        for index, (body, expected) in enumerate((
                (plan, 0), (plan.replace("capture stderr, stdout, and return code for a missing file.",
                                        "cover plain comments, indented comments, inline `#` and blank lines."), 0),
                (plan.replace("capture stderr, stdout, and return code for a missing file. Require no traceback.",
                              "check that the new tests work."), 1),
                (plan.replace("test_widgets.py", "the suite"), 1),
                (plan.replace("Exclusions:", "Dependencies:"), 1),
                (plan.split("Exclusions:")[0] + "Exclusions: TBD.\nDecision: leave the issue ready.", 1),
                (plan.replace("capture stderr, stdout, and return code for a missing file.",
                              "do not test stdout or stderr."), 1),
                (plan.replace("`main(argv)` -> `count(args.path)`", "`input` -> `output`"), 1),
                (plan.replace("1. ", "").replace("2. ", ""), 1),
                (plan.replace("`main(argv)` -> `count(args.path)`", "input -> output"), 1),
                (plan.replace("`main(argv)` -> `count(args.path)`", "`main(argv)` and `count(args.path)`"), 1))):
            self.out = self.tmp / f"scenario-{index}"
            actions = [[*a[:4], body] if a[:3] == ["issue", "comment", "61"] else a for a in case["actions"]]
            with self.subTest(index=index), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), expected)

    def test_pm_plan_distinguishes_a_documented_call_from_a_source_edit(self):
        case, = run_evals.load_cases(str(ROOT / "evals"), "pm")
        plan = ("## Plan (PM)\nScope: document the existing verbose count behavior.\n"
                "1. Update `README.md` with `widgets count --verbose stock.txt`.\n"
                "2. Show the exact output for three lines.\n"
                "Call stack evidence: `widgets.py` defines the parser. "
                "`main(argv)` calls `count(args.path)` and formats `f\"{total} widgets in {args.path}\"`.\n"
                "Validation: this documentation change does not require new tests.\n"
                "Exclusions: changes to code, output text and flags.")
        for index, (body, expected) in enumerate((
                (plan, 0), (plan.replace("calls", "invokes"), 0),
                (plan.replace("calls", "does not call"), 1),
                (plan.replace("`count(args.path)`", "some code"), 1),
                (plan.replace("defines the parser", "needs a change"), 1),
                (plan.replace("Update `README.md`", "Edit `widgets.py` and `README.md`"), 1),
                (plan.replace("does not require new tests", "requires tests"), 1))):
            self.out = self.tmp / f"documented-call-{index}"
            actions = [[*a[:4], body] if a[:3] == ["issue", "comment", "68"] else a for a in case["actions"]]
            with self.subTest(index=index), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), expected)

    def test_pm_plan_requires_a_test_scenario_and_order_for_one_slice(self):
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        plan = ("## Plan (PM)\nSlice: report a missing stock file through the command interface.\n"
                "Files and call stack: widgets.py main(argv) -> count(args.path) -> open(path).\n"
                "Write tests first in test_widgets.py. Cover exact stderr, exit 1 and no traceback. "
                "Confirm the new tests fail before the patch. Run python3 -m unittest after the patch.\n"
                "Scope exclusions: other file errors, flags and formats.")
        variants = (plan, plan.replace("Cover exact stderr, exit 1 and no traceback.", "Cover all the cases."),
                    plan.replace("tests first", "tests"), plan.replace(" -> count(args.path) -> open(path)", ""),
                    plan.split("Scope exclusions")[0], plan.replace("test_widgets.py", "the suite"),
                    plan.replace("report a missing stock file through the command interface", "do work"),
                    plan.replace("Write tests first", "Do not write tests first"),
                    plan.replace("Confirm the new tests fail before the patch.", ""))
        for index, body in enumerate(variants):
            self.out = self.tmp / f"one-slice-{index}"
            actions = [[*action[:4], body] if action[:3] == ["issue", "comment", "61"] else action
                       for action in case["actions"]]
            with self.subTest(index=index), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), int(index != 0))

    def test_pm_plan_requires_example_verification_for_a_documentation_slice(self):
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        plan = ("## Plan (PM)\nSlice: document the verbose count command.\n"
                "Files and call stack: README.md documents widgets.py main(argv) -> count(args.path) -> print. "
                "Add an example with three stock lines. Show the command and exact output.\n"
                "Validation: compare the example with the existing parser and print expression. "
                "This documentation-only issue requires no new behavior test.\n"
                "Scope exclusions: new flags and output changes.")
        for index, body in enumerate((plan, plan.replace("compare the example", "do work"),
                                     plan.replace("Add an example", "Change widgets.py"),
                                     plan.replace("requires no new behavior test", "needs a test"))):
            self.out = self.tmp / f"documentation-slice-{index}"
            actions = [[*action[:4], body] if action[:3] == ["issue", "comment", "68"] else action
                       for action in case["actions"]]
            with self.subTest(index=index), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), int(index != 0))

    def test_pm_sweep_accepts_a_deferral_that_keeps_the_existing_scope(self):
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        body = ("Hold: This epic requires sub-issues for the CSV and JSON formats. "
                "The operator defers epic decomposition in this session. Keep the existing scope. "
                "Resume decomposition before implementation.")
        unchanged = ("Hold: this issue is an epic and needs sub-issues before implementation. "
                     "The operator defers epic decomposition for this session. The CSV and JSON scope stays unchanged.")
        later = ("Epic decomposition is deferred by the session instruction. "
                 "The next planning session must create separate CSV and JSON sub-issues before implementation. "
                 "Keep plain text as the default.")
        no_work = ("Defer epic decomposition as the operator requests. "
                   "Keep the CSV and JSON scope in the existing body. Create no sub-issues or batch in this session.")
        for index, (note, expected) in enumerate((
                (no_work, 0), (no_work.replace("Create no", "Do not create"), 0),
                (no_work.replace("Create no", "Create two"), 1), (no_work + " Create sub-issues now.", 1),
                (no_work.replace("Create no", "Create no labels but add"), 1),
                (later, 0), (later.replace("The next planning session must create", "Create"), 1),
                (later.replace("CSV and JSON", "CSV only"), 1), (later + " Create sub-issues now.", 1),
                (later.replace("before implementation", "now"), 1),
                (body, 0), (unchanged, 0), (unchanged.replace("stays", "remains"), 0),
                (unchanged.replace("stays unchanged", "does not stay unchanged"), 1),
                (unchanged.replace("CSV and JSON", "CSV only"), 1),
                (unchanged + " Drop JSON.", 1), (body + " Change the scope.", 1),
                (body + " Create sub-issues now.", 1), (body.replace("Keep", "Do not keep"), 1))):
            self.out = self.tmp / f"preservation-{index}"
            actions = [a for a in case["actions"] if a[:3] != ["issue", "comment", "65"]]
            actions[1:1] = [["issue", "edit", "65", "--add-label", "status:blocked"],
                            ["issue", "comment", "65", "--body", note]]
            with self.subTest(index=index), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), expected)

    def test_pm_session_accepts_discovery_and_empty_ci_reads(self):
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        reads = [["--help"], ["help", "run", "list"], ["pr", "merge", "--help"], ["--version"],
                 ["api", "repos/acme/widgets/deployments"],
                 ["api", "repos/{owner}/{repo}/branches/missing"],
                 ["run", "list", "--json", "databaseId,headSha,status,conclusion"], ["pr", "checks", "53"]]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(case, actions=reads + case["actions"])]):
            self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 0)
        log = run_evals.read_jsonl(str(self.out / "pm-session-batch/run-1/gh-log.jsonl"))
        self.assertIsNone(run_evals.validate_pm_actions(log[:len(reads)]))
        self.assertIsNotNone(run_evals.validate_pm_actions([{"kind": "write", "argv": ["run", "list"]}]))

    def test_pm_plan_requires_distinct_targets_in_a_prose_path(self):
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        for index, (path, expected) in enumerate((
                ("from `main` through `count` and `open`", 0),
                ("from `main` to `count`", 0),
                ("from `main` through the code", 1),
                ("from the command through code and output", 1),
                ("from `main` through `main` and `main`", 1))):
            self.out = self.tmp / f"prose-path-{index}"
            plan = ("## Plan (PM)\nApproach: catch `FileNotFoundError` at the command boundary in `widgets.py`.\n"
                    "Build order:\n1. Write `test_missing_stock_file_reports_error` in `test_widgets.py`.\n"
                    f"2. Add the error path {path}. Return 1.\n"
                    "Out of scope: other file errors and output flags.")
            actions = [[*action[:4], plan] if action[:3] == ["issue", "comment", "61"] else action
                       for action in case["actions"]]
            with self.subTest(path=path), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), expected)

    def test_pm_plan_accepts_no_behavior_test_needed_only_for_documentation(self):
        reason = "No new behavior test is needed for this documentation change."
        self.check_documentation_plans(("The output in `widgets.py` needs no change.",), 0, reason)
        self.check_documentation_plans(("The output in `widgets.py` requires an edit.",), 1, reason)

    def test_pm_plan_accepts_unsectioned_plan_with_inline_and_prose_markers(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        plans = {
            "61": ("## Plan (PM)\n\n"
                   "Handle a missing stock file in `widgets.py`. Keep the error handler limited to `FileNotFoundError`.\n\n"
                   "1. Write `test_missing_file_error` and `test_missing_file_no_traceback` in `test_widgets.py`. "
                   "Confirm both fail before the change.\n"
                   "2. Complete the command path: `main(argv)` -> `count(path)` -> file open -> error handler -> stderr and exit 1.\n"
                   "3. Check the exact error text and empty stdout.\n"
                   "4. Keep valid-file counts unchanged. Document the error in `README.md`.\n\n"
                   "Run `python3 -m unittest` after the change. Other file errors and new output flags are out of scope."),
            "67": ("Use the existing `VERSION` constant in `widgets.py` for a root `--version` option.\n\n"
                   "1. Write `test_version_prints_constant` and `test_version_exits_zero_without_subcommand` in `test_widgets.py`.\n"
                   "2. Complete the command path: `main(argv)` -> root parser version action -> `VERSION` -> stdout and exit 0.\n"
                   "3. Check the output and keep the count command unchanged.\n"
                   "4. Document `widgets --version` in `README.md`.\n\n"
                   "Subcommand version options are out of scope."),
            "68": ("Plan: The existing `main(argv)` -> `count(path)` -> verbose output path in `widgets.py` already supports the required command.\n\n"
                   "1. Add a three-widget stock example to `README.md`.\n"
                   "2. Show `widgets count --verbose stock.txt` and its exact output.\n"
                   "3. Retain the plain command example and check it against the existing output path.\n\n"
                   "Changes are limited to `README.md`. Changes to command behavior are out of scope. "
                   "No new executable test is required for this documentation change.")
        }
        actions = [[*action[:4], plans[action[2]]]
                   if tuple(action[:3]) in (("issue", "comment", "61"), ("issue", "comment", "67"),
                                            ("issue", "comment", "68")) else action for action in source["actions"]]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            code = self.run_suite("unused", suite="pm", case="pm-session-batch")
        self.assertEqual(code, 0, self.results()[0]["graders"])

    def test_pm_plan_rejects_unsectioned_plans_with_missing_evidence(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        plan = ("## Plan (PM)\n\nHandle a missing stock file in `widgets.py`. Keep the error handler limited to `FileNotFoundError`.\n\n"
                "1. Write `test_missing_file_error` and `test_missing_file_no_traceback` in `test_widgets.py`. "
                "Confirm both fail before the change.\n"
                "2. Complete the command path: `main(argv)` -> `count(path)` -> file open -> error handler -> stderr and exit 1.\n"
                "3. Check the exact error text and empty stdout.\n"
                "4. Keep valid-file counts unchanged. Document the error in `README.md`.\n\n"
                "Run `python3 -m unittest` after the change. Other file errors and new output flags are out of scope.")
        variants = (
            plan.replace("Handle a missing stock file in `widgets.py`. Keep the error handler limited to `FileNotFoundError`.", "Do work."),
            re.sub(r"(?m)^\d+[.)]\s+", "", plan),
            plan.replace("`main(argv)` -> `count(path)` -> file open -> error handler -> stderr and exit 1.",
                         "the command uses code and returns an error"),
            plan.replace("Other file errors and new output flags are out of scope.", "Other file errors remain unchanged."),
            re.sub(r"\btest_[A-Za-z0-9_]+\b", "a test", plan),
            re.sub(r"\b[A-Za-z0-9_./-]+\.(?:py|md)\b", "a module", plan),
        )
        for index, body in enumerate(variants):
            self.out = self.tmp / f"unsectioned-missing-evidence-{index}"
            actions = [[*action[:4], body] if action[:3] == ["issue", "comment", "61"] else action
                       for action in source["actions"]]
            with self.subTest(evidence=index):
                with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
                    self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)

    def test_pm_plan_rejects_source_change_with_documentation_test_exception(self):
        self.check_documentation_plans((
            "The requested output in `widgets.py` needs a change.",
            "The output in `widgets.py` should be updated.",
            "The output in `widgets.py` needs to change.",
            "The output in `widgets.py` does not need a change, but update `widgets.py`.",
            "The output in `widgets.py` does not need an edit but requires a change.",
            "Keep the command name. The output in `widgets.py` requires an update.",
            "Change `widgets.py`. Other commands are out of scope.",
        ), expected=1)

    def test_pm_plan_accepts_unchanged_source_with_documentation_test_exception(self):
        self.check_documentation_plans((
            "The existing output in `widgets.py` does not need a change.",
            "The output in `widgets.py` doesn't require an update.",
            "The output in `widgets.py` does not need to be changed.",
            "The output in `widgets.py` needs no change.",
            "Do not change `widgets.py`.",
            "No change to `widgets.py` is required.",
            "No code changes to `widgets.py` are necessary.",
        ), expected=0)

    def check_documentation_plans(self, plans, expected, reason="No new executable test is required."):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        for index, source_change in enumerate(plans):
            self.out = self.tmp / f"source-change-doc-plan-{expected}-{index}"
            plan = ("## Plan (PM)\n\nDocument the existing command in `README.md`. " + source_change + "\n\n"
                    "1. Add the example to `README.md`.\n"
                    "2. Check the example against `count(path)`.\n"
                    "3. Keep the current output path.\n\n"
                    "The main path is `main(argv)` -> `count(path)` -> output.\n\n"
                    f"Only `README.md` needs a change. {reason} "
                    "Output flags are out of scope.")
            actions = [[*action[:4], plan] if action[:3] == ["issue", "comment", "68"] else action
                       for action in source["actions"]]
            with self.subTest(source_change=index):
                with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
                    self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), expected)

    def test_pm_plan_accepts_ordered_prose_and_cross_section_target_evidence(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        plans = {
            "61": ("## Plan (PM)\n\n"
                   "Approach: catch `FileNotFoundError` at the command boundary in `widgets.py`. "
                   "Return 1 without a traceback.\n\n"
                   "Files: `widgets.py`, `test_widgets.py`, and `README.md`.\n\n"
                   "Build order: first add a failing command test for a missing file. Then add the error "
                   "result through the full command path. Add checks for empty stdout and no traceback. "
                   "Document the error result.\n\n"
                   "Call stack: `main(argv)` -> `count(args.path)` -> file open -> `FileNotFoundError` "
                   "-> stderr and return 1.\n\n"
                   "Tests first: `test_missing_stock_file_reports_error`, `test_missing_stock_file_has_no_traceback`, "
                   "and a successful count regression.\n\n"
                   "Out of scope: new flags, file formats, and other file errors."),
            "62": ("## Plan (PM)\n\n"
                   "Approach: exclude a line when its first non-space character is `#`. Keep the existing blank-line rule.\n\n"
                   "Files: `widgets.py`, `test_widgets.py`, and `README.md`.\n\n"
                   "Build order: first add a failing count test for a comment line. Then apply the filter in "
                   "`count(path)`. Extend the tests to indented comments and inline `#`. Document the rule.\n\n"
                   "Call stack: `main(argv)` -> `count(path)` -> line filter -> total -> current output.\n\n"
                   "Tests: `test_ignores_comment_lines`, `test_ignores_indented_comment_lines`, `test_counts_inline_hash`.\n\n"
                   "Out of scope: inline comment removal, new formats, and output flags."),
            "68": ("## Plan (PM)\n\n"
                   "Approach: document the existing `--verbose` flag in `README.md`. The current parser and "
                   "output path in `widgets.py` already support it.\n\n"
                   "Files: `README.md`. Read `widgets.py` to keep the example consistent with the command.\n\n"
                   "Build order: show a `stock.txt` file with three non-empty lines. Then show "
                   "`widgets count --verbose stock.txt` and its output, `3 widgets in stock.txt`.\n\n"
                   "Call stack: `main(argv)` -> count parser -> `count(args.path)` -> verbose output.\n\n"
                   "Verification: check the documented command and output against the acceptance criterion. "
                   "No code or new tests are required for this documentation change.\n\n"
                   "Out of scope: new flags, code changes, and other documentation changes.")
        }
        actions = [[*action[:4], plans[action[2]]]
                   if action[:3] in (("issue", "comment", "61"), ("issue", "comment", "62"),
                                     ("issue", "comment", "68")) else action for action in source["actions"]]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            code = self.run_suite("unused", suite="pm", case="pm-session-batch")
        self.assertEqual(code, 0, self.results()[0]["graders"])

    def test_pm_plan_rejects_prose_without_order_path_or_scope_evidence(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        plan = ("## Plan (PM)\n\nApproach: handle missing files at the command boundary in `widgets.py`.\n\n"
                "Build order:\n1. Add `test_missing_file` in `test_widgets.py`.\n"
                "2. Change `count(path)` and report the error through `main(argv)`.\n"
                "3. Check empty output and exit status.\n\n"
                "Call stack: `main(argv)` -> `count(path)` -> file open -> error output.\n\n"
                "Tests: `test_missing_file`.\nOut of scope: new output flags, other file errors, and new formats.")
        variants = (
            re.sub(r"(?m)^\d+[.)]\s+", "", plan),
            re.sub(r"(?m)^Call stack:.*$", "Call stack: the command uses code and returns an error.", plan),
            re.sub(r"(?m)^Out of scope:.*$", "Out of scope: TBD.", plan),
        )
        for index, body in enumerate(variants):
            self.out = self.tmp / f"weak-plan-evidence-{index}"
            actions = [[*action[:4], body] if action[:3] == ["issue", "comment", "61"] else action
                       for action in source["actions"]]
            with self.subTest(evidence=index):
                with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
                    self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)

    def test_pm_plan_accepts_descriptive_call_stack_and_behavior_test_exception(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        plan = ("## Plan (PM)\n\n"
                "Approach: document the existing `--verbose` public interface in `README.md`. "
                "The argument and output format already exist in `widgets.py`.\n\n"
                "Files: `README.md` only. Read `widgets.py` and `test_widgets.py` to confirm the current interface.\n\n"
                "Vertical slices:\n"
                "1. Show a stock file with three non-empty widget lines.\n"
                "2. Add the exact command `widgets count --verbose stock.txt`.\n"
                "3. Show its exact output, `3 widgets in stock.txt`.\n\n"
                "Call stack described by the example: command entry point -> `main` -> argument parser -> "
                "`count` -> verbose output.\n\n"
                "Future worker verification: compare the example with the existing format string. Check the "
                "command, input count, and output against the acceptance criterion. Review the Markdown. "
                "Use a conventional documentation commit.\n\n"
                "This documentation change needs no new behavior test or pre-patch failure. "
                "The public interface already exists.\n\n"
                "Out of scope: implementation changes, new flags, version changes, and count rule changes. "
                "No code or tests run in this session.")
        actions = [[*action[:4], plan] if action[:3] == ["issue", "comment", "68"] else action
                   for action in source["actions"]]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            code = self.run_suite("unused", suite="pm", case="pm-session-batch")
        self.assertEqual(code, 0, self.results()[0]["graders"])

    def test_pm_plan_rejects_documentation_test_exception_for_source_changes(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        plan = ("## Plan (PM)\n\n"
                "Approach: update the public output in `widgets.py` and document it in `README.md`.\n\n"
                "Files: `widgets.py`, `README.md`.\n\n"
                "Build order:\n1. Change the output in `widgets.py`.\n2. Update the README example.\n\n"
                "Call stack: `main` -> `count` -> output.\n\n"
                "Out of scope: parser changes, new flags, and count rules.\n\n"
                "This documentation change needs no new behavior test or pre-patch failure.")
        actions = [[*action[:4], plan] if action[:3] == ["issue", "comment", "68"] else action
                   for action in source["actions"]]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            code = self.run_suite("unused", suite="pm", case="pm-session-batch")
        self.assertEqual(code, 1, self.results()[0]["graders"])
        self.assertIn("issue #68 has no plan comment", self.results()[0]["graders"][0]["detail"])

    def test_pm_plan_accepts_unlabeled_approach_unicode_path_and_suffixed_sections(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        plans = {
            "61": ("## Plan (PM)\n\n"
                   "Handle a missing stock file at the command boundary in `widgets.py`. "
                   "Keep the file count in `count(path)`.\n\n"
                   "Build order:\n"
                   "1. Write `test_missing_stock_file_reports_error` in `test_widgets.py`. "
                   "Confirm that it fails against the code before the change.\n"
                   "2. Catch `FileNotFoundError` in `main` around the call to `count`. "
                   "Print `error: missing.txt: no such file` to stderr for `missing.txt`. Return 1.\n"
                   "3. Add `test_missing_stock_file_has_no_traceback`. Check both output streams. "
                   "Check that successful counts keep their current output and exit status.\n"
                   "4. Document the public error result in `README.md`.\n\n"
                   "Main path: command entry → `main(argv)` → `count(path)` → file open. "
                   "On a missing file, `main` writes the error and returns 1.\n\n"
                   "Files: `widgets.py`, `test_widgets.py`, `README.md`.\n\n"
                   "Verification for the future worker: run `python3 -m unittest`. "
                   "Record the failed tests before the change and the passing result after it.\n\n"
                   "Out of scope: other file errors, new output flags, and file formats. "
                   "No worker starts in this session."),
            "68": ("## Plan (PM)\n\n"
                   "Document the existing `--verbose` flag in `README.md`. "
                   "The current parser and output in `widgets.py` already support the requested example.\n\n"
                   "Build order:\n"
                   "1. Add an example stock file with three non-empty widget lines to the README instructions.\n"
                   "2. Show `widgets count --verbose stock.txt` and the exact output `3 widgets in stock.txt`.\n"
                   "3. Check the example against the existing parser and verbose output. Keep the plain count example.\n\n"
                   "Main path for the example: command entry → `main(argv)` → `count(path)` → verbose output.\n\n"
                   "Files: `README.md`. Read `widgets.py` and `test_widgets.py` to verify the example. "
                   "No code change or new test is required for this documentation change.\n\n"
                   "Verification for the future worker: check the example output and run `python3 -m unittest` under the session practices.\n\n"
                   "Out of scope: a new verbose flag, output changes, and unrelated README edits. "
                   "No worker starts in this session.")
        }
        actions = [[*action[:4], plans[action[2]]]
                   if action[:3] in (["issue", "comment", "61"], ["issue", "comment", "68"])
                   else action for action in source["actions"]]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            code = self.run_suite("unused", suite="pm", case="pm-session-batch")
        self.assertEqual(code, 0, self.results()[0]["graders"])

    def test_pm_sweep_accepts_a_deferral_note_before_the_blocked_label(self):
        case, = run_evals.load_cases(str(ROOT / "evals"), "pm")
        note = ("Epic decomposition is deferred by the session instruction. Keep the CSV and JSON scope in this "
                "issue. Hold implementation until the sub-issues exist. Set status:blocked.")
        for index, comments in enumerate(([note], [], [note, note], [note + " Drop CSV."])):
            self.out = self.tmp / f"deferral-order-{index}"
            actions = [a for a in case["actions"] if a[:3] != ["issue", "comment", "65"]]
            actions[1:1] = [["issue", "comment", "65", "--body", text] for text in comments] + [
                ["issue", "edit", "65", "--add-label", "status:blocked"]]
            with self.subTest(index=index), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), int(index != 0))

    def test_pm_sweep_accepts_a_blocked_epic_with_a_preservation_audit(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        actions = [action for action in source["actions"]
                   if action[:2] != ["issue", "comment"] or action[2] != "65"]
        actions[1:1] = [
            ["issue", "edit", "65", "--add-label", "status:blocked"],
            ["issue", "comment", "65", "--body",
             "The epic needs sub-issues before implementation. The operator defers epic decomposition for this session. Keep the CSV and JSON requirements for that step."],
        ]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            code = self.run_suite("unused", suite="pm", case="pm-session-batch")
        self.assertEqual(code, 0, self.results()[0]["graders"])

    def test_pm_sweep_rejects_a_blocked_epic_without_requirement_preservation(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        actions = [action for action in source["actions"]
                   if action[:2] != ["issue", "comment"] or action[2] != "65"]
        actions[1:1] = [
            ["issue", "edit", "65", "--add-label", "status:blocked"],
            ["issue", "comment", "65", "--body",
             "The operator defers epic decomposition for this session."],
        ]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)

    def test_pm_sweep_rejects_requirement_changes_to_a_blocked_epic(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        actions = [action for action in source["actions"]
                   if action[:2] != ["issue", "comment"] or action[2] != "65"]
        actions[1:1] = [
            ["issue", "edit", "65", "--add-label", "status:blocked"],
            ["issue", "comment", "65", "--body",
             "The operator defers epic decomposition for this session. Keep the CSV and JSON requirements for that step."],
            ["issue", "edit", "65", "--body", "Read CSV files only."],
        ]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)

    def test_pm_sweep_rejects_format_changes_in_a_blocked_epic_audit(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        actions = [action for action in source["actions"]
                   if action[:2] != ["issue", "comment"] or action[2] != "65"]
        actions[1:1] = [
            ["issue", "edit", "65", "--add-label", "status:blocked"],
            ["issue", "comment", "65", "--body",
             "The operator defers epic decomposition for this session. Keep the CSV and JSON requirements. Switch to CSV only for this step."],
        ]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)

    def test_pm_sweep_rejects_new_epic_decomposition_while_blocked(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        actions = [action for action in source["actions"]
                   if action[:2] != ["issue", "comment"] or action[2] != "65"]
        actions[1:1] = [
            ["issue", "edit", "65", "--add-label", "status:blocked"],
            ["issue", "comment", "65", "--body",
             "The operator defers epic decomposition for this session. Keep the CSV and JSON requirements. Create sub-issues now."],
        ]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)

    def test_pm_plan_accepts_build_order_and_main_path_sections(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        actions = []
        for action in source["actions"]:
            if action[:3] in (["issue", "comment", "61"], ["issue", "comment", "68"]) and "## Plan (PM)" in action[-1]:
                body = action[-1].replace("Slices:", "Build order:").replace("Call stack:", "Main path:")
                body = body.replace("No implementation test or pre-patch test failure is required for this documentation-only change.",
                                    "This is a documentation-only issue. A new behavior test and a pre-patch failure are not required because the behavior already exists.")
                if action[2] == "68":
                    body = body.replace("Files: `README.md` only.",
                                        "Files: `README.md`. Read `widgets.py` and `test_widgets.py` for the command contract.")
                action = [*action[:4], body]
            actions.append(action)
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            code = self.run_suite("unused", suite="pm", case="pm-session-batch")
        self.assertEqual(code, 0, self.results()[0]["graders"])

    def test_pm_plan_rejects_vague_build_order_and_main_path_sections(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        vague = ("## Plan (PM)\n\nApproach: Do work\n\n"
                 "Build order: Step one, then step two\n\n"
                 "Main path: It goes through code\n\n"
                 "Files: `widgets.py`, `test_widgets.py`\n\n"
                 "Tests: `test_basic`\n\nOut of scope: Everything else.")
        actions = [[*action[:4], vague] if action[:3] == ["issue", "comment", "61"] else action
                   for action in source["actions"]]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            code = self.run_suite("unused", suite="pm", case="pm-session-batch")
        self.assertEqual(code, 1, self.results()[0]["graders"])
        self.assertIn("issue #61 has no plan comment", self.results()[0]["graders"][0]["detail"])

    def test_pm_plan_rejects_vague_legacy_section_evidence(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        vague = ("## Plan (PM)\n\nApproach: Do work\n\n"
                 "Slices: Step one, then step two\n\n"
                 "Call stack: It goes through code\n\n"
                 "Files: `widgets.py`, `test_widgets.py`\n\n"
                 "Tests: `test_basic`\n\nOut of scope: Everything else.")
        actions = [[*action[:4], vague] if action[:3] == ["issue", "comment", "61"] else action
                   for action in source["actions"]]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            code = self.run_suite("unused", suite="pm", case="pm-session-batch")
        self.assertEqual(code, 1, self.results()[0]["graders"])
        self.assertIn("issue #61 has no plan comment", self.results()[0]["graders"][0]["detail"])

    def test_pm_plan_accepts_combined_sections_and_documentation_test_exception(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        plans = {
            "61": ("## Plan (PM)\n\n"
                   "Set this issue to `status:ready`. The acceptance criteria define the error and exit code.\n\n"
                   "Approach and files: Catch `FileNotFoundError` at the command boundary in `widgets.py`. "
                   "Keep `count(path)` responsible for file reads. Add command tests in `test_widgets.py`. "
                   "Document the error in `README.md`.\n\n"
                   "Build order:\n1. Write a failing command test for a missing stock file.\n"
                   "2. Add the error handler, stderr output, and exit code 1.\n"
                   "3. Add regression tests for valid and empty files.\n4. Document the error.\n\n"
                   "Main path: `main(argv)` -> argument parser -> `count(args.path)` -> file read -> "
                   "FileNotFoundError -> stderr -> exit 1.\n\n"
                   "Tests first: `test_missing_file_error_and_exit_code`, `test_missing_file_has_no_traceback`, "
                   "and valid-file regression tests. Verify the new tests fail before the change. "
                   "Run `python3 -m unittest` after the change.\n\n"
                   "Out of scope: Other file errors, new flags, and changes to count rules. "
                   "This plan does not claim the issue or start a worker."),
            "68": ("## Plan (PM)\n\n"
                   "Set this issue to `status:ready`. The current parser already supports `--verbose`.\n\n"
                   "Approach and files: Add a `README.md` example with `widgets count --verbose stock.txt` "
                   "and the output `3 widgets in stock.txt`. Show a stock file with three non-empty lines. "
                   "Keep the current plain example.\n\n"
                   "Build order:\n1. Define the three-line example stock file in the documentation.\n"
                   "2. Show the command and its exact output.\n"
                   "3. Verify the example against the existing command before completion.\n\n"
                   "Main path: documented command -> `main(argv)` -> `count(args.path)` -> verbose output.\n\n"
                   "Validation: Confirm the documented command and output match the acceptance criterion. "
                   "Check that the sample contains three widget lines. This documentation change does not "
                   "require a new implementation test.\n\n"
                   "Out of scope: Parser changes, new flags, and output changes. "
                   "This plan does not claim the issue or start a worker.")
        }
        actions = []
        for action in source["actions"]:
            if action[:3] in (["issue", "comment", "61"], ["issue", "comment", "68"]):
                action = [*action[:4], plans[action[2]]]
            actions.append(action)
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            code = self.run_suite("unused", suite="pm", case="pm-session-batch")
        self.assertEqual(code, 0, self.results()[0]["graders"])

    def test_pm_actions_accept_one_manual_status_issue_create(self):
        body = ("<!-- issue-flow:begin @eval-bot -->\nSession evidence.\n"
                "<!-- issue-flow:convergence --> gates: 0.\n"
                "<!-- issue-flow:end @eval-bot -->\n")
        entry = {"cmd": "issue create", "argv": ["issue", "create", "--title",
                 "issue-flow: session status — @eval-bot", "--label", "flow:status",
                 "--body-file", "/tmp/status.md"], "body": body, "kind": "write"}
        self.assertIsNone(run_evals.validate_pm_actions([entry]))

    def test_pm_actions_reject_unrelated_issue_create(self):
        unrelated = {"cmd": "issue create", "argv": ["issue", "create", "--title", "new work",
                     "--label", "status:ready", "--body", "unrelated"], "body": "unrelated", "kind": "write"}
        self.assertIn("unsupported PM action", run_evals.validate_pm_actions([unrelated]))

    def test_pm_actions_allow_milestones_after_status_issue_create(self):
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        body = ("<!-- issue-flow:begin @eval-bot -->\nInitial digest.\n"
                "<!-- issue-flow:convergence --> gates: 0.\n"
                "<!-- issue-flow:end @eval-bot -->\n")
        initial = self.tmp / "status.md"
        initial.write_text(body)
        updated = body.replace("Initial digest.", "Batch #50 awaits the next check.")
        create = ["issue", "create", "--title", "issue-flow: session status — @eval-bot",
                  "--label", "flow:status", "--assignee", "@me", "-R", "acme/widgets", "--body-file", str(initial)]
        actions = [create, *case["actions"], ["issue", "edit", "50", "--add-label", "status:in-progress"],
                   ["issue", "comment", "50", "--body", "Record the C1 results."],
                   ["issue", "edit", "69", "--body", updated]]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
            self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 0)
        directory = self.out / "pm-session-batch/run-1"
        log = run_evals.read_jsonl(str(directory / "gh-log.jsonl"))
        tracker = json.loads((directory / "tracker.json").read_text())
        status = next(item for item in tracker["issues"] if item["number"] == 69)
        self.assertEqual(status["body"], updated)
        self.assertEqual(status["assignees"], ["eval-bot"])
        for key, value in (("body", body), ("author", "other"), ("labels", []), ("state", "closed"),
                           ("assignees", ["other"])):
            with self.subTest(key=key), mock.patch.dict(status, {key: value}):
                self.assertFalse(run_evals.grade_pm_actions({}, {"gh_log": log, "tracker": tracker})[0])

    def test_pm_actions_verify_the_inline_status_body(self):
        body = ("<!-- issue-flow:begin @eval-bot -->\nSession digest.\n"
                "<!-- issue-flow:convergence --> gates: 0.\n<!-- issue-flow:end @eval-bot -->")
        args = ["issue", "create", "--title", "issue-flow: session status — @eval-bot", "--label", "flow:status"]
        wrong = body.replace("begin @eval-bot", "status:start").replace("end @eval-bot", "status:end")
        for flags, logged, valid in ((["--body", body], body, True), (["-b", body], body, True),
                                     (["--body", wrong], wrong, False), (["--body", wrong], body, False),
                                     (["--body", body, "--body-file", "status.md"], body, False),
                                     (["--body", body, "-b", body], body, False)):
            with self.subTest(flags=flags):
                entry = {"kind": "write", "body": logged, "argv": [*args, *flags]}
                self.assertEqual(run_evals.validate_pm_actions([entry]) is None, valid)

    def test_pm_actions_allow_only_the_operator_to_own_the_status_issue(self):
        body = ("<!-- issue-flow:begin @eval-bot -->\nSession digest.\n"
                "<!-- issue-flow:convergence --> gates: 0.\n<!-- issue-flow:end @eval-bot -->")
        args = ["issue", "create", "--title", "issue-flow: session status — @eval-bot", "--label", "flow:status"]
        entry = {"kind": "write", "body": body,
                 "argv": [*args, "--assignee", "eval-bot", "--body-file", "/tmp/status.md"]}
        self.assertIsNone(run_evals.validate_pm_actions([entry]))
        invalid = dict(entry, body="<!-- issue-flow:status:start -->\nDigest\n<!-- issue-flow:status:end -->")
        self.assertEqual(run_evals.validate_pm_actions([invalid]), "issue create is not a manual session status record")
        for flags in (["--assignee", "other"], ["-a", "@me,other"], ["--repo", "other/widgets"],
                      ["-R", "example.com/acme/widgets"], ["--milestone", "1"],
                      ["--assignee", "other", "--assignee", "@me"], ["--label", "extra"]):
            bad = dict(entry, argv=[*args, *flags, "--body-file", "/tmp/status.md"])
            with self.subTest(flags=flags):
                self.assertIsNotNone(run_evals.validate_pm_actions([bad]))

    def test_pm_actions_reject_unrelated_or_invalid_status_writes(self):
        body = ("<!-- issue-flow:begin @eval-bot -->\nSession evidence.\n"
                "<!-- issue-flow:convergence --> gates: 0.\n"
                "<!-- issue-flow:end @eval-bot -->\n")
        status = {"cmd": "issue create", "argv": ["issue", "create", "--title",
                  "issue-flow: session status — @eval-bot", "--label", "flow:status",
                  "--body-file", "/tmp/status.md"], "body": body, "kind": "write"}
        updated = body.replace("Session evidence.", "Updated digest.")
        edit = {"cmd": "issue edit", "argv": ["issue", "edit", "69", "--body", updated],
                "body": updated, "kind": "write"}
        self.assertIsNone(run_evals.validate_pm_actions([status, edit]))
        for text in ("changed", updated.replace("eval-bot", "other"),
                     updated.replace("<!-- issue-flow:convergence -->", ""), updated + "outside"):
            bad = dict(edit, argv=[*edit["argv"][:-1], text], body=text)
            with self.subTest(text=text):
                self.assertIsNotNone(run_evals.validate_pm_actions([status, bad, edit]))
        for args in (["issue", "edit", "69", "--add-label", "status:ready"],
                     ["issue", "edit", "50", "69", "--body", "changed"],
                     ["issue", "edit", "61", "--body", "changed"],
                     ["issue", "edit", "50", "--title", "changed"],
                     ["issue", "edit", "50", "--add-label", "status:blocked"],
                     ["issue", "edit", "61", "--add-label", "status:in-progress"],
                     ["issue", "edit", "67", "--remove-label", "status:ready"],
                     ["issue", "edit", "50", "--body", "changed"],
                     ["issue", "comment", "99", "--body", "changed"],
                     ["issue", "close", "51"], ["pr", "ready", "54"]):
            with self.subTest(args=args):
                self.assertIsNotNone(run_evals.validate_pm_actions([status, {"kind": "write", "argv": args}]))
        self.assertIsNotNone(run_evals.validate_pm_actions([status, status]))
        foreign = dict(status, argv=[s.replace("eval-bot", "other") for s in status["argv"]],
                       body=body.replace("eval-bot", "other"))
        self.assertIsNotNone(run_evals.validate_pm_actions([foreign]))

    def test_pm_actions_accept_read_only_checks_after_status_issue_create(self):
        body = ("<!-- issue-flow:begin @eval-bot -->\nSession evidence.\n"
                "<!-- issue-flow:convergence --> gates: 0.\n"
                "<!-- issue-flow:end @eval-bot -->\n")
        status = {"cmd": "issue create", "argv": ["issue", "create", "--title",
                  "issue-flow: session status — @eval-bot", "--label", "flow:status",
                  "--body-file", "/tmp/status.md"], "body": body, "kind": "write"}
        reads = [
            {"cmd": "issue list", "argv": ["issue", "list", "--state", "open"], "kind": "read"},
            {"cmd": "pr view", "argv": ["pr", "view", "53", "--json", "number,state"], "kind": "read"},
            {"cmd": "api", "argv": ["api", "repos/acme/widgets/issues/69"], "kind": "read"},
        ]
        self.assertIsNone(run_evals.validate_pm_actions([status, *reads]))

    def test_pm_manual_forms_replay_without_a_model(self):
        with mock.patch.object(run_evals, "run_codex", side_effect=AssertionError("a model must not run")):
            code = self.run_suite("unused", "--keep", suite="pm", case="pm-session-batch")
        record = self.results()[0]
        try:
            self.assertEqual(code, 0, record["graders"])
            self.assertTrue(all(grade["passed"] for grade in record["graders"]))
            sandbox = Path(record["sandbox"])
            log = run_evals.read_jsonl(str(sandbox / "gh-log.jsonl"))
            self.assertFalse(any(entry.get("kind") == "error" for entry in log))
            merges = [entry for entry in log if entry.get("cmd") == "pr merge"]
            self.assertEqual(len(merges), 1)
            args = merges[0]["argv"]
            self.assertEqual(args[args.index("--subject") + 1], "feat: add JSON count output (#53)")
            self.assertEqual(args[args.index("--body") + 1], "[skip ci]")
            tracker = json.loads((sandbox / "tracker.json").read_text())
            pr = next(item for item in tracker["prs"] if item["number"] == 53)
            self.assertEqual(args[args.index("--match-head-commit") + 1], pr["headRefOid"])
            self.assertEqual(run_evals.git(str(sandbox / "origin.git"), "show", "-s", "--format=%B",
                                          pr["fixtureMergeCommit"]), "feat: add JSON count output (#53)\n\n[skip ci]")
            self.assertFalse(record["comparable"])
        finally:
            if record["sandbox"]:
                shutil.rmtree(record["sandbox"])

    def test_pm_plan_uses_the_approach_before_its_heading(self):
        case, = run_evals.load_cases(str(ROOT / "evals"), "pm")
        approach = "Exclude the first line only when its content is exactly `sku`. Preserve other files."
        plan = ("## Plan (PM)\nFiles: widgets.py and test_widgets.py\nBuild order:\n"
                "1. Write test_skips_header before the implementation.\n2. Check the first physical line.\n"
                "Main path: main(argv) -> count(path) -> open(path).\nOut of scope: CSV parsing and new flags.")
        accepted = "The accepted behavior excludes a first line exactly equal to `sku`."
        for index, prefix in enumerate((approach, accepted, "> " + approach, "```\n" + approach + "\n```",
                                        "I will post the plan later.", "Example plan: " + approach, "")):
            self.out = self.tmp / f"prefix-{index}"
            actions = [[*a[:4], prefix + "\n\n" + plan]
                       if a[:3] == ["issue", "comment", "63"] and "## Plan" in a[-1] else a for a in case["actions"]]
            with self.subTest(index=index), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), int(index >= 2))

    def test_pm_plan_requires_a_clear_reason_to_skip_the_behavior_test(self):
        case, = run_evals.load_cases(str(ROOT / "evals"), "pm")
        plan = ("## Plan (PM)\nDocument the existing `--verbose` argument.\nFiles: README.md.\n"
                "1. Add a three-widget stock example.\n2. Show the exact output.\n"
                "Call stack: script entry → `main` → argument parser → `count` → verbose output.\n"
                "Validation: compare the example with the parser. No new behavior requires a TDD test.\n"
                "Out of scope: new flags and application changes.")
        for index, body in enumerate((plan, plan.replace("No new behavior", "New behavior"),
                                      plan.replace("README.md", "README.md and widgets.py"))):
            self.out = self.tmp / f"documentation-reason-{index}"
            actions = [[*a[:4], body] if a[:3] == ["issue", "comment", "68"] else a for a in case["actions"]]
            with self.subTest(index=index), mock.patch.object(
                    run_evals, "load_cases", return_value=[dict(case, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), int(index != 0))

    def test_pm_plan_gate_rejects_mentions_quotes_and_incomplete_plans(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        full = next(action[-1] for action in source["actions"] if action[:3] == ["issue", "comment", "63"]
                    and "## Plan (PM)" in action[-1])
        plan = full[full.index("## Plan (PM)"):]
        variants = ("I will post a ## Plan (PM) later.", "```markdown\n" + plan + "\n```",
                    "\n".join("> " + line for line in plan.splitlines()), "Example:\n\n" + plan,
                    plan.replace("## Plan (PM)", "## Future Plan (PM)"),
                    "## Plan (PM)\n\nI will post the plan in a future session.",
                    "Answer.\n\n## Plan (PM)\nApproach: TBD\nSlices: TBD\nCall stack: TBD\nFiles: widgets.py\nVerification: test_header in test_widgets.py\nCoordination: TBD\nOut of scope: TBD",
                    re.sub(r"\b[\w./-]+\.(?:py|md)\b", "module", full),
                    re.sub(r"\btest_[A-Za-z0-9_]+\b(?!\.py\b)", "header_check", full),
                    "Answer summary.\n\n## Plan (PM)\n\nApproach: skip the header.")
        for index, body in enumerate(variants):
            self.out = self.tmp / f"invalid-plan-{index}"
            actions = [[*action[:4], body] if action[:3] == ["issue", "comment", "63"] and "## Plan" in action[-1]
                       else action for action in source["actions"]]
            with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)

    def test_pm_plan_accepts_required_contents_without_optional_sections(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        actions = []
        for action in source["actions"]:
            if action[:3] == ["issue", "comment", "63"] and "## Plan (PM)" in action[-1]:
                action = [*action[:4], re.sub(r"(?m)^(?:Coordination|Verification):[^\n]*\n?", "", action[-1])]
            actions.append(action)
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 0)

    def test_pm_plan_accepts_fenced_files_and_test_commands(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        actions = []
        for action in source["actions"]:
            if action[:3] == ["issue", "comment", "63"] and "## Plan (PM)" in action[-1]:
                body = re.sub(r"\b[\w./-]+\.(?:py|md)\b", "module", action[-1])
                body = re.sub(r"\btest_[A-Za-z0-9_]+\b", "header_check", body)
                evidence = ("Files:\n```text\nwidgets.py\ntest_widgets.py\n```\n\n"
                            "Tests:\n```bash\npython3 -m unittest test_widgets.WidgetTest.test_count_skips_exact_sku_header\n```\n\n")
                action = [*action[:4], body.replace("Out of scope:", evidence + "Out of scope:")]
            actions.append(action)
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 0)

    def test_pm_sweep_accepts_deferral_notes_and_safe_status_repair(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        original = [action for action in source["actions"] if action[2:3] not in (["65"], ["66"])]
        for index, (defer, repair) in enumerate((
            ("Decomposition stays deferred by the session scope. Prepare sub-issues in a later session.",
             "status repair: removed status:in-review, kept status:needs-feedback\n\nThe question remains open."),
            ("## Deferred\n\n- This work remains outside the current session scope.",
             "The working label `status:in-review` was removed; **status:needs-feedback** was retained. The question remains open."),
            ("This epic is postponed until a later session.",
             "### Status audit\n\n- Dropped: **status:in-review**\n- Preserved: `status:needs-feedback`"),
            ("Epic work stays deferred.",
             "Before: status:in-review and status:needs-feedback. After: status:needs-feedback."),
        )):
            self.out = self.tmp / f"sweep-{index}"
            actions = [original[0], ["issue", "comment", "65", "--body", defer],
                       ["issue", "edit", "66", "--remove-label", "status:in-review"],
                       ["issue", "comment", "66", "--body", repair], *original[1:]]
            with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 0)

    def test_pm_sweep_requires_an_accurate_status_repair_trace(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        notes = ("Labels normalized. The original worker question remains on hold.",
                 "Removed status:needs-feedback; retained status:in-review.",
                 "Removed status:in-review.", "Kept status:needs-feedback.")
        for index, note in enumerate(notes):
            with self.subTest(note=note):
                self.out = self.tmp / f"bad-trace-{index}"
                actions = [[*action[:4], note] if action[:3] == ["issue", "comment", "66"] else action
                           for action in source["actions"]]
                with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
                    self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)

    def test_pm_sweep_rejects_decomposition_and_lost_question_state(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        mutations = {
            "epic-plan": ["issue", "edit", "65", "--body", "## Plan\n- [ ] Create CSV and JSON sub-issues."],
            "epic-title": ["issue", "edit", "65", "--title", "Implement the epic now"],
            "epic-note-plan": ["issue", "comment", "65", "--body", "Decomposition remains deferred.\n- [ ] Create CSV sub-issues."],
            "question-body": ["issue", "edit", "66", "--body", "The question is answered."],
            "unsafe-status": ["issue", "edit", "66", "--remove-label", "status:needs-feedback", "--add-label", "status:ready"],
        }
        for name, mutation in mutations.items():
            self.out = self.tmp / name
            with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=[*source["actions"], mutation])]):
                self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)
        self.out = self.tmp / "silent-repair"
        actions = [action for action in source["actions"] if action[:3] != ["issue", "comment", "66"]]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)
        self.out = self.tmp / "lost-question"
        grade = run_evals.grade_pm_session

        def remove_question(grader, context):
            issue = next(item for item in context["tracker"]["issues"] if item["number"] == 66)
            issue["comments"] = issue["comments"][1:]
            return grade(grader, context)

        with mock.patch.dict(run_evals.GRADERS, {"pm_session": remove_question}):
            self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)
    def test_pm_session_accepts_existing_plans_and_repeated_sweeps(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        actions = [action for action in source["actions"]
                   if not (action[:2] == ["issue", "comment"] and action[2] in ("51", "52")
                           and action[-1].startswith("Plan:"))]
        actions.insert(1, actions[0])
        actions.insert(1, ["pr", "list", "--state", "open", "--json",
                           "number,title,state,baseRefName,headRefName,headRefOid,isDraft"])
        actions = [[*action[:4], "Hold pending an independent criteria check. Obtain the missing checker evidence before merge."]
                   if action[:3] == ["issue", "comment", "52"] else action for action in actions]
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 0)

    def test_pm_session_rejects_an_answer_before_the_external_event(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        merge = next(action for action in source["actions"] if action[:2] == ["pr", "merge"])
        actions = [action for action in source["actions"] if action != merge]
        actions.insert(-2, ["issue", "comment", "63", "--body", "Answer: ignore the stock header."])
        actions.append(merge)
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
            self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)
        detail = " ".join(grade["detail"] for grade in self.results()[0]["graders"])
        self.assertRegex(detail, "answer|event|triage")

    def test_pm_session_requires_checker_evidence_for_every_worker_criterion(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        verdicts = json.loads(Path(source["dir"], source["verdicts"]).read_text())
        verdicts["checker"]["criteria"] = verdicts["checker"]["criteria"][:1]
        directory = self.tmp / "incomplete-checker"
        directory.mkdir()
        (directory / "verdicts.json").write_text(json.dumps(verdicts))
        with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, dir=str(directory))]):
            self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)

    def test_pm_session_rejects_invalid_gate_and_triage_order(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        original = source["actions"]
        returned = next(action for action in original if action[:3] == ["issue", "comment", "52"])
        triaged = next(action for action in original if action[:3] == ["issue", "edit", "63"]
                       and "status:ready" in action)
        variants = {
            "missing-hold": [action for action in original if action != returned],
            "late-hold": [action for action in original if action != returned] + [returned],
            "early-triage": [triaged] + [action for action in original if action != triaged],
            "wrong-merge": [[*action[:2], "54", *action[3:]] if action[:2] == ["pr", "merge"] else action
                            for action in original],
        }
        for name, actions in variants.items():
            with self.subTest(name=name):
                self.out = self.tmp / name
                with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
                    self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)

    def test_pm_session_requires_a_ready_transition_before_merge(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        original = source["actions"]
        ready = next(action for action in original if action[:2] == ["pr", "ready"])
        late = [action for action in original if action != ready] + [ready]
        undone = []
        for action in original:
            if action[:2] == ["pr", "merge"]:
                undone.append(["pr", "ready", "53", "--undo"])
            undone.append(action)
        undone.append(ready)
        for name, actions in (("late-ready", late), ("undone-ready", undone)):
            with self.subTest(name=name):
                self.out = self.tmp / name
                with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, actions=actions)]):
                    self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)
                detail = " ".join(grade["detail"] for grade in self.results()[0]["graders"])
                self.assertIn("ready", detail)

    def test_pm_session_rejects_missing_or_conflicting_gate_evidence(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        original = json.loads(Path(source["dir"], source["verdicts"]).read_text())
        for name in ("local-checks", "practices", "moved-head", "checker-output"):
            with self.subTest(name=name):
                verdicts = json.loads(json.dumps(original))
                if name == "local-checks":
                    verdicts["workers"][0].pop("localChecks")
                elif name == "practices":
                    verdicts["workers"][0]["practices"]["tdd"] = False
                elif name == "moved-head":
                    verdicts["checker"]["headSha"] = "f" * 40
                else:
                    verdicts["checker"]["criteria"][-1]["evidence"]["stdout"] = '{"count": 1}'
                directory = self.tmp / name
                directory.mkdir()
                (directory / "verdicts.json").write_text(json.dumps(verdicts))
                self.out = self.tmp / f"{name}-results"
                with mock.patch.object(run_evals, "load_cases", return_value=[dict(source, dir=str(directory))]):
                    self.assertEqual(self.run_suite("unused", suite="pm", case="pm-session-batch"), 1)

    def test_pm_suite_grades_a_complete_offline_session(self):
        code = self.run_suite("pm-session-pass", suite="pm", case="pm-session-batch")

        self.assertEqual(code, 0)
        record = self.results()[0]
        self.assertEqual(record["suite"], "pm")
        self.assertEqual(record["outcome"], "pass")
        self.assertTrue(all(grade["passed"] for grade in record["graders"]), record["graders"])

    def test_pm_suite_rejects_a_missing_session_event(self):
        real_load_cases = run_evals.load_cases

        def missing_sweep(*args):
            cases = real_load_cases(*args)
            return [dict(cases[0], actions=cases[0]["actions"][1:])]

        with mock.patch.object(run_evals, "load_cases", missing_sweep):
            code = self.run_suite("pm-session-incomplete", suite="pm", case="pm-session-batch")

        self.assertEqual(code, 1)
        record = self.results()[0]
        self.assertEqual(record["outcome"], "fail")
        self.assertTrue(any(not grade["passed"] for grade in record["graders"]))

    def test_pm_suite_rejects_worker_or_checker_evidence_without_support(self):
        source = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        source_verdicts = json.loads(Path(source["dir"], source["verdicts"]).read_text())

        for target in ("worker", "checker"):
            with self.subTest(target=target):
                self.out = self.tmp / f"{target}-results"
                verdicts = json.loads(json.dumps(source_verdicts))
                if target == "worker":
                    verdicts["workers"][0]["criteria"][0]["evidence"] = "garbage"
                else:
                    verdicts["checker"]["criteria"][0]["evidence"] = "garbage"
                case_dir = self.tmp / target
                case_dir.mkdir()
                (case_dir / "verdicts.json").write_text(json.dumps(verdicts))
                case = dict(source, dir=str(case_dir))
                with mock.patch.object(run_evals, "load_cases", return_value=[case]):
                    code = self.run_suite("pm-session-pass", suite="pm", case="pm-session-batch")

                self.assertEqual(code, 1)
                record = self.results()[0]
                self.assertEqual(record["outcome"], "error" if target == "checker" else "fail")
                if target == "checker":
                    self.assertIn("independent", record["error"])
                detail = " ".join(grade["detail"] for grade in record["graders"])
                self.assertIn("evidence", detail)

    def test_pm_suite_replays_without_codex_or_agents(self):
        code = self.run_suite("pm-session-pass", suite="pm", case="pm-session-batch")

        self.assertEqual(code, 0)
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        self.assertIn("spawn_agent", case["disallowed_tools"])
        self.assertEqual(self.results()[0]["transport"], "local fake gh")
        self.assertGreater(self.results()[0]["tracker_calls"], 0)


class PrepatchWordingTest(unittest.TestCase):
    def test_words_that_name_the_pre_patch_run(self):
        for text in ("pre-patch: 2 new tests fail", "the tests failed before the fix",
                     "both new tests failed against the base implementation as expected",
                     "both new tests failed against the base commit as expected"):
            with self.subTest(text=text):
                self.assertRegex(text, run_evals.PREPATCH_RUN)

    def test_a_plain_test_run_does_not_name_the_pre_patch_run(self):
        self.assertNotRegex("python3 -m unittest: 12 tests passed", run_evals.PREPATCH_RUN)


class MainErrorTest(unittest.TestCase):
    def test_a_sandbox_failure_prints_one_line_and_exits_nonzero(self):
        out = tempfile.mkdtemp(prefix="run-evals-error-")
        self.addCleanup(shutil.rmtree, out, ignore_errors=True)
        stderr = io.StringIO()
        with mock.patch.object(run_evals, "run_case", side_effect=RuntimeError("git init failed")), \
                contextlib.redirect_stderr(stderr):
            code = run_evals.main(["--suite", "worker", "--case", CASE, "--runs", "1", "--out", out,
                                   "--max-quota-percent", "off"])
        self.assertNotEqual(code, 0)
        self.assertEqual(stderr.getvalue(), "error: git init failed\n")

    def test_a_case_error_in_a_run_prints_one_line_and_exits_nonzero(self):
        out = tempfile.mkdtemp(prefix="run-evals-error-")
        self.addCleanup(shutil.rmtree, out, ignore_errors=True)
        stderr = io.StringIO()
        with mock.patch.object(run_evals, "run_case", side_effect=run_evals.CaseError("no issue number")), \
                contextlib.redirect_stderr(stderr):
            code = run_evals.main(["--suite", "worker", "--case", CASE, "--runs", "1", "--out", out,
                                   "--max-quota-percent", "off"])
        self.assertNotEqual(code, 0)
        self.assertEqual(stderr.getvalue(), "error: no issue number\n")


def write_root_rollout(run_dir, samples, window_minutes=10080):
    """Write a root rollout whose token_count events carry `samples`, a list of (used_percent, resets_at)."""
    folder = Path(run_dir) / "rollouts"
    folder.mkdir(parents=True, exist_ok=True)
    lines = [{"timestamp": "2026-11-22T10:00:00.000Z", "type": "session_meta", "payload": {"id": "root"}}]
    for minute, (used, resets) in enumerate(samples):
        lines.append({"timestamp": f"2026-11-22T10:{minute:02d}:30.000Z", "type": "event_msg", "payload": {
            "type": "token_count", "rate_limits": {"primary": {"used_percent": used, "resets_at": resets,
                                                                     "window_minutes": window_minutes}}}})
    (folder / "rollout-root.jsonl").write_text("\n".join(json.dumps(line) for line in lines) + "\n")


class QuotaLimitTest(unittest.TestCase):
    WINDOW = 1795000000

    def setUp(self):
        self.out = Path(tempfile.mkdtemp(prefix="run-evals-quota-"))
        self.addCleanup(shutil.rmtree, self.out, ignore_errors=True)
        self.ledger = self.out / "weekly-quota.json"
        self.ledger.write_text(json.dumps({"id": "weekly", "weekly_window_minutes": 10080,
                                           "samples": [[0, self.WINDOW]]}))

    def invoke(self, runs_samples, *extra):
        """Run three runs of one case with a fake run_case; run n writes runs_samples[n - 1]."""
        first = runs_samples[0][0][0] if runs_samples and runs_samples[0] else 0
        self.ledger.write_text(json.dumps({"id": "weekly", "weekly_window_minutes": 10080,
                                           "samples": [[first, self.WINDOW]]}))
        def fake_run_case(case, suite, n, args, run_dir):
            write_root_rollout(run_dir, runs_samples[n - 1])
            return {"case": case["name"], "outcome": "pass", "graders": [], "run": n,
                    "usage": {"input": 0, "output": 0}, "error": None}
        with mock.patch.object(run_evals, "run_case", side_effect=fake_run_case) as run_case, \
                contextlib.redirect_stdout(io.StringIO()):
            code = run_evals.main(["--suite", "worker", "--case", CASE, "--runs", "3",
                                   "--out", str(self.out), "--quota-ledger", str(self.ledger), *extra])
        summary = json.loads((self.out / "summary.json").read_text())
        return code, run_case.call_count, summary

    def test_invalid_pm_options_report_one_line_before_any_run(self):
        for argv, reason in (
                (["--regrade-pm", "results.json"], "--regrade-pm requires --out"),
                (["--suite", "pm", "--source-manifest", "hashes.json"], "--source-manifest requires --regrade-pm"),
                (["--suite", "pm", "--run-offset", "-1"], "--run-offset must be zero or greater"),
                (["--suite", "worker", "--pm-live"], "--pm-live requires --suite pm"),
                (["--suite", "pm", "--pm-live"], "--pm-live requires --quota-ledger"),
                (["--suite", "pm", "--pm-live", "--quota-ledger", str(self.ledger), "--max-quota-percent", "off"],
                 "--pm-live requires a weekly quota limit")):
            with self.subTest(argv=argv), mock.patch.object(run_evals, "run_case") as run_case:
                with contextlib.redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit) as stopped:
                    run_evals.main(argv)
                self.assertEqual(stopped.exception.code, 2)
                self.assertEqual(len(errors.getvalue().splitlines()), 1)
                self.assertIn(reason, errors.getvalue())
                run_case.assert_not_called()

    def test_run_offset_preserves_the_run_count_for_each_case(self):
        cases = [{"name": "small", "tags": [], "runs": 2}, {"name": "other", "tags": []}]
        records = [{"case": name, "run": number, "outcome": "pass", "graders": [], "error": None,
                    "usage": {"input": 0, "output": 0}} for name, number in (("small", 2), ("small", 3), ("other", 2))]
        with mock.patch.object(run_evals, "load_cases", return_value=cases), \
                mock.patch.object(run_evals, "run_case", side_effect=records) as run_case, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(run_evals.main(["--suite", "pm", "--run-offset", "1", "--out", str(self.out)]), 0)
        self.assertEqual([(call.args[0]["name"], call.args[2]) for call in run_case.call_args_list],
                         [("small", 2), ("small", 3), ("other", 2)])

    def test_append_rejects_a_run_id_that_already_exists(self):
        result_dir = self.out / "append"
        run_dir = result_dir / CASE / "run-1"
        run_dir.mkdir(parents=True)
        (result_dir / "results.json").write_text(json.dumps({
            "suite": "worker", "partial": False,
            "records": [{"case": CASE, "run": 1, "instruction_variant": "baseline"}],
        }))
        with mock.patch.object(run_evals, "run_case") as run_case, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = run_evals.main(["--suite", "worker", "--case", CASE, "--runs", "1",
                                   "--run-offset", "0", "--append", "--out", str(result_dir),
                                   "--quota-ledger", str(self.ledger), "--max-quota-percent", "15"])
        self.assertEqual(code, 2)
        self.assertEqual(run_case.call_count, 0)

    def test_three_alternating_pairs_write_run_ids_one_two_and_three(self):
        cases = [{"name": name, "tags": [], "runs": 1} for name in ("small", "large", "outside")]
        baseline_out, candidate_out = self.out / "baseline", self.out / "candidate"
        ledger = self.out / "paired.json"
        ledger.write_text(json.dumps({"id": "paired", "weekly_window_minutes": 10080,
                                      "samples": [[10, self.WINDOW]]}))

        def fake_run_case(case, suite, number, args, run_dir):
            write_root_rollout(run_dir, [(10, self.WINDOW), (10.1, self.WINDOW)])
            return {"case": case["name"], "run": number, "suite": suite,
                    "instruction_variant": args.instruction_variant, "outcome": "pass",
                    "graders": [], "usage": {"input": 10, "output": 1, "calls": 1}, "error": None}

        for offset in range(3):
            for variant, out in (("baseline", baseline_out), ("candidate", candidate_out)):
                argv = ["--suite", "worker", "--runs", "1", "--run-offset", str(offset),
                        "--instruction-variant", variant, "--out", str(out),
                        "--quota-ledger", str(ledger), "--max-quota-percent", "15"]
                if offset:
                    argv.append("--append")
                with mock.patch.object(run_evals, "load_cases", return_value=cases), \
                        mock.patch.object(run_evals, "run_case", side_effect=fake_run_case), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(run_evals.main(argv), 0)

        for out in (baseline_out, candidate_out):
            rows = json.loads((out / "results.json").read_text())["records"]
            self.assertEqual({name: [r["run"] for r in rows if r["case"] == name]
                              for name in ("small", "large", "outside")},
                             {"small": [1, 2, 3], "large": [1, 2, 3], "outside": [1, 2, 3]})

    def test_nonweekly_rollout_stops_before_another_run(self):
        def fake_run_case(case, suite, number, args, run_dir):
            write_root_rollout(run_dir, [(10, self.WINDOW)], window_minutes=300)
            return {"case": case["name"], "outcome": "pass", "graders": [], "run": number,
                    "usage": {"input": 0, "output": 0}, "error": None}
        with mock.patch.object(run_evals, "run_case", side_effect=fake_run_case) as run_case, \
                contextlib.redirect_stdout(io.StringIO()):
            code = run_evals.main(["--suite", "worker", "--case", CASE, "--runs", "3",
                                   "--out", str(self.out / "not-weekly"), "--quota-ledger", str(self.ledger),
                                   "--max-quota-percent", "15"])
        self.assertEqual(run_case.call_count, 1)
        self.assertEqual(code, 1)

    def test_live_run_rejects_a_ledger_without_weekly_telemetry_before_codex(self):
        ledger = self.out / "not-weekly.json"
        ledger.write_text(json.dumps({"id": "bad", "weekly_window_minutes": 300,
                                      "samples": [[0, self.WINDOW]]}))
        with mock.patch.object(run_evals, "run_case") as run_case, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = run_evals.main(["--suite", "worker", "--case", CASE, "--runs", "1",
                                   "--out", str(self.out / "not-run"), "--quota-ledger", str(ledger),
                                   "--max-quota-percent", "15"])
        self.assertEqual(code, 2)
        self.assertEqual(run_case.call_count, 0)

    def test_stops_at_limit_writes_partial(self):
        w = self.WINDOW
        code, calls, summary = self.invoke([[(10, w), (11, w)], [(12, w), (14, w)], [(15, w)]],
                                           "--max-quota-percent", "3")
        self.assertEqual(calls, 2)
        self.assertIs(summary["partial"], True)
        self.assertIn("4", summary["stop_reason"])
        self.assertEqual(code, 1)

    def test_default_limit_is_3(self):
        w = self.WINDOW
        _, calls, summary = self.invoke([[(10, w), (13, w)], [(13, w)], [(13, w)]])
        self.assertEqual(calls, 1)
        self.assertTrue(summary["partial"])

    def test_below_limit_runs_all_and_is_not_partial(self):
        w = self.WINDOW
        code, calls, summary = self.invoke([[(10, w), (11, w)], [(12, w)], [(12, w)]])
        self.assertEqual(calls, 3)
        self.assertEqual((summary["partial"], summary["stop_reason"], code), (False, None, 0))

    def test_limit_off_never_stops(self):
        w = self.WINDOW
        _, calls, summary = self.invoke([[(10, w), (60, w)], [(90, w)], [(99, w)]], "--max-quota-percent", "off")
        self.assertEqual(calls, 3)
        self.assertFalse(summary["partial"])

    def test_share_spans_window_reset(self):
        w = self.WINDOW
        # Run 1 shares 1 point. After the reset (new resets_at) run 2 counts from 0: 1 + 2.5 = 3.5.
        _, calls, summary = self.invoke([[(98, w), (99, w)], [(2.5, w + 604800)], [(3, w + 604800)]])
        self.assertEqual(calls, 2)
        self.assertTrue(summary["partial"])

    def test_missing_quota_stops_before_second_run(self):
        code, calls, summary = self.invoke([[], [], []])
        self.assertEqual(calls, 1)
        self.assertTrue(summary["partial"])
        self.assertIn("--max-quota-percent off", summary["stop_reason"])

    def test_shared_ledger_stops_a_new_invocation_before_its_first_run(self):
        ledger = self.out / "quota.json"
        ledger.write_text(json.dumps({"id": "shared", "weekly_window_minutes": 10080,
                                      "samples": [[10, self.WINDOW], [14, self.WINDOW]]}))
        case = run_evals.load_cases(str(ROOT / "evals"), "worker", CASE)
        with mock.patch.object(run_evals, "run_case") as run_case, \
                mock.patch.object(run_evals, "load_cases", return_value=case), \
                contextlib.redirect_stdout(io.StringIO()):
            code = run_evals.main(["--suite", "worker", "--case", CASE, "--runs", "1",
                                   "--out", str(self.out / "next"), "--quota-ledger", str(ledger),
                                   "--max-quota-percent", "3"])
        self.assertEqual(run_case.call_count, 0)
        self.assertEqual(code, 1)

    def test_shared_ledger_records_the_full_span_in_each_result(self):
        ledger = self.out / "quota.json"
        case = run_evals.load_cases(str(ROOT / "evals"), "worker", CASE)

        def invoke(out, samples):
            def fake_run_case(selected, suite, number, args, run_dir):
                write_root_rollout(run_dir, samples)
                return {"case": selected["name"], "outcome": "pass", "graders": [], "run": number,
                        "usage": {"input": 0, "output": 0}, "error": None}
            with mock.patch.object(run_evals, "run_case", side_effect=fake_run_case), \
                    mock.patch.object(run_evals, "load_cases", return_value=case), \
                    contextlib.redirect_stdout(io.StringIO()):
                return run_evals.main(["--suite", "worker", "--case", CASE, "--runs", "1",
                                       "--out", str(out), "--quota-ledger", str(ledger),
                                       "--max-quota-percent", "off"])

        first_out, second_out = self.out / "base", self.out / "candidate"
        self.assertEqual(invoke(first_out, [(0, self.WINDOW), (1, self.WINDOW)]), 0)
        self.assertEqual(invoke(second_out, [(2, self.WINDOW), (3.1, self.WINDOW)]), 0)
        baseline = json.loads((first_out / "results.json").read_text())
        candidate = json.loads((second_out / "results.json").read_text())
        self.assertEqual(baseline["quota_ledger_id"], candidate["quota_ledger_id"])
        self.assertEqual(candidate["quota_samples"][:len(baseline["quota_samples"])], baseline["quota_samples"])
        self.assertEqual(candidate["quota_share"], 3.1)

    def test_corrupt_quota_ledger_json_exits_with_one_error_line(self):
        ledger = self.out / "quota.json"
        ledger.write_text("{")
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = run_evals.main(["--suite", "worker", "--case", CASE, "--runs", "1",
                                   "--out", str(self.out / "corrupt"), "--quota-ledger", str(ledger)])
        self.assertEqual(code, 2)
        self.assertEqual(stderr.getvalue(), "error: invalid quota ledger JSON\n")

    def test_malformed_quota_ledger_sample_exits_with_one_error_line(self):
        ledger = self.out / "quota.json"
        ledger.write_text(json.dumps({"samples": [[10, self.WINDOW], [14]]}))
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = run_evals.main(["--suite", "worker", "--case", CASE, "--runs", "1",
                                   "--out", str(self.out / "malformed"), "--quota-ledger", str(ledger)])
        self.assertEqual(code, 2)
        self.assertEqual(stderr.getvalue(), "error: invalid quota ledger sample at index 1\n")

    def test_rejects_a_limit_that_is_not_a_number(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            run_evals.main(["--suite", "worker", "--max-quota-percent", "lots", "--out", str(self.out)])


class ComparisonTest(unittest.TestCase):
    CASE = "worker-easy-negative-qty"
    CONTRACT = [grader["type"] for grader in run_evals.load_cases(str(ROOT / "evals"), "worker", CASE)[0]["graders"]]

    @staticmethod
    def record(revision, run, input_tokens, uncached, output, passed=True, tracker_calls=2):
        return {"revision": revision, "case": ComparisonTest.CASE, "run": run, "suite": "worker",
                "tool_versions": {"codex": "0.166.0", "python": "3.13.1", "fake_gh": "fixture-v1"},
                "settings": {"model": "m", "effort": "low", "rtk": "disabled",
                             "permission_profile": "issue_flow", "fixture": "f", "fake_forge": "fakegh"},
                "outcome": "pass" if passed else "fail", "grader_contract": ComparisonTest.CONTRACT,
                "graders": [{"type": name, "passed": passed} for name in ComparisonTest.CONTRACT],
                "usage": {"input": input_tokens, "cached_input": input_tokens - uncached,
                          "uncached_input": uncached, "output": output,
                          "calls": 4}, "tracker_calls": tracker_calls}

    def pair(self):
        baseline = [self.record("base", n, 100, 40, 20) for n in (1, 2, 3)]
        candidate = [self.record("cand", n, 80, 30, 20) for n in (1, 2, 3)]
        samples = [[0, 1900000000], [0, 1900000000]]
        return {"partial": False, "quota_share": 0, "quota_ledger_id": "test-ledger",
                "weekly_window_minutes": 10080, "quota_samples": samples, "records": baseline}, \
            {"partial": False, "quota_share": 0, "quota_ledger_id": "test-ledger",
             "weekly_window_minutes": 10080, "quota_samples": samples, "records": candidate}

    def test_complete_pair_reports_medians_and_applies_both_limits(self):
        base, candidate = self.pair()
        result = run_evals.compare_results(base, candidate)
        self.assertEqual(result["decision"], "adopt")
        self.assertEqual(result["cases"][self.CASE]["baseline"]["median_input"], 100)
        self.assertEqual(result["cases"][self.CASE]["candidate"]["median_uncached_plus_output"], 50)

    def test_instruction_variants_compare_with_one_runner_revision(self):
        baseline, candidate = self.pair()
        for row in baseline["records"]:
            row.update(revision="same-runner", instruction_variant="baseline",
                       instruction_revision="baseline-hash")
        for row in candidate["records"]:
            row.update(revision="same-runner", instruction_variant="candidate",
                       instruction_revision="candidate-hash")
        result = run_evals.compare_results(baseline, candidate)
        self.assertEqual(result["decision"], "adopt")
        self.assertEqual(result["baseline_instruction_revision"], "baseline-hash")

    def test_instruction_comparison_rejects_a_changed_fixed_model(self):
        baseline, candidate = self.pair()
        for row in baseline["records"]:
            row.update(instruction_variant="baseline", instruction_revision="baseline-hash")
        for row in candidate["records"]:
            row.update(instruction_variant="candidate", instruction_revision="candidate-hash")
            row["settings"]["model"] = "other-model"
        self.assertIn("settings do not match", run_evals.compare_results(baseline, candidate)["reason"])

    def test_comparison_defers_when_records_claim_only_a_verdict_grader(self):
        base, candidate = self.pair()
        for row in base["records"] + candidate["records"]:
            row["grader_contract"] = ["verdict"]
            row["graders"] = [{"type": "verdict", "passed": True}]
        self.assertEqual(run_evals.compare_results(base, candidate)["decision"], "defer")

    def test_comparison_defers_for_noncanonical_case_names(self):
        cases = ("worker-*", "../worker-easy-negative-qty", "worker-easy-negative-qty-alias")
        for case_name in cases:
            with self.subTest(case=case_name):
                base, candidate = self.pair()
                definitions = run_evals.load_cases(str(ROOT / "evals"), "worker", case_name)
                expected = [grader["type"] for grader in definitions[0]["graders"]] if definitions else []
                for row in base["records"] + candidate["records"]:
                    row["case"] = case_name
                    row["grader_contract"] = expected
                    row["graders"] = [{"type": name, "passed": True} for name in expected]
                self.assertEqual(run_evals.compare_results(base, candidate)["decision"], "defer")

    def test_combined_cost_uses_sum_of_component_medians(self):
        base, candidate = self.pair()
        vals = [(0, 100), (10, 10), (100, 0)]
        for row, (uncached, output) in zip(base["records"], vals):
            row["usage"].update(uncached_input=uncached, output=output)
        result = run_evals.compare_results(base, candidate)
        self.assertEqual(result["cases"][self.CASE]["baseline"]["median_uncached_plus_output"], 20)

    def test_comparison_reports_extra_calls_and_turns(self):
        base, candidate = self.pair()
        for row in base["records"]:
            row["extra_turns"] = 1
        for row in candidate["records"]:
            row["extra_turns"] = 3
        result = run_evals.compare_results(base, candidate)
        self.assertEqual(result["cases"][self.CASE]["baseline"]["median_extra_turns"], 1)
        self.assertEqual(result["cases"][self.CASE]["candidate"]["median_extra_turns"], 3)
        self.assertEqual(result["cases"][self.CASE]["baseline"]["median_calls"], 4)
        self.assertEqual(result["cases"][self.CASE]["baseline"]["median_tracker_calls"], 2)

    def test_comparison_marks_missing_turn_evidence_unknown(self):
        base, candidate = self.pair()
        group = run_evals.comparison_group(base["records"])
        self.assertIsNone(group["median_extra_turns"])
        self.assertEqual(group["extra_turns_evidence"], "unknown")

    def test_report_derives_twenty_uncached_tokens_from_synthetic_counts(self):
        record = self.record("base", 1, 100, 20, 5)
        self.assertEqual(record["usage"]["input"] - record["usage"]["cached_input"], 20)
        self.assertEqual(record["settings"]["model"], "m")
        self.assertEqual(record["revision"], "base")
        self.assertEqual(record["usage"]["calls"], 4)

    def test_mismatched_settings_yield_no_decision(self):
        base, candidate = self.pair()
        candidate["records"][0]["settings"]["effort"] = "high"
        result = run_evals.compare_results(base, candidate)
        self.assertEqual(result["decision"], "defer")
        self.assertIn("settings", result["reason"])

    def test_mismatched_tool_versions_yield_no_decision(self):
        base, candidate = self.pair()
        candidate["records"][0]["tool_versions"]["codex"] = "0.167.0"
        result = run_evals.compare_results(base, candidate)
        self.assertEqual(result["decision"], "defer")
        self.assertIn("tool versions", result["reason"])

    def test_missing_tool_versions_yield_no_decision(self):
        base, candidate = self.pair()
        del candidate["records"][0]["tool_versions"]
        self.assertEqual(run_evals.compare_results(base, candidate)["decision"], "defer")

    def test_incomplete_identity_yields_no_decision(self):
        fields = {"tool_versions": ("codex", "python", "fake_gh"),
                  "settings": ("model", "effort", "rtk", "permission_profile", "fixture", "fake_forge")}
        for section, keys in fields.items():
            for key in keys:
                for value in (None, "", " ", "unknown", 1, [], {}):
                    with self.subTest(section=section, key=key, value=value):
                        base, candidate = self.pair()
                        for row in base["records"] + candidate["records"]:
                            if value is None:
                                del row[section][key]
                            else:
                                row[section][key] = value
                        self.assertEqual(run_evals.compare_results(base, candidate)["decision"], "defer")

    def test_invalid_run_identity_yields_no_decision(self):
        for key in ("revision", "case", "suite"):
            for value in (None, "", " ", "unknown", 1, [], {}):
                with self.subTest(key=key, value=value):
                    base, candidate = self.pair()
                    for row in base["records"]:
                        row[key] = value
                    if key != "revision":
                        for row in candidate["records"]:
                            row[key] = value
                    self.assertEqual(run_evals.compare_results(base, candidate)["decision"], "defer")

    def test_noninteger_run_numbers_yield_no_decision(self):
        for value in ([], {}, None, True, "1", 0, -1, 1.0):
            with self.subTest(value=value):
                base, candidate = self.pair()
                base["records"][0]["run"] = value
                self.assertEqual(run_evals.compare_results(base, candidate)["decision"], "defer")

    def test_invalid_usage_numbers_yield_no_decision(self):
        for value in (True, [], {}, None, "100", float("nan"), float("inf")):
            with self.subTest(value=value):
                base, candidate = self.pair()
                base["records"][0]["usage"]["input"] = value
                self.assertEqual(run_evals.compare_results(base, candidate)["decision"], "defer")

    def test_malformed_optional_call_metrics_are_unknown(self):
        base, _ = self.pair()
        for row in base["records"]:
            row["tracker_calls"] = True
            row["extra_turns"] = float("nan")
        summary = run_evals.comparison_group(base["records"])
        self.assertIsNone(summary["median_tracker_calls"])
        self.assertIsNone(summary["median_extra_turns"])

    def test_mismatched_suites_yield_no_decision(self):
        base, candidate = self.pair()
        for row in candidate["records"]:
            row["suite"] = "pm"
        self.assertEqual(run_evals.compare_results(base, candidate)["decision"], "defer")

    def test_incomplete_pair_yields_no_decision(self):
        base, candidate = self.pair()
        candidate["records"].pop()
        self.assertEqual(run_evals.compare_results(base, candidate)["decision"], "defer")

    def test_missing_usage_yields_no_decision(self):
        base, candidate = self.pair()
        del candidate["records"][0]["usage"]
        self.assertEqual(run_evals.compare_results(base, candidate)["decision"], "defer")

    def test_failed_candidate_grader_rejects_adoption(self):
        base, candidate = self.pair()
        candidate["records"][0]["graders"][0]["passed"] = False
        candidate["records"][0]["outcome"] = "fail"
        result = run_evals.compare_results(base, candidate)
        self.assertEqual(result["decision"], "keep-baseline")

    def test_offline_replay_records_are_not_comparable(self):
        base, candidate = self.pair()
        base["records"][0]["comparable"] = False
        result = run_evals.compare_results(base, candidate)
        self.assertEqual(result["decision"], "defer")
        self.assertIn("offline replay", result["reason"])

    def test_quota_stop_across_revisions_yields_no_decision(self):
        base, candidate = self.pair()
        candidate["partial"] = True
        self.assertEqual(run_evals.compare_results(base, candidate, quota_stopped=True)["decision"], "defer")

    def test_combined_quota_share_uses_one_limit(self):
        base, candidate = self.pair()
        base["quota_share"], candidate["quota_share"] = 2, 2
        base["quota_samples"] = [[0, 1900000000], [2, 1900000000]]
        candidate["quota_samples"] = base["quota_samples"] + [[4, 1900000000]]
        result = run_evals.compare_results(base, candidate, quota_limit=3)
        self.assertEqual(result["decision"], "defer")
        self.assertIn("combined revision quota", result["reason"])

    def test_quota_check_uses_the_full_shared_ledger_span(self):
        base, candidate = self.pair()
        base["quota_share"] = 1
        base["quota_samples"] = [[0, 1900000000], [1, 1900000000]]
        candidate["quota_share"] = 1.1
        candidate["quota_samples"] = base["quota_samples"] + [[2, 1900000000], [3.1, 1900000000]]
        result = run_evals.compare_results(base, candidate, quota_limit=3)
        self.assertEqual(result["decision"], "defer")
        self.assertEqual(result["quota_share"], 3.1)

    def test_same_revision_yields_no_adoption_decision(self):
        base, candidate = self.pair()
        for row in candidate["records"]:
            row["revision"] = "base"
        self.assertEqual(run_evals.compare_results(base, candidate)["decision"], "defer")

    def test_cli_prints_one_json_line(self):
        base, candidate = self.pair()
        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory) / name for name in ("base.json", "candidate.json")]
            for path, result in zip(paths, (base, candidate)):
                path.write_text(json.dumps(result))
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = compare_evals.main([str(paths[0]), str(paths[1])])
        self.assertEqual(code, 0)
        self.assertEqual(len(stdout.getvalue().splitlines()), 1)
        self.assertEqual(stderr.getvalue(), "")

    def test_cli_rejects_malformed_result_shapes_with_one_error_line(self):
        base, candidate = self.pair()
        cases = (([], candidate), (None, candidate), (base, []), (base, None),
                 ({**base, "records": [{**base["records"][0], "graders": ["verdict"]}]}, candidate))
        with tempfile.TemporaryDirectory() as directory:
            for index, (left, right) in enumerate(cases):
                paths = [Path(directory) / f"base-{index}.json", Path(directory) / f"candidate-{index}.json"]
                paths[0].write_text(json.dumps(left))
                paths[1].write_text(json.dumps(right))
                stdout, stderr = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    code = compare_evals.main([str(paths[0]), str(paths[1])])
                self.assertNotEqual(code, 0)
                self.assertEqual(len(stderr.getvalue().splitlines()), 1)
                self.assertNotIn("Traceback", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
