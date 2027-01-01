"""Checks for the offline PM instruction candidate."""

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
CANDIDATE = ROOT / "evals" / "candidates" / "189-pm"


class PmCandidateTest(unittest.TestCase):
    def routine(self):
        return (CANDIDATE / "SKILL.md").read_text()

    def test_routine_instructions_fit_the_pm_limit(self):
        routine = CANDIDATE / "SKILL.md"
        self.assertLessEqual(len(routine.read_bytes()), 95_000)

    def test_candidate_links_resolve(self):
        for page in CANDIDATE.glob("*.md"):
            for link, anchor in re.findall(r"\[[^]]+\]\(([^)#]+\.md)(?:#([^)]+))?\)", page.read_text()):
                target = page.parent / link
                self.assertTrue(target.is_file(), link)
                if anchor:
                    headings = {
                        re.sub(r"[^a-z0-9 -]", "", line.lstrip("# ").lower()).replace(" ", "-")
                        for line in target.read_text().splitlines() if line.startswith("#")
                    }
                    self.assertIn(anchor, headings, f"{page.name}: {link}#{anchor}")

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
        self.assertIn("Reuse each live worker", routine)

    def test_revert_condition_links_to_its_procedure(self):
        routine = self.routine()
        self.assertIn("For a revert, follow the [revert procedure](revert.md)", routine)

    def test_preflight_stops_when_any_mandatory_check_fails(self):
        routine = self.routine()
        for phrase in (
            "issue-flow preflight: ran",
            "agent_type: issue_worker",
            "setup_project.py check",
            "git update-ref refs/issue-flow/probe HEAD",
            "git update-ref -d refs/issue-flow/probe",
            "Stop at the first failed check",
        ):
            self.assertIn(phrase, routine)
        checks = [routine.index(phrase) for phrase in (
            "issue-flow preflight: ran",
            "agent_type: issue_worker",
            "setup_project.py check",
            "git update-ref refs/issue-flow/probe HEAD",
            "git update-ref -d refs/issue-flow/probe",
        )]
        self.assertEqual(checks, sorted(checks))

    def test_claim_and_launch_repeat_the_acceptance_check(self):
        routine = self.routine()
        self.assertIn("compare-and-set", routine)
        self.assertIn("Immediately before claiming", routine)
        self.assertRegex(routine, r"immediately before\s+launch")
        self.assertIn("accepted: false", routine)

    def test_multi_member_launch_requires_a_resolved_cross_check_url(self):
        routine = self.routine()
        self.assertIn("crossCheck", routine)
        self.assertIn("URL", routine)
        self.assertIn("members > 1", routine)
        self.assertIn("status:in-progress", routine)

    def test_worker_launch_uses_the_created_worktree_path(self):
        routine = self.routine()
        self.assertIn("worktree.py create", routine)
        self.assertIn("path printed by the command", routine)
        self.assertIn('fork_turns: "none"', routine)

    def test_worker_brief_contains_each_required_field(self):
        routine = self.routine()
        for field in (
            "issue", "branch", "worktree", "base", "ci", "batch", "members",
            "crossCheck", "remote", "forge", "plan", "conventions", "practices",
            "steRule", "qualityRule", "pluginRoot", "escalation",
        ):
            self.assertIn(field, routine)

    def test_sub_merges_skip_ci_and_batch_ci_tracks_the_current_sha(self):
        routine = self.routine()
        self.assertIn("draft", routine)
        self.assertIn("[skip ci]", routine)
        self.assertIn("exact head SHA", routine)
        self.assertIn("while members remain in flight", routine)
        self.assertIn("After the last member sub-merges", routine)

    def test_authority_gate_requires_human_approval_when_configured(self):
        routine = self.routine()
        self.assertIn("prAuthority", routine)
        self.assertRegex(routine, r"(?m)^4\. Apply `prAuthority`")
        self.assertRegex(routine, r"human approving\s+review")
        self.assertRegex(routine, r"Only `autonomous` permits the PM\s+to merge")

    def test_batch_ci_failure_returns_to_a_fix_worker(self):
        routine = self.routine()
        self.assertIn("CI failure", routine)
        self.assertIn("fix worker", routine)
        self.assertIn("new exact head SHA", routine)

    def test_per_issue_and_hotfix_runs_keep_the_provider_gate(self):
        routine = self.routine()
        self.assertIn("prGranularity: per-issue", routine)
        self.assertIn("type:hotfix", routine)
        self.assertIn("ci: run", routine)
        self.assertIn("batch-PR authority", routine)

    def test_semantic_integration_conflict_parks_both_issues(self):
        routine = self.routine()
        self.assertIn("mechanical conflict", routine)
        self.assertIn("semantic conflict", routine)
        self.assertIn("status:needs-feedback", routine)

    def test_checkpoint_and_escalation_chains_have_fixed_limits(self):
        routine = self.routine()
        self.assertIn("worker_<n>_c1", routine)
        self.assertIn("worker_<n>_c2", routine)
        self.assertIn("worker_<n>_e1", routine)
        self.assertIn("no second escalation", routine)

    def test_run_budget_drains_live_workers_before_stop(self):
        routine = self.routine()
        self.assertIn("runBudgetPercent", routine)
        self.assertIn("launch no new work", routine)
        self.assertRegex(routine, r"Gate each\s+live worker")

    def test_run_length_drains_live_workers_before_stopping(self):
        routine = self.routine()
        self.assertIn("Keep live workers running after a limit", routine)
        self.assertIn("Gate each result before stopping", routine)

    def test_worker_concurrency_and_codex_thread_slots_are_separate(self):
        routine = self.routine()
        self.assertRegex(routine, r"`concurrency` limits worker\s+issues")
        self.assertIn("Codex thread cap includes the PM thread", routine)
        self.assertNotIn("Count the PM thread in the cap", routine)

    def test_candidate_keeps_the_full_pm_instructions_as_default(self):
        self.assertIn("remain the default", self.routine())
