"""Checks for the offline PM instruction candidate."""

import re
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
CANDIDATE = ROOT / "evals" / "candidates" / "189-pm"


class PmCandidateTest(unittest.TestCase):
    def routine(self):
        return (CANDIDATE / "SKILL.md").read_text()

    def assert_pm_limit(self, routine):
        pages = {routine}
        for link in re.findall(r'<!-- always-read --> \[[^]]+\]\(([^)]+)\)', routine.read_text()):
            pages.add((routine.parent / link).resolve())
        self.assertGreater(len(pages), 1)
        self.assertLessEqual(sum(len(page.read_bytes()) for page in pages), 95_000)

    def test_routine_instructions_fit_the_pm_limit(self):
        self.assert_pm_limit(CANDIDATE / "SKILL.md")

    def test_oversized_always_read_reference_exceeds_the_pm_limit(self):
        links = re.findall(r'<!-- always-read --> \[[^]]+\]\(([^)]+)\)', self.routine())
        self.assertTrue(links)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            routine = self.routine()
            for index, link in enumerate(links):
                page = root / f"reference_{index}.md"
                page.write_bytes((CANDIDATE / link).read_bytes())
                routine = routine.replace(f"]({link})", f"]({page.name})")
            (root / "SKILL.md").write_text(routine)
            self.assert_pm_limit(root / "SKILL.md")
            page.write_bytes(b"x" * 95_001)
            with self.assertRaises(AssertionError):
                self.assert_pm_limit(root / "SKILL.md")

    def test_deployment_condition_preserves_the_complete_existing_procedure(self):
        routine = self.routine()
        match = re.search(r'If Phase 0 found a deploy target[^\n]*\[deployment procedure\]\(([^)]+)\)', routine)
        self.assertIsNotNone(match)
        procedure = (CANDIDATE / match.group(1)).read_text()
        baseline = (ROOT / "skills/issue-flow/SKILL.md").read_text()
        expected = baseline.split("## Stage D — Monitor deployment (post-merge)\n", 1)[1].split("## Stage E", 1)[0]
        expected = expected.replace("(references/deploy.md)", "(../../../skills/issue-flow/references/deploy.md)")
        expected = expected.replace("(references/labels.md)", "(../../../skills/issue-flow/references/labels.md)")
        expected = expected.replace("C2 step 5's head check", "the post-merge head check")
        self.assertTrue(expected.strip() in procedure, "The deployment procedure loses an existing gate.")

    def test_status_and_convergence_keep_the_existing_complete_contract(self):
        baseline = (ROOT / "skills/issue-flow/SKILL.md").read_text()
        for start, end in (("### Status reporting", "### Compatibility"), ("### Convergence check", "### Stop")):
            section = baseline[baseline.index(start):baseline.index(end, baseline.index(start))]
            self.assertTrue(section.strip() in self.routine(), f"The candidate loses {start}.")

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
        baseline = (ROOT / "skills/issue-flow/SKILL.md").read_text()
        expected = baseline.split("### Stop\n", 1)[1].split("\n---\n", 1)[0]
        stop = routine.split("## Stop\n", 1)[1].split("\n## Candidate rules", 1)[0]
        self.assertIn(expected.strip(), stop)

    def test_stop_drains_only_permitted_work_and_keeps_the_status_record(self):
        stop = self.routine().split("## Stop\n", 1)[1].split("\n## Candidate rules", 1)[0]
        stop = " ".join(stop.split())
        budget = stop.split("**Run budget.**", 1)[1]
        self.assertRegex(budget, r"denies each new `issue_worker`\s+and `explorer` spawn")
        self.assertRegex(budget, r"launch no new work.*Gate each live worker")
        self.assertRegex(budget, r"still allows `criteria_checker`, `ci_watcher`\s+and `deploy_verifier`")
        self.assertRegex(stop, r"final digest on both channels \(terminal and status issue\)")

    def test_stop_cleanup_keeps_parked_trees_and_prunes_only_safe_trees(self):
        stop = self.routine().split("## Stop\n", 1)[1].split("\n## Candidate rules", 1)[0]
        stop = " ".join(stop.split())
        self.assertIn("worktree.py remove` any tree on a merged or abandoned `issue/*` branch", stop)
        self.assertIn("git worktree prune", stop)
        self.assertRegex(stop, r"A parked standalone tree.*leave it, and list it in the final digest")

    def test_worker_concurrency_and_codex_thread_slots_are_separate(self):
        routine = self.routine()
        self.assertRegex(routine, r"`concurrency` limits worker\s+issues")
        self.assertIn("Codex thread cap includes the PM thread", routine)
        self.assertNotIn("Count the PM thread in the cap", routine)

    def test_candidate_keeps_the_full_pm_instructions_as_default(self):
        self.assertIn("remain the default", self.routine())
