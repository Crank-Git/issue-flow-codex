"""Checks for the offline worker instruction candidate."""

import re
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
CANDIDATE = ROOT / "evals" / "candidates" / "190-worker"
sys.path.insert(0, str(ROOT / "scripts"))
import build_roles


class WorkerCandidateTest(unittest.TestCase):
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
        for phrase in ("GitHub", "Gitea", "trusted", "body-file", "draft", "[skip ci]",
                       "branch", "full forge reference", "author"):
            self.assertIn(phrase.lower(), forge.lower())


if __name__ == "__main__":
    unittest.main()
