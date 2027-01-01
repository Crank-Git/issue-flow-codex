"""Checks for the offline worker instruction candidate."""

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
CANDIDATE = ROOT / "evals" / "candidates" / "190-worker"
sys.path.insert(0, str(ROOT / "scripts"))
import build_roles


class WorkerCandidateTest(unittest.TestCase):
    fake_cli = """
import json
import pathlib
import sys

tool, *args = sys.argv[1:]
result = {"tool": tool, "args": args}
if tool == "gh" and args[:2] == ["pr", "create"]:
    result.update({
        "draft": "--draft" in args,
        "base": args[args.index("--base") + 1],
        "head": args[args.index("--head") + 1],
        "title": args[args.index("--title") + 1],
        "body": pathlib.Path(args[args.index("--body-file") + 1]).read_text(),
    })
elif tool == "gh" and args[:2] == ["pr", "list"]:
    result["head"] = args[args.index("--head") + 1]
    result["state"] = args[args.index("--state") + 1]
elif tool == "tea" and args[:1] == ["api"] and "--data" in args:
    result["payload"] = json.loads(pathlib.Path(args[args.index("--data") + 1][1:]).read_text())
elif tool == "tea" and args[:1] == ["api"]:
    result["route"] = args[1]
    result["prs"] = [{"number": 209, "head": {"ref": "issue/190-worker-candidate"},
                      "base": {"ref": "epic/185-context-fixes"}}]
print(json.dumps(result))
"""

    def run_fake_cli(self, tool, args):
        result = subprocess.run(
            [sys.executable, "-c", self.fake_cli, tool, *args],
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, "GH_NO_UPDATE_NOTIFIER": "1"},
        )
        return json.loads(result.stdout)

    def documented_command(self, prefix, replacements, pipeline=False):
        forge = (CANDIDATE / "forge-worker.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```bash\n(.*?)```", forge, re.S)
        line = next(line for block in blocks for line in block.splitlines()
                    if line.lstrip().startswith(prefix))
        command = line.split(" | ", 1)[1] if pipeline else line.split(" | ", 1)[0]
        args = shlex.split(command)
        for key, value in replacements.items():
            args = [arg.replace(key, value) for arg in args]
        return args[1:]

    def assert_reference_limits(self, root):
        self.assertLessEqual((root / "forge-worker.md").stat().st_size, 12_000)
        self.assertLessEqual((root / "ste-card.md").stat().st_size, 2_500)

    def assert_role_links(self, role_dir):
        roles = list(role_dir.glob("issue-worker*.toml"))
        self.assertTrue(roles)
        for role in roles:
            body = role.read_text(encoding="utf-8")
            links = re.findall(r"\[[^]]+\]\(([^)#]+\.md)(?:#[^)]+)?\)", body)
            self.assertTrue(links)
            for link in links:
                self.assertTrue((role.parent / link).resolve().is_file(), f"{role.name}: {link}")

    def test_worker_references_fit_their_byte_limits(self):
        self.assert_reference_limits(CANDIDATE)

    def test_oversized_worker_references_fail_the_limit_check(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "forge-worker.md").write_bytes(b"x" * 12_001)
            (root / "ste-card.md").write_bytes(b"x" * 2_500)
            with self.assertRaises(AssertionError):
                self.assert_reference_limits(root)
            (root / "forge-worker.md").write_bytes(b"x" * 12_000)
            (root / "ste-card.md").write_bytes(b"x" * 2_501)
            with self.assertRaises(AssertionError):
                self.assert_reference_limits(root)

    def test_worker_role_links_resolve_from_the_candidate_role_directory(self):
        self.assert_role_links(CANDIDATE / "roles")

    def test_broken_worker_role_link_fails_resolution(self):
        with tempfile.TemporaryDirectory() as directory:
            role_dir = Path(directory)
            role = role_dir / "issue-worker.toml"
            role.write_text("[broken](missing-reference.md)\n", encoding="utf-8")
            with self.assertRaises(AssertionError):
                self.assert_role_links(role_dir)

    def test_both_generated_worker_roles_use_the_same_candidate_instructions(self):
        source = (CANDIDATE / "issue-worker.md").read_text(encoding="utf-8")
        role_dir = CANDIDATE / "roles"
        normal = (role_dir / "issue-worker.toml").read_text(encoding="utf-8")
        escalated = (role_dir / "issue-worker-escalated.toml").read_text(encoding="utf-8")
        self.assertEqual(normal, build_roles.render(source))
        self.assertEqual(escalated, build_roles.render(source, escalated=True))
        self.assertIn("forge-worker.md", normal)
        self.assertIn("forge-worker.md", escalated)

    def test_candidate_brief_keeps_the_same_fields_for_both_worker_roles(self):
        full_brief = (CANDIDATE / "brief.md").read_text(encoding="utf-8")
        brief = full_brief.split("```text", 1)[1].split("```", 1)[0]
        fields = re.findall(r"^([A-Za-z][A-Za-z0-9]*):", brief, re.M)
        self.assertEqual(fields, [
            "issue", "branch", "worktree", "base", "ci", "batch", "members",
            "crossCheck", "remote", "forge", "plan", "conventions", "practices",
            "steRule", "qualityRule", "pluginRoot",
        ])
        self.assertIn("Only the escalation role receives escalation details", full_brief)
        self.assertIn("escalation: <trigger, reason and checker evidence", full_brief)

    def test_candidate_uses_short_references_and_keeps_full_fallbacks(self):
        source = (CANDIDATE / "issue-worker.md").read_text(encoding="utf-8")
        self.assertIn("forge-worker.md", source)
        self.assertIn("ste-card.md", source)
        self.assertIn("references/forge.md", source)
        self.assertIn("references/ste.md", source)
        self.assertIn("take precedence", source)
        self.assertIn("full applicable STE standard", source)

    def test_candidate_keeps_worker_limits_and_gates(self):
        source = (CANDIDATE / "issue-worker.md").read_text(encoding="utf-8")
        for phrase in (
            "## Escalation", "## Acceptance criteria are your definition of done",
            "## Worktree boundary", "## The batch findings log", "## First action",
            "## Runbook", "## Turn budget", "## Return contract", "thread slot",
            "crossCheck", "filing", "pre-patch",
        ):
            self.assertIn(phrase, source)

    def test_short_forge_reference_covers_both_forges_and_worker_gates(self):
        forge = (CANDIDATE / "forge-worker.md").read_text(encoding="utf-8")
        for phrase in ("GitHub", "Gitea", "trusted", "body-file", "--rawfile", "draft", "[skip ci]",
                       "--base", "--head", "branch", "full forge reference", "author"):
            self.assertIn(phrase.lower(), forge.lower())

    def test_fake_github_cli_receives_the_draft_head_base_and_body(self):
        with tempfile.TemporaryDirectory() as directory:
            body_path = Path(directory) / "body.md"
            body_path.write_text("Issue #190 body.\n", encoding="utf-8")
            result = self.run_fake_cli("gh", self.documented_command("gh pr create", {
                "<base>": "epic/185-context-fixes",
                "<branch>": "issue/190-worker-candidate",
                "<title>": "Worker candidate",
                "<path>": str(body_path),
            }))
            lookup = self.run_fake_cli("gh", self.documented_command("gh pr list", {
                "<n>": "190", "<slug>": "worker-candidate",
            }))
        self.assertTrue(result["draft"])
        self.assertEqual(result["base"], "epic/185-context-fixes")
        self.assertEqual(result["head"], "issue/190-worker-candidate")
        self.assertEqual(result["body"], "Issue #190 body.\n")
        self.assertEqual(lookup["head"], "issue/190-worker-candidate")
        self.assertEqual(lookup["state"], "open")

    def test_fake_gitea_cli_receives_the_wip_draft_payload_and_finds_its_branch(self):
        with tempfile.TemporaryDirectory() as directory:
            body_path = Path(directory) / "body.md"
            body_path.write_text("Issue #190 body.\n", encoding="utf-8")
            payload_path = Path(directory) / "pr.json"
            payload_path.write_text(json.dumps({
                "title": "WIP: Worker candidate",
                "head": "issue/190-worker-candidate",
                "base": "epic/185-context-fixes",
                "body": body_path.read_text(encoding="utf-8"),
            }), encoding="utf-8")
            created = self.run_fake_cli("tea", self.documented_command("tea api -X POST", {
                "{owner}": "example", "{repo}": "repo", "<json>": str(payload_path),
            }))
            listed = self.run_fake_cli("tea", self.documented_command("tea api '", {
                "{owner}": "example", "{repo}": "repo",
            }))
            lookup = subprocess.run(
                ["jq", *self.documented_command("tea api '", {
                    "<n>": "190", "<slug>": "worker-candidate",
                }, pipeline=True)],
                input=json.dumps(listed["prs"]),
                check=True,
                capture_output=True,
                text=True,
            )
        self.assertEqual(created["payload"], {
            "title": "WIP: Worker candidate",
            "head": "issue/190-worker-candidate",
            "base": "epic/185-context-fixes",
            "body": "Issue #190 body.\n",
        })
        self.assertEqual(listed["route"], "/repos/example/repo/pulls?state=open&limit=50&page=1")
        self.assertEqual(listed["prs"][0]["head"]["ref"], "issue/190-worker-candidate")
        self.assertEqual(listed["prs"][0]["base"]["ref"], "epic/185-context-fixes")
        self.assertEqual(lookup.stdout.splitlines(), ["1", "209"])

    def test_missing_forge_operation_uses_the_full_reference(self):
        instructions = (CANDIDATE / "issue-worker.md").read_text(encoding="utf-8")
        short = (CANDIDATE / "forge-worker.md").read_text(encoding="utf-8")
        match = re.search(r"\[full forge reference\]\(([^)]+)\)", instructions)
        self.assertIsNotNone(match)
        fallback = (CANDIDATE / "roles" / match.group(1)).resolve()
        full = fallback.read_text(encoding="utf-8")
        operation = "forge.pr.thread.resolve"
        self.assertRegex(instructions, r"If the lookup lacks an\s+operation, stop that action")
        self.assertNotIn(operation, short)
        self.assertIn(operation, full)
        self.assertTrue(fallback.is_file())


if __name__ == "__main__":
    unittest.main()
