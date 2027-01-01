import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


class DocumentedDefectRuleTest(unittest.TestCase):
    def test_worker_quotes_documented_behavior_before_editing(self):
        text = (ROOT / "agents" / "issue-worker.md").read_text()

        self.assertIn("documented behavior", text)
        self.assertIn("relevant sentence", text)
        self.assertIn("before you edit code", text)
        self.assertIn("explicitly requests a change", text)


class TestEditGateTest(unittest.TestCase):
    def test_checker_names_test_edits_and_required_criterion(self):
        text = (ROOT / "agents" / "criteria-checker.md").read_text()

        self.assertIn("deletes, skips or weakens", text)
        self.assertIn("Name the criterion that requires each edit", text)
        self.assertIn("unmet criterion", text)
        self.assertIn("exact command or tool call in `evidence`", text)

    def test_pm_applies_test_edit_rule_at_both_gates_and_each_recheck(self):
        text = (ROOT / "skills" / "issue-flow" / "references" / "issue-worker.md").read_text()

        self.assertIn("standalone gate", text)
        self.assertIn("each re-check", text)
        self.assertIn("no criterion requires it", text)


class PermissionRefusalRuleTest(unittest.TestCase):
    def test_worker_reports_exact_refused_call_without_rework(self):
        text = (ROOT / "agents" / "issue-worker.md").read_text()

        self.assertIn("exact command or tool call", text)
        self.assertIn("permission refusal alone", text)
        self.assertIn("exact call in `blocker`", text)
        self.assertIn("does not cause rework", " ".join(text.split()))

    def test_pm_holds_permission_only_check_without_changing_counts(self):
        text = (ROOT / "skills" / "issue-flow" / "SKILL.md").read_text()

        self.assertIn("Only a permission refusal makes a criterion `unclear`", text)
        self.assertIn("wait for the permission change", text.lower())
        self.assertIn("do not count the refusal as rework", " ".join(text.lower().split()))

    def test_deploy_refusal_keeps_deploying_status(self):
        text = (ROOT / "skills" / "issue-flow" / "references" / "deploy.md").read_text()

        self.assertIn("permission refusal", text)
        self.assertIn("keep `status:deploying`", text)
        self.assertIn("run the verifier again after the permission change", text)

    def test_deployment_and_review_roles_name_refused_calls(self):
        deploy = (ROOT / "agents" / "deploy-verifier.md").read_text()
        review = (ROOT / "agents" / "review-scribe.md").read_text()

        self.assertIn("exact command or tool call", deploy)
        self.assertIn("exact command or tool call", review)


if __name__ == "__main__":
    unittest.main()
