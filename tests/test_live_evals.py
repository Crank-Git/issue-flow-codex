"""Check instruction overlays and the offline PM live-eval harness."""

import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import run_evals  # noqa: E402


class InstructionOverlayTests(unittest.TestCase):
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

    def test_live_pm_uses_fake_codex_and_keeps_expected_actions_private(self):
        home = self.tmp / "operator"
        (home / ".codex").mkdir(parents=True)
        auth = home / ".codex/auth.json"
        auth.write_text('{"token":"test"}')
        os.environ["HOME"] = str(home)
        actions = self.tmp / "actions.json"
        case = run_evals.load_cases(str(ROOT / "evals"), "pm", "pm-session-batch")[0]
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
        ])
        fake = json.loads(record_path.read_text())
        results = json.loads((out / "results.json").read_text())
        self.assertEqual(status, 0)
        self.assertIn("--effort", fake["argv"])
        self.assertIn("gpt-6.1-sol", fake["argv"])
        self.assertIn("--no-subagents", fake["argv"])
        self.assertIn("multi_agent_v2 = false", fake["config"])
        self.assertIn("enabled = false", fake["config"])
        self.assertNotIn("expected_plans", fake["prompt"])
        self.assertNotIn(json.dumps(case["actions"]), fake["prompt"])
        self.assertEqual(results["records"][0]["instruction_variant"], "candidate")
        self.assertEqual(results["records"][0]["usage"]["uncached_input"], 100)
        self.assertEqual(json.loads(ledger.read_text())["samples"], [[0.5, 1795000000], [1.0, 1795000000]])
        self.assertEqual(auth.read_text(), '{"token":"test"}')
        self.assertTrue(fake["auth_is_link"])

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
