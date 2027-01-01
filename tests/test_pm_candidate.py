"""Checks for the offline PM instruction candidate."""

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
CANDIDATE = ROOT / "evals" / "candidates" / "189-pm"


class PmCandidateTest(unittest.TestCase):
    def test_routine_instructions_fit_the_pm_limit(self):
        routine = CANDIDATE / "SKILL.md"
        self.assertLessEqual(len(routine.read_bytes()), 95_000)

    def test_candidate_links_resolve(self):
        for page in CANDIDATE.glob("*.md"):
            for link in re.findall(r"\[[^]]+\]\(([^)]+\.md)(?:#[^)]+)?\)", page.read_text()):
                self.assertTrue((page.parent / link).is_file(), f"{page.name}: {link}")

    def test_one_batch_run_preserves_saved_run_length_and_next_action(self):
        routine = (CANDIDATE / "SKILL.md").read_text()
        for phrase in ("runLength", "without a new question", "next action", "list_agents"):
            self.assertIn(phrase, routine)
        self.assertIn("Honor an explicit length or saved profile", routine)

    def test_compaction_recovery_reconciles_live_work(self):
        routine = (CANDIDATE / "SKILL.md").read_text()
        self.assertIn("After a compaction", routine)
        self.assertIn("tracker", routine)
        self.assertIn("list_agents", routine)
        self.assertIn("one worker", routine)

    def test_revert_condition_links_to_its_procedure(self):
        routine = (CANDIDATE / "SKILL.md").read_text()
        self.assertRegex(routine, r"[Rr]evert[^\n]*\[.*\]\(revert\.md\)")
