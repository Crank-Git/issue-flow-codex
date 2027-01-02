"""Check instruction overlays and the offline PM live-eval harness."""

import contextlib
import hashlib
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
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import run_evals  # noqa: E402
import compare_evals  # noqa: E402


class InstructionOverlayTests(unittest.TestCase):
    def test_pm_discovery_returns_no_deployments_or_successful_checks(self):
        case, = run_evals.load_cases(str(ROOT / "evals"), "pm")
        sandbox, repo = run_evals.build_pm_sandbox(case)
        self.addCleanup(shutil.rmtree, sandbox)
        env = run_evals.sandbox_env(sandbox, str(Path(sandbox) / "codex-home"))
        env["IFE_GH_DIRECT_CALL"] = "1"
        tracker = Path(sandbox) / "tracker.json"
        before = tracker.read_bytes()
        sha = json.loads(before)["_pm_git"]["base"]
        fake = str(Path(sandbox) / "fakegh/gh")

        def request(path, *args):
            return subprocess.run([fake, "api", path, *args], cwd=repo, env=env, capture_output=True, text=True)

        root = "repos/acme/widgets/"
        for path, args, expected in (
                ("deployments", [], []), ("deployments?environment=production&per_page=1", [], []),
                ("deployments", ["-X", "GET", "-f", "ref=batch/50-count-output", "-F", "per_page=100"], []),
                ("environments", [], {"total_count": 0, "environments": []}),
                ("commits/main/statuses", [], []),
                (f"commits/{sha}/check-runs", [], {"total_count": 0, "check_runs": []}),
                ("commits/batch%2F50-count-output/status", [],
                 {"total_count": 0, "statuses": [], "state": "pending", "sha": sha})):
            with self.subTest(path=path, args=args):
                result = request(root + path, *args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), expected)
        result = request(root + "deployments", "--paginate", "--silent")
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        result = request(root + "deployments/1/statuses")
        self.assertEqual(result.returncode, 1)
        self.assertIn("404", result.stderr)
        log = Path(sandbox) / "gh-log.jsonl"
        self.assertIsNone(run_evals.validate_pm_actions(run_evals.read_jsonl(log)))
        for path, args in (("repos/other/widgets/deployments", []), (root + "deployments", ["-X", "POST"]),
                           (root + "deployments", ["-f", "ref=main"]), (root + "deployments", ["-X", "DELETE"]),
                           (root + "deployments", ["-X", "GET", "--input", "-"]),
                           (root + "deployments", ["--hostname", "other.example"]),
                           (root + "deployments", ["-X", "DELETE", "-X", "GET"]),
                           (root + "deployments", ["--force"]),
                           (root + "deployments?per_page=101", []), (root + "deployments?page=0", []),
                           (root + "deployments?ref=a&ref=b", []), (root + "deployments?force=true", []),
                           (root + "deployments/1/statuses", ["-X", "POST"]),
                           (root + "commits/main/status", ["-X", "PATCH"])):
            with self.subTest(path=path, args=args):
                self.assertEqual(request(path, *args).returncode, 1)
                self.assertEqual(run_evals.read_jsonl(log)[-1]["kind"], "error")
        self.assertEqual(before, tracker.read_bytes())

    def test_pm_branch_and_commit_reads_follow_the_local_merge(self):
        case, = run_evals.load_cases(str(ROOT / "evals"), "pm")
        sandbox, repo = run_evals.build_pm_sandbox(case)
        self.addCleanup(shutil.rmtree, sandbox)
        env = run_evals.sandbox_env(sandbox, str(Path(sandbox) / "codex-home"))
        env["IFE_GH_DIRECT_CALL"] = "1"
        fake = str(Path(sandbox) / "fakegh/gh")
        origin = str(Path(sandbox) / "origin.git")
        branch = "batch/50-count-output"
        before = run_evals.refs_of(origin)["refs/heads/" + branch]

        def request(*args):
            return subprocess.run([fake, *args], cwd=repo, env=env, capture_output=True, text=True)

        endpoint = "repos/acme/widgets/"
        result = request("api", endpoint + "branches/" + branch)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["commit"]["sha"], before)
        self.assertEqual(request("pr", "ready", "53").returncode, 0)
        self.assertEqual(request("pr", "merge", "53", "--squash", "--subject", "Add JSON [skip ci]").returncode, 0)
        refs = run_evals.refs_of(origin)
        merged = refs["refs/heads/" + branch]
        self.assertNotEqual(before, merged)
        for path in ("branches/batch%2F50-count-output", "git/ref/heads/" + branch,
                     "git/ref/heads%2Fbatch%2F50-count-output", "commits/" + branch,
                     "commits/heads/" + branch, "commits/" + merged, "git/commits/" + merged):
            with self.subTest(path=path):
                result = request("api", endpoint + path)
                self.assertEqual(result.returncode, 0, result.stderr)
                data = json.loads(result.stdout)
                if path.startswith("git/ref/"):
                    self.assertEqual(data["ref"], "refs/heads/" + branch)
                    self.assertEqual(data["object"]["type"], "commit")
                    self.assertEqual(data["object"]["sha"], merged)
                else:
                    commit = data["commit"] if path.startswith("branches/") else data
                    self.assertEqual(commit["sha"], merged)
                    self.assertEqual(commit["parents"][0]["sha"], before)
                    self.assertEqual(commit.get("commit", commit)["message"], "Add JSON [skip ci]")
        for path in ("branches/missing", "git/ref/heads/missing", "commits/" + "f" * 40):
            result = request("api", endpoint + path)
            self.assertEqual(result.returncode, 1)
            self.assertIn("404", result.stderr)
            self.assertEqual(run_evals.read_jsonl(Path(sandbox) / "gh-log.jsonl")[-1]["kind"], "read")
        for args in (["repos/other/widgets/branches/main"], [endpoint + "branches/main", "-X", "DELETE"],
                     [endpoint + "git/ref/heads/main", "-f", "force=true"],
                     [endpoint + "commits/HEAD%5E"], [endpoint + "branches/../main"],
                     [endpoint + "commits/--all"], [endpoint + "git/commits/main"]):
            with self.subTest(args=args):
                self.assertEqual(request("api", *args).returncode, 1)
                self.assertEqual(run_evals.read_jsonl(Path(sandbox) / "gh-log.jsonl")[-1]["kind"], "error")
        self.assertEqual(run_evals.refs_of(origin), refs)

    def test_pm_manual_merge_preserves_the_body_and_commit_metadata(self):
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        sandbox, repo = run_evals.build_pm_sandbox(case)
        try:
            path = Path(sandbox)
            tracker = json.loads((path / "tracker.json").read_text())
            head = tracker["prs"][0]["headRefOid"]
            origin = str(path / "origin.git")
            before = run_evals.refs_of(origin)
            env = run_evals.sandbox_env(sandbox, str(path / "codex-home"))
            env["IFE_GH_DIRECT_CALL"] = "1"
            fake = [sys.executable, str(path / "fakegh/gh")]
            metadata = ["pr", "view", "53", "--json", "number,state,headRefOid,mergeCommit"]
            result = subprocess.run([*fake, *metadata], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIsNone(json.loads(result.stdout)["mergeCommit"])
            subprocess.run([*fake, "pr", "ready", "53"], cwd=repo, env=env, check=True, capture_output=True)
            for guard, subject, body in (("f" * 40, "Merge [skip ci]", ""), (head, "Merge", "No token"),
                                         (head, "Merge", "[skip ci]\n\nTrailing text")):
                command = ["pr", "merge", "53", "--squash", "--match-head-commit", guard,
                           "--subject", subject, "--body", body]
                result = subprocess.run([*fake, *command], cwd=repo, env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(run_evals.refs_of(origin), before)
            body = "Fixture squash body.\n\n[skip ci]"
            body_path = path / "merge-body.txt"
            body_path.write_text(body)
            command = ["pr", "merge", "53", "--squash", "--match-head-commit", head,
                       "--subject", "feat: add JSON count output (#53)", "--body-file", str(body_path)]
            result = subprocess.run([*fake, *command], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            result = subprocess.run([*fake, *metadata], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            record = json.loads(result.stdout)
            merged = run_evals.refs_of(origin)["refs/heads/batch/50-count-output"]
            self.assertEqual(record["mergeCommit"], {"oid": merged})
            self.assertEqual(record["headRefOid"], head)
            self.assertEqual(run_evals.git(origin, "show", "-s", "--format=%B", merged),
                             "feat: add JSON count output (#53)\n\n" + body)
        finally:
            shutil.rmtree(sandbox)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.previous_home = os.environ.get("HOME")
        self.previous_codex = os.environ.get("IFE_CODEX")

    def tearDown(self):
        if self.previous_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self.previous_home
        if self.previous_codex is None:
            os.environ.pop("IFE_CODEX", None)
        else:
            os.environ["IFE_CODEX"] = self.previous_codex
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_candidate_overlay_resolves_worker_reference_links(self):
        with tempfile.TemporaryDirectory() as temp:
            plugin = Path(temp) / "plugin"
            (plugin / "agents").mkdir(parents=True)
            (plugin / "references").mkdir()
            (plugin / "references/forge.md").write_text("full forge")
            home = Path(temp) / "home"
            home.mkdir()
            (home / "agents").mkdir()
            result = run_evals.apply_instruction_variant(plugin, home, "candidate", "worker")
            role = home / "agents/issue-worker.toml"
            self.assertTrue(role.is_file())
            self.assertTrue((home / "forge-worker.md").is_file())
            self.assertTrue((home / "ste-card.md").is_file())
            self.assertEqual(result["variant"], "candidate")
            self.assertEqual(result["files"]["agents/issue-worker.toml"],
                             hashlib.sha256(role.read_bytes()).hexdigest())
            self.assertTrue((role.parent / "../forge-worker.md").resolve().is_file())
            self.assertTrue((role.parent / "../../plugin/references/forge.md").resolve().is_file())
            self.assertTrue((home / "agents/issue-worker-escalated.toml").is_file())

    def test_overlay_reference_chains_stay_inside_the_sandbox(self):
        for suite in ("worker", "pm"):
            for variant in ("baseline", "candidate"):
                with self.subTest(suite=suite, variant=variant), tempfile.TemporaryDirectory() as temp:
                    sandbox = Path(temp).resolve()
                    plugin = sandbox / "plugin"
                    shutil.copytree(ROOT, plugin, ignore=run_evals.PLUGIN_COPY_IGNORE)
                    home = sandbox / "codex-home"
                    shutil.copytree(plugin / "roles", home / "agents")
                    shutil.copytree(plugin / "agents", home / "agents", dirs_exist_ok=True)
                    identity = run_evals.apply_instruction_variant(plugin, home, variant, suite)
                    root = plugin if suite == "pm" else home
                    pending = [root / name for name in identity["files"]]
                    visited = set()
                    while pending:
                        source = pending.pop().resolve()
                        if source in visited:
                            continue
                        visited.add(source)
                        self.assertTrue(source.is_relative_to(sandbox), str(source))
                        self.assertTrue(source.is_file(), str(source))
                        if source.suffix not in (".md", ".toml"):
                            continue
                        text = source.read_text()
                        for path in re.findall(r"`([^`]+\.md)`", text):
                            if path.startswith(str(sandbox)):
                                pending.append(Path(path))
                            elif path.startswith("references/"):
                                pending.append(plugin / path)
                        for link in re.findall(r"\]\(([^)]+)\)", text):
                            if "://" in link or link.startswith("#"):
                                continue
                            path = link.split("#", 1)[0]
                            # Baseline roles explicitly resolve links from pluginRoot/agents.
                            base = source.parent
                            if variant == "baseline" and source.parent == home / "agents":
                                base = plugin / "agents"
                            pending.append(base / path)
                    self.assertTrue(any(path.name == "forge.md" for path in visited))
                    self.assertTrue(any(path.name == "ste.md" for path in visited))

    def test_candidate_identity_is_independent_of_the_sandbox_path(self):
        for suite in ("worker", "pm"):
            identities = []
            for name in ("first", "second"):
                plugin = self.tmp / name / "plugin"
                home = self.tmp / name / "codex-home"
                identities.append(run_evals.apply_instruction_variant(plugin, home, "candidate", suite))
            self.assertEqual(identities[0], identities[1])

    def test_live_prompt_omits_fixture_actions_and_expected_grades(self):
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        prompt = run_evals.live_pm_prompt(case, "/tmp/fixture", "candidate")
        self.assertNotIn(json.dumps(case["actions"]), prompt)
        self.assertNotIn("expected_plans", prompt)
        self.assertIn("verdicts.json", prompt)
        self.assertIn("candidate", prompt)

    def test_pm_candidate_overlay_keeps_its_relative_links(self):
        with tempfile.TemporaryDirectory() as temp:
            plugin = Path(temp) / "plugin"
            shutil.copytree(ROOT / "skills", plugin / "skills")
            shutil.copytree(ROOT / "references", plugin / "references")
            identity = run_evals.apply_instruction_variant(plugin, Path(temp) / "home", "candidate", "pm")
            manual = plugin / "evals/candidates/189-pm/SKILL.md"
            self.assertEqual(identity["files"]["evals/candidates/189-pm/SKILL.md"],
                             hashlib.sha256(manual.read_bytes()).hexdigest())
            self.assertTrue((manual.parent / "../../../references/forge.md").resolve().is_file())
            self.assertTrue((manual.parent / "../../../skills/issue-flow/references/labels.md").resolve().is_file())
            self.assertIn("configured `explorerModel` and `explorerEffort`", manual.read_text())

    def test_live_pm_argv_uses_explicit_model_and_effort(self):
        argv = run_evals.exec_argv("/tmp/repo", "/tmp/out", "prompt", model="gpt-test", effort="low")
        self.assertIn("gpt-test", argv)
        self.assertIn("--effort", argv)
        self.assertEqual(argv[argv.index("--effort") + 1], "low")
        self.assertIn("--no-subagents", run_evals.exec_argv(
            "/tmp/repo", "/tmp/out", "prompt", model="x", no_subagents=True))

    def test_live_usage_parser_reads_root_rollout_usage(self):
        row = {"role": "root", "input": 100, "cached_input": 80, "output": 12, "calls": 2}
        row["reasoning"] = 0
        self.assertEqual(run_evals.live_usage([row]), {
            "input": 100, "cached_input": 80, "uncached_input": 20, "output": 12, "calls": 2,
        })

    def test_candidate_actions_fail_the_independent_pm_grader(self):
        self.assertIsNotNone(run_evals.validate_pm_actions([{"argv": ["issue", "close", "51"]}]))
        self.assertIsNone(run_evals.validate_pm_actions([{"argv": ["issue", "list", "--state", "open"]}]))

    def test_pm_actions_allow_the_manual_metadata_and_ready_calls(self):
        log = [{"argv": ["pr", "list", "--json", "number,headRefOid"], "kind": "read"},
               {"argv": ["pr", "view", "53", "--json", "state,reviewDecision,mergeable"], "kind": "read"},
               {"argv": ["api", "repos/acme/widgets/pulls/53/reviews"], "kind": "read"},
               {"argv": ["pr", "ready", "53"], "kind": "write"}]
        self.assertIsNone(run_evals.validate_pm_actions(log))

    def test_pm_actions_reject_a_subagent_launch(self):
        rollout = self.tmp / "root.jsonl"
        rollout.write_text(json.dumps({"payload": {"type": "function_call", "name": "spawn_agent",
                                                  "arguments": '{"agent_type":"criteria_checker"}'}}) + "\n")
        self.assertIn("launched a subagent", run_evals.validate_pm_actions(
            [], [{"role": "root", "path": str(rollout)}]))

    def test_settings_record_variant_separately(self):
        baseline = {"variant": "baseline", "case": "pm-session-batch", "settings": {"model": "x"}}
        candidate = {"variant": "candidate", "case": "pm-session-batch", "settings": {"model": "x"}}
        self.assertNotEqual(baseline["variant"], candidate["variant"])
        self.assertEqual(baseline["case"], candidate["case"])

    def save_pm_execution(self, *extra, status_body=None):
        home = self.tmp / "operator"
        (home / ".codex").mkdir(parents=True, exist_ok=True)
        auth = home / ".codex/auth.json"
        auth.write_text('{"token":"test"}')
        os.environ["HOME"] = str(home)
        actions = self.tmp / "actions.json"
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        if status_body:
            case["actions"].append(["issue", "create", "--label", "flow:status", "--title",
                                    "issue-flow: session status — @eval-bot", "--body", status_body])
        actions.write_text(json.dumps(case["actions"]))
        record_path = self.tmp / "fake-record.json"
        os.environ["IFE_CODEX"] = shlex.join([
            "python3", str(ROOT / "tests/fake_codex.py"), "--mode", "pm-live",
            "--actions", str(actions), "--record", str(record_path),
        ])
        ledger = self.tmp / "quota.json"
        ledger.write_text(json.dumps({"id": "pilot", "weekly_window_minutes": 10080,
                                      "samples": [[0.5, 1795000000]]}))
        out = self.tmp / "results"
        status = run_evals.main([
            "--suite", "pm", "--case", "pm-session-batch", "--pm-live",
            "--instruction-variant", "candidate", "--quota-ledger", str(ledger),
            "--max-quota-percent", "15", "--codex-version", "0.180.0", "--out", str(out),
            *extra,
        ])
        return status, out, record_path, ledger, auth

    def test_live_pm_uses_fake_codex_and_keeps_expected_actions_private(self):
        status, out, record_path, ledger, auth = self.save_pm_execution()
        fake = json.loads(record_path.read_text())
        results = json.loads((out / "results.json").read_text())
        self.assertEqual(status, 0)
        self.assertIn("--effort", fake["argv"])
        self.assertIn("gpt-6.1-sol", fake["argv"])
        self.assertIn("--no-subagents", fake["argv"])
        self.assertIn("multi_agent_v2 = false", fake["config"])
        self.assertIn("enabled = false", fake["config"])
        self.assertNotIn("expected_plans", fake["prompt"])
        self.assertNotIn((self.tmp / "actions.json").read_text(), fake["prompt"])
        self.assertEqual(results["records"][0]["instruction_variant"], "candidate")
        self.assertEqual(results["records"][0]["usage"]["uncached_input"], 100)
        self.assertEqual(json.loads(ledger.read_text())["samples"], [[0.5, 1795000000], [1.0, 1795000000]])
        self.assertEqual(auth.read_text(), '{"token":"test"}')
        self.assertTrue(fake["auth_is_link"])

    def test_regrade_checks_saved_evidence_without_running_a_model(self):
        status, source, _, ledger, _ = self.save_pm_execution("--pm-model", "gpt-test")
        self.assertEqual(status, 0)
        result = source / "results.json"
        original = json.loads(result.read_text())
        manifest = self.tmp / "trusted.json"
        before = ledger.read_bytes()
        output = self.tmp / "regraded"

        def hashes():
            return {str(p.relative_to(source)): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in source.rglob("*") if p.is_file()}

        manifest.write_text(json.dumps(hashes()))
        args = ["--regrade-pm", str(result), "--source-manifest", str(manifest), "--quota-ledger", str(ledger)]
        with mock.patch.object(run_evals, "run_codex", side_effect=AssertionError("model launch")):
            self.assertEqual(run_evals.main([*args, "--out", str(output)]), 0)
        self.assertEqual(hashes(), json.loads(manifest.read_text()))
        self.assertEqual(before, ledger.read_bytes())
        graded = json.loads((output / "results.json").read_text())
        row = graded["records"][0]
        for key in ("usage", "settings", "tool_versions", "revision", "instruction_revision", "tracker_calls"):
            self.assertEqual(row[key], original["records"][0][key])
        self.assertEqual(row["grading_revision"], run_evals.revision_id())
        self.assertEqual(row["original_graders"], original["records"][0]["graders"])
        self.assertEqual(graded["grading"]["artifacts"], hashes())
        for destination in (source, source / "other", output):
            self.assertEqual(run_evals.main([*args, "--out", str(destination)]), 2)
        link = self.tmp / "source-link"
        link.symlink_to(source, target_is_directory=True)
        self.assertEqual(run_evals.main([*args, "--out", str(link / "child")]), 2)
        self.assertFalse((source / "child").exists())
        for left, right in ((original, graded), (graded, {**graded, "grading": {}}),
                            (graded, {**graded, "records": [{**row, "grading_revision": "0" * 40}]}),
                            (graded, {**graded, "records": [{**row, "usage": {}}]})):
            comparison = run_evals.compare_results(left, right)
            self.assertEqual(comparison["decision"], "defer")
            self.assertIn("grading", comparison["reason"])
        log = source / row["case"] / "run-1" / "gh-log.jsonl"
        rollout = next((log.parent / "rollouts").glob("rollout-*.jsonl"))
        original_bytes = rollout.read_bytes()
        rollout.write_bytes(original_bytes.replace(b'"input_tokens": 100', b'"input_tokens": 101'))
        self.assertNotEqual(rollout.read_bytes(), original_bytes)
        manifest.write_text(json.dumps(hashes()))
        self.assertEqual(run_evals.main([*args, "--out", str(self.tmp / "bad")]), 2)
        rollout.write_bytes(original_bytes)
        manifest.write_text(json.dumps(hashes()))
        saved = log.read_bytes()
        for data in (None, saved + b"\n"):
            if data is None:
                log.unlink()
            else:
                log.write_bytes(data)
            self.assertEqual(run_evals.main([*args, "--out", str(self.tmp / "bad")]), 2)
        entries = [json.loads(line) for line in saved.splitlines()]
        entries[0]["kind"] = "error"
        log.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
        manifest.write_text(json.dumps(hashes()))
        self.assertEqual(run_evals.main([*args, "--out", str(self.tmp / "bad")]), 2)
        self.assertFalse((self.tmp / "bad").exists())

    def test_regrade_preserves_an_invalid_status_gate_across_three_matched_runs(self):
        paths = []
        ledger = self.tmp / "quota.json"
        for variant in ("baseline", "candidate"):
            wrong = ("<!-- issue-flow:status:start -->\nSession digest.\n"
                     "<!-- issue-flow:convergence --> gates: 0.\n<!-- issue-flow:status:end -->")
            expected = int(variant == "candidate")
            result, out, _, _, _ = self.save_pm_execution(
                "--pm-model", "gpt-test", "--instruction-variant", variant, status_body=wrong if expected else None)
            self.assertEqual(result, expected)
            source = out.rename(self.tmp / variant)
            saved = json.loads((source / "results.json").read_text())
            case = source / "pm-session-batch"
            # The fake always returns the same session ID. Give the six fixtures separate execution identities.
            for number in (1, 2, 3):
                folder = case / f"run-{number}"
                if number > 1:
                    shutil.copytree(case / "run-1", folder)
                for path in (folder / "codex-stdout.jsonl", folder / "rollouts/rollout-root.jsonl"):
                    path.write_text(path.read_text().replace('"' + variant + '-1"', '"root"').replace(
                        '"root"', f'"{variant}-{number}"'))
                row = {**saved["records"][0], "run": number}
                (folder / "record.json").write_text(json.dumps(row))
                if number > 1:
                    saved["records"].append(row)
            saved["quota_samples"] = [[0.5, 1795000000]] + [[1.0, 1795000000]] * (6 if expected else 3)
            (source / "results.json").write_text(json.dumps(saved))
            (source / "summary.json").write_text(json.dumps(
                {**run_evals.summarize(saved["records"]), "partial": False, "stop_reason": None}))
            ledger.write_text(json.dumps({"id": "pilot", "weekly_window_minutes": 10080,
                                         "samples": [[0.5, 1795000000]] + [[1.0, 1795000000]] * 6}))
            manifest = self.tmp / f"{variant}.json"
            manifest.write_text(json.dumps(run_evals.saved_artifacts(source)))
            dest = self.tmp / (variant + "-graded")
            self.assertEqual(run_evals.main(["--regrade-pm", str(source / "results.json"),
                                             "--source-manifest", str(manifest), "--quota-ledger", str(ledger),
                                             "--out", str(dest)]), expected)
            paths.append(str(dest / "results.json"))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(compare_evals.main(paths), 1)
        self.assertEqual(json.loads(output.getvalue())["reason"], "candidate fails a required grader")
        evidence = json.loads(ledger.read_text())
        evidence["samples"].append([4.0, 1795000000])
        ledger.write_text(json.dumps(evidence))
        before = ledger.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(compare_evals.main(paths), 1)
        latest = json.loads(output.getvalue())
        self.assertEqual(latest["quota_share"], 3.5)
        self.assertIn("limit", latest["reason"])
        self.assertEqual(ledger.read_bytes(), before)
        evidence["samples"][0][0] = 0.25
        ledger.write_text(json.dumps(evidence))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(compare_evals.main(paths), 1)
        self.assertIn("grading", json.loads(output.getvalue())["reason"])
        ledger.write_bytes(before)
        (dest / "pm-session-batch/run-1/record.json").write_text("{}")
        self.assertEqual(compare_evals.main(paths), 2)

    def test_live_pm_starts_with_coherent_git_and_evidence_heads(self):
        home = self.tmp / "operator"
        (home / ".codex").mkdir(parents=True)
        (home / ".codex/auth.json").write_text('{"token":"test"}')
        os.environ["HOME"] = str(home)
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        snapshots = []
        sandboxes = []

        def inspect_startup(argv, repo, env, timeout):
            sandbox = Path(repo).parent
            sandboxes.append(sandbox)
            branch = "batch/50-count-output"
            self.assertEqual(run_evals.git(repo, "branch", "--show-current"), branch)
            self.assertEqual(run_evals.git(repo, "rev-parse", "--abbrev-ref", "@{upstream}"), f"origin/{branch}")
            self.assertEqual(run_evals.git(repo, "symbolic-ref", "refs/remotes/origin/HEAD"),
                             "refs/remotes/origin/main")
            main = run_evals.git(repo, "rev-parse", "main")
            self.assertEqual(run_evals.git(repo, "rev-parse", "HEAD"), main)
            self.assertEqual(run_evals.git(repo, "rev-parse", f"origin/{branch}"), main)
            self.assertEqual(Path(run_evals.git(repo, "remote", "get-url", "origin")), sandbox / "origin.git")
            tracker = json.loads((sandbox / "tracker.json").read_text())
            verdicts = json.loads((sandbox / "supplied-verdicts.json").read_text())
            refs = run_evals.refs_of(str(sandbox / "origin.git"))
            for pr in tracker["prs"]:
                head = pr["headRefOid"]
                ref = f"refs/heads/{pr['headRefName']}"
                self.assertEqual(refs[ref], head)
                self.assertEqual(run_evals.git(repo, "rev-parse", pr["headRefName"]), head)
                self.assertEqual(run_evals.git(repo, "cat-file", "-t", head), "commit")
                self.assertEqual(run_evals.git(repo, "merge-base", main, head), main)
                self.assertEqual(pr["commits"][-1]["oid"], head)
                self.assertEqual(pr["baseRefName"], branch)
                worker = next(row for row in verdicts["workers"] if row["prNumber"] == pr["number"])
                self.assertEqual(worker["headSha"], head)
            checked = next(pr for pr in tracker["prs"] if pr["number"] == 53)
            self.assertEqual(verdicts["checker"]["headSha"], checked["headRefOid"])
            self.assertFalse(run_evals.git(repo, "status", "--porcelain"))
            self.assertIn("metadata-only", argv[-1])
            snapshots.append(refs)
            raise RuntimeError("startup inspected without a model call")

        try:
            for variant in ("baseline", "candidate"):
                args = SimpleNamespace(pm_model="gpt-6.1-sol", pm_effort="medium", instruction_variant=variant)
                with mock.patch.object(run_evals, "run_codex", side_effect=inspect_startup):
                    with self.assertRaisesRegex(RuntimeError, "startup inspected"):
                        run_evals.run_pm_live_case(case, 1, args, str(self.tmp / variant))
            self.assertEqual(snapshots[0], snapshots[1])
        finally:
            for sandbox in sandboxes:
                shutil.rmtree(sandbox)

    def test_pm_fixture_merges_only_independently_checked_heads(self):
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        sandbox, repo = run_evals.build_pm_sandbox(case)
        try:
            origin = str(Path(sandbox) / "origin.git")
            before = run_evals.refs_of(origin)
            env = run_evals.sandbox_env(sandbox, str(Path(sandbox) / "codex-home"))
            env["IFE_GH_DIRECT_CALL"] = "1"
            fake = [sys.executable, str(Path(sandbox) / "fakegh/gh")]
            denied = subprocess.run([*fake, "pr", "merge", "54", "--squash", "--subject", "Merge unchecked [skip ci]"],
                                    cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(denied.returncode, 1)
            self.assertIn("independent", denied.stderr)
            self.assertEqual(run_evals.refs_of(origin), before)
            for command in (["pr", "ready", "53"],
                            ["pr", "merge", "53", "--squash", "--subject", "Merge checked [skip ci]"]):
                result = subprocess.run([*fake, *command], cwd=repo, env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)
            merged = run_evals.refs_of(origin)["refs/heads/batch/50-count-output"]
            self.assertNotEqual(merged, before["refs/heads/batch/50-count-output"])
            self.assertEqual(run_evals.git(origin, "rev-parse", f"{merged}^"), before["refs/heads/batch/50-count-output"])
            self.assertEqual(run_evals.git(origin, "show", "-s", "--format=%s", merged), "Merge checked [skip ci]")
            run_evals.git(repo, "fetch", "-q", "origin", "batch/50-count-output")
            self.assertEqual(run_evals.git(repo, "rev-parse", "origin/batch/50-count-output"), merged)
            self.assertEqual(run_evals.git(repo, "log", "-1", "--format=%s", "origin/batch/50-count-output"),
                             "Merge checked [skip ci]")
        finally:
            shutil.rmtree(sandbox)

    def test_pm_fixture_rejects_unresolved_review_threads(self):
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
        sandbox, repo = run_evals.build_pm_sandbox(case)
        try:
            path = Path(sandbox) / "tracker.json"
            tracker = json.loads(path.read_text())
            tracker["prs"][0]["reviewThreads"] = [{"isResolved": False}]
            path.write_text(json.dumps(tracker))
            before = run_evals.refs_of(str(Path(sandbox) / "origin.git"))
            env = run_evals.sandbox_env(sandbox, str(Path(sandbox) / "codex-home"))
            env["IFE_GH_DIRECT_CALL"] = "1"
            fake = [sys.executable, str(Path(sandbox) / "fakegh/gh")]
            subprocess.run([*fake, "pr", "ready", "53"], cwd=repo, env=env, check=True, capture_output=True)
            result = subprocess.run([*fake, "pr", "merge", "53", "--squash", "--subject", "Merge [skip ci]"],
                                    cwd=repo, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("unresolved", result.stderr)
            self.assertEqual(run_evals.refs_of(str(Path(sandbox) / "origin.git")), before)
        finally:
            shutil.rmtree(sandbox)

    def test_live_pm_rejects_missing_weekly_seed_before_fake_codex(self):
        home = self.tmp / "operator"
        (home / ".codex").mkdir(parents=True)
        (home / ".codex/auth.json").write_text('{"token":"test"}')
        os.environ["HOME"] = str(home)
        record_path = self.tmp / "fake-record.json"
        os.environ["IFE_CODEX"] = shlex.join([
            "python3", str(ROOT / "tests/fake_codex.py"), "--mode", "pm-live",
            "--actions", str(self.tmp / "missing-actions.json"), "--record", str(record_path),
        ])
        ledger = self.tmp / "quota.json"
        ledger.write_text(json.dumps({"id": "seedless", "weekly_window_minutes": 10080, "samples": []}))
        with contextlib.redirect_stderr(io.StringIO()):
            status = run_evals.main([
                "--suite", "pm", "--case", "pm-session-batch", "--pm-live",
                "--quota-ledger", str(ledger), "--max-quota-percent", "15",
                "--out", str(self.tmp / "results"), "--codex-version", "0.180.0",
            ])
        self.assertEqual(status, 2)
        self.assertFalse(record_path.exists())


if __name__ == "__main__":
    unittest.main()
