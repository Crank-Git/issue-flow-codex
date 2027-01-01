"""Tests for the ported text of the issue-flow skill.

Each check reads one section, not the whole file. Later issues port the other
sections, so a whole-file check would fail on text that is not yet ported.
"""

import re
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent / "skills" / "issue-flow"


def section(path, start, end):
    """Return the text from the line that starts with `start` up to the line that starts with `end`."""
    lines = (SKILL_DIR / path).read_text().splitlines()
    first = next(i for i, line in enumerate(lines) if line.startswith(start))
    last = next(i for i, line in enumerate(lines) if i > first and line.startswith(end))
    return "\n".join(lines[first:last])


def stage_b():
    return section("SKILL.md", "## Stage B", "## Stage C")


def verdict_section():
    return section("SKILL.md", "### Reading a worker verdict", "### C1")


def invariants():
    return " ".join(section("SKILL.md", "## Core invariants", "# Phase 0").split())


def cross_check_step():
    text = (SKILL_DIR / "SKILL.md").read_text()
    start = text.index("call `spawn_agent` once with")
    return " ".join(text[start:start + 800].split())


def worker_reference():
    return section("references/issue-worker.md", "# Working with issue-workers", "## Rework")


def parallelism_rules():
    return section("references/parallelism.md", "# Parallelism", "## Multiple issues")


class PlannerHandoffTextTest(unittest.TestCase):
    def test_planner_checklist_names_codex_scaffold_paths(self):
        planner = Path(__file__).resolve().parent.parent / "skills" / "project-planner" / "SKILL.md"
        text = planner.read_text()
        checklist = text.split("## Output checklist", 1)[1]

        for path in ("AGENTS.md", "docs/rules/", ".agents/skills/", ".codex/"):
            with self.subTest(path=path):
                self.assertTrue(path in checklist, f"output checklist omits {path}")
        claude_item = re.search(r"(?m)^- \[ \].*(?:CLAUDE\.md|`?\.claude/)", checklist)
        self.assertIsNone(claude_item, "output checklist has a Claude-only scaffold item")
        phase_three = text.split("## Phase 3", 1)[1].split("## Phase 4", 1)[0]
        self.assertIn("AGENTS.md", phase_three)
        self.assertIn(".codex/config.toml", phase_three)
        self.assertNotIn("permissions.allow", phase_three)

    def test_unattended_loop_stops_at_review_and_recovers_human_merges(self):
        text = (SKILL_DIR / "SKILL.md").read_text()
        unattended = section("SKILL.md", "# Unattended run", "# Phase 0")
        self.assertIn("No line or `STOP`: make no tracker or branch change", unattended)
        self.assertIn("Leave every PR into dev or live open for review", unattended)
        self.assertIn("complete the remaining steps for a human merge once", unattended)
        self.assertIn("finish its remaining tracker and run-count steps once", text)

    def test_batch_gate_proposes_checks_for_repeated_rework_defects(self):
        gate = section("SKILL.md", "### C2 — Batch gate", "**Promotion to live**")
        self.assertIn("the ten batches that closed before it", gate)
        self.assertIn("quote both comments", gate)
        self.assertIn("Do not add the check before approval", gate)
        self.assertIn("default rules", gate)
        self.assertIn("eleventh earlier batch does not qualify", gate)

    def test_deploy_failure_offers_hotfix_and_gated_revert(self):
        deploy = section("SKILL.md", "### Deploy failed", "## Stage E")
        self.assertIn("prepare a revert pull request", deploy)
        self.assertIn("conflict", deploy)
        self.assertIn("explicit choice", deploy)
        self.assertIn("status:deploy-failed", deploy)

    def test_revert_steps_preserve_the_deployment_failure_signal(self):
        text = (SKILL_DIR / "references" / "deploy.md").read_text()
        revert = text.split("## Revert a merge that broke a deploy", 1)[1].split(
            "## Starting a deploy", 1)[0]
        self.assertIn("git -C <worktree-path> revert -m 1", revert)
        self.assertIn("For a squash merge, run", revert)
        self.assertIn("worktree.py remove", revert)
        self.assertIn("revert --abort", revert)
        self.assertIn("If the revert conflicts", revert)
        self.assertIn("If the cause is external", revert)
        self.assertIn("`status:deploy-failed` on the tracking issue", revert)
        self.assertIn("deployment passes verification", revert)

    def test_records_defect_rework_without_recording_conflicts_or_refusals(self):
        rework = section("SKILL.md", "  **Anything that goes back to the worker**",
                         "  **Escalation.**")
        self.assertIn("rework: #<n>, <defect type>", rework)
        self.assertIn("Do not record a conflict as rework", rework)
        self.assertIn("Do not record a permission refusal as rework", rework)

    def test_unattended_profile_uses_committed_config_and_valid_run_length(self):
        text = (SKILL_DIR / "references" / "session-config.md").read_text()
        profile = text.split("## unattended runs", 1)[1].split("## deploy", 1)[0]
        self.assertIn("committed `.issue-flow.json`", profile)
        self.assertIn("approvedBy` must contain a nonblank login", profile)
        self.assertIn("positive integer `value`", profile)
        self.assertIn("never prompts or changes configuration", profile)

    def test_worker_brief_passes_project_rule_paths(self):
        root = Path(__file__).resolve().parent.parent
        text = "\n".join(path.read_text() for path in (
            root / "skills/issue-flow/SKILL.md",
            root / "skills/issue-flow/references/issue-worker.md",
        ))

        self.assertTrue("absolute path `<project>/docs/rules/ste.md`" in text,
                        "brief omits the project STE path")
        self.assertTrue("<pluginRoot>/references/ste.md" in text,
                        "brief omits the plugin STE fallback")
        self.assertTrue("absolute path `<project>/docs/rules/quality.md`" in text,
                        "brief omits the project quality path")
        self.assertTrue("Omit `qualityRule` otherwise" in text,
                        "brief does not omit qualityRule when the file is absent")
        claude_rule = re.search(r"<project>/\.claude/rules/ste\.md", text)
        self.assertIsNone(claude_rule, "brief points to the Claude-only STE path")


class ProjectInheritScaffoldTextTest(unittest.TestCase):
    def test_inherit_offers_the_codex_scaffold_with_optional_dual_harness(self):
        path = Path(__file__).resolve().parent.parent / "skills" / "project-inherit" / "SKILL.md"
        text = path.read_text()
        handoff = next(line for line in text.splitlines()
                       if line.startswith("$issue-flow:project-inherit  →"))
        phase_four = " ".join(text.split("## Phase 4 — Scaffold, render, review", 1)[1].split(
            "## Phase 5 — Handoff", 1)[0].split())

        self.assertIn("AGENTS.md", handoff)
        self.assertIn("docs/rules/", handoff)
        self.assertIn(".agents/skills/", handoff)
        self.assertIn(".codex/", handoff)
        self.assertNotIn("CLAUDE.md + .claude/", handoff)
        self.assertIn("dual-harness mode", phase_four)
        self.assertIn("AGENTS.md", phase_four)
        self.assertIn("docs/rules/", phase_four)
        self.assertNotIn("`.claude/` scaffold", phase_four)


class StageBTest(unittest.TestCase):
    def test_stage_b_names_spawn_agent_with_fork_turns_none(self):
        text = stage_b()
        self.assertIn("spawn_agent", text)
        self.assertIn('fork_turns: "none"', text)

    def test_stage_b_creates_the_worktree_before_it_spawns_the_worker(self):
        text = stage_b()
        self.assertIn("worktree.py", text)
        self.assertLess(text.index("worktree.py create"), text.index('task_name: "worker_<n>"'))

    def test_stage_b_launches_an_issue_worker_role(self):
        text = stage_b()
        self.assertIn('agent_type: "issue_worker"', text)
        self.assertIn('task_name: "worker_<n>"', text)

    def test_stage_b_checks_thread_slots_before_a_spawn(self):
        self.assertLess(stage_b().index("list_agents"), stage_b().index('task_name: "worker_<n>"'))

    def test_stage_b_spawns_locate_subagents_as_explorers(self):
        text = stage_b()
        self.assertIn('agent_type: "explorer"', text)
        self.assertIn("gpt-6-luna", text)

    def test_stage_b_comments_the_task_name_at_launch(self):
        self.assertIn("worker launched: <task_name>", stage_b())

    def test_stage_b_has_no_isolation_worktree(self):
        self.assertNotRegex(stage_b(), r"isolation\s*[:=]?\s*[\"`]?worktree")
        self.assertNotIn("isolation:", stage_b())

    def test_stage_b_has_no_fork_subagent_type(self):
        self.assertNotIn('subagent_type: "fork"', stage_b())
        self.assertNotIn("denies a fork whose prompt", stage_b())

    def test_stage_b_points_to_the_spawn_guard(self):
        self.assertIn("hooks/guard-spawn.py", stage_b())


class VerdictLoopTest(unittest.TestCase):
    def test_the_verdict_section_names_wait_agent_and_final_answer(self):
        text = verdict_section()
        self.assertIn("wait_agent", text)
        self.assertIn("FINAL_ANSWER", text)
        self.assertIn("`waitMs` from `.issue-flow.codex.json`", text)
        self.assertNotIn("codex.waitMs", text)

    def test_the_sweep_after_a_timeout_is_its_own_first_action_step(self):
        text = " ".join(verdict_section().split())
        self.assertIn("2. **Sweep after every timeout, as your first action.** Run the Stage A0 sweep", text)
        self.assertIn("`hooks/guard-wait.py`", text)

    def test_the_verdict_section_has_no_interim_notification_rule(self):
        text = verdict_section().lower()
        self.assertNotIn("interim", text)
        self.assertNotIn("sendmessage", text)

    def test_the_verdict_section_keeps_the_one_followup_rule(self):
        text = verdict_section()
        self.assertIn("followup_task", text)
        self.assertIn("blocked", text)

    def test_the_verdict_section_handles_errored_workers_and_repeat_answers(self):
        text = verdict_section()
        self.assertIn("errored", text)
        self.assertIn("latest", text)

    def test_the_invariants_say_the_pm_ends_its_turn_only_when_the_loop_stops(self):
        text = invariants()
        self.assertIn("ends its turn only when the loop stops", text)
        self.assertNotIn("The PM never blocks", text)

    def test_the_invariants_give_the_reason_for_the_open_turn(self):
        self.assertIn("does not wake an idle PM", invariants())

    def test_the_pm_defaults_to_sol_medium_and_keeps_the_launch_choice(self):
        text = section("SKILL.md", "**Model tiers.**", "## The batch model")
        self.assertIn("gpt-6.2-sol", text)
        self.assertIn("effort `medium`", text)
        self.assertIn("operator's choice at launch", text)
        self.assertNotIn("Opus", text)

    def test_the_cross_check_step_spawns_an_explorer(self):
        text = cross_check_step()
        self.assertIn("spawn_agent", text)
        self.assertIn('agent_type: "explorer"', text)
        self.assertIn("FINAL_ANSWER", text)
        self.assertNotIn("Haiku", text)

    def test_the_doc_read_step_spawns_an_explorer(self):
        text = section("SKILL.md", "   - **If the issue calls an external service", "   - Comment a short plan")
        self.assertIn("spawn_agent", text)
        self.assertIn('agent_type: "explorer"', text)
        self.assertIn("gpt-6-luna", text)


class PortedSectionsTest(unittest.TestCase):
    def test_no_claude_plugin_root_in_the_ported_sections(self):
        for name, text in (("stage B", stage_b()),
                           ("issue-worker reference", worker_reference()),
                           ("parallelism rules", parallelism_rules())):
            with self.subTest(section=name):
                self.assertNotIn("CLAUDE_PLUGIN_ROOT", text)

    def test_brief_carries_the_worktree_field(self):
        self.assertRegex(worker_reference(), r"(?m)^worktree:\s+<absolute path")

    def test_reference_does_not_forbid_the_pm_to_create_the_worktree(self):
        self.assertNotIn("Do not create the worktree", worker_reference())
        self.assertNotIn("isolation:", worker_reference())

    def test_reference_links_the_worker_runbook(self):
        self.assertIn("agents/issue-worker.md", worker_reference())

    def test_parallelism_uses_codex_primitives(self):
        text = parallelism_rules()
        self.assertIn("wait_agent", text)
        self.assertIn("spawn_agent", text)
        self.assertNotRegex(text, r"\bWorkflow\b")
        self.assertNotIn("task-notification", text)

    def test_parallelism_links_the_wait_agent_rules(self):
        self.assertRegex(parallelism_rules(), re.compile(r"\]\([^)]*SKILL\.md"))


def stage_c():
    return section("SKILL.md", "## Stage C", "## Stage D")


def c1_bullet(name):
    return section("SKILL.md", f"- **`{name}`**", "- **")


class ReworkAndTeardownTest(unittest.TestCase):
    def test_rework_uses_followup_task(self):
        for name, text in (("stage C1", stage_c()),
                           ("issue-worker reference", section("references/issue-worker.md", "## Rework", "## Return contract")),
                           ("worktrees reference", (SKILL_DIR / "references/worktrees.md").read_text())):
            with self.subTest(text=name):
                self.assertIn("followup_task", text)
                self.assertIn("send_message", text)  # named only to forbid it

    def test_checkpoint_names_worktree_remove_and_create(self):
        text = " ".join(c1_bullet("checkpoint").split())
        self.assertIn("worktree.py remove", text)
        self.assertIn("worktree.py create", text)
        self.assertIn("--task <next_name>", text)
        self.assertIn("--base <remote>/issue/<n>-<slug>", text)
        self.assertLess(text.index("worktree.py remove"), text.index("worktree.py create"))

    def test_sub_merge_teardown_uses_worktree_remove(self):
        self.assertIn("worktree.py remove", section("SKILL.md", "  6. **Then the bookkeeping.**", "  **Standalone/hotfix"))

    def test_sub_merge_deletes_and_verifies_the_remote_branch(self):
        text = section("SKILL.md", "### C1 — Sub-merge gate", "### C2 — Batch gate")
        self.assertIn("--delete-branch", text)
        self.assertIn("forge.branch.delete", text)
        self.assertIn("git ls-remote --heads <remote> issue/<n>-<slug>", text)

    def test_github_sub_merge_command_does_not_pass_delete_branch(self):
        text = section("SKILL.md", "### C1 — Sub-merge gate", "### C2 — Batch gate")
        command = re.search(r"`(gh pr merge <pr> --squash --subject[^`]*)`", text).group(1)
        self.assertNotIn("--delete-branch", command)
        self.assertIn("Do not pass `--delete-branch`", " ".join(text.split()))
        self.assertIn("used by worktree", text)

    def test_sub_merge_row_of_forge_reference_does_not_pass_delete_branch(self):
        text = (SKILL_DIR.parent.parent / "references" / "forge.md").read_text()
        row = next(line for line in text.splitlines()
                   if line.startswith("| GitHub |") and "[skip ci]" in line)
        self.assertNotIn("--delete-branch", row.split("|")[2])

    def test_worktrees_reference_does_not_mention_peers_py(self):
        self.assertNotIn("peers.py", (SKILL_DIR / "references/worktrees.md").read_text())

    def test_worktrees_reference_names_the_script_and_the_guard(self):
        text = (SKILL_DIR / "references/worktrees.md").read_text()
        self.assertIn("worktree.py", text)
        self.assertIn("hooks/guard-spawn.py", text)

    def test_no_claude_code_worktree_steps_in_the_ported_files(self):
        for path in ("SKILL.md", "references/issue-worker.md", "references/worktrees.md",
                     "references/parallelism.md", "references/batching.md"):
            text = (SKILL_DIR / path).read_text()
            for token in ("EnterWorktree", "worktree-agent", "worktreeBranch", "remove -f -f"):
                with self.subTest(path=path, token=token):
                    self.assertNotIn(token, text)

    def test_no_sendmessage_or_agentid_in_stage_c(self):
        text = stage_c()
        self.assertNotIn("SendMessage", text)
        self.assertNotIn("agentId", text)
        self.assertNotIn("completion notification", text)


class ParallelismAndRolesTextTest(unittest.TestCase):
    def test_parallelism_page_names_no_workflow_and_no_claude_plugin_root(self):
        text = (SKILL_DIR / "references" / "parallelism.md").read_text()
        self.assertNotRegex(text, r"\bWorkflow\b")
        self.assertNotIn("CLAUDE_PLUGIN_ROOT", text)

    def test_two_roles_spawn_by_agent_type_not_subagent_type(self):
        text = section("SKILL.md", "## Two roles", "## The batch model")
        self.assertNotIn("subagent_type", text)
        self.assertNotIn("issue-flow:", text)
        self.assertIn("agent_type", text)


class RunConfigurationTextTest(unittest.TestCase):
    def test_owned_sections_name_no_ask_user_question_tool(self):
        # Phase 0 steps 1-10 belong to another issue, so the check covers step 11, Stage A and Stage B.
        owned = (section("SKILL.md", "11. **Run configuration", "   **You create worker"),
                 section("SKILL.md", "## Stage A — Triage", "## Stage B"), stage_b(),
                 (SKILL_DIR / "references" / "session-config.md").read_text())
        for text in owned:
            self.assertNotIn("AskUserQuestion", text)

    def test_session_config_names_the_model_and_effort_defaults(self):
        text = (SKILL_DIR / "references" / "session-config.md").read_text()
        for key, default in (("pmModel", "gpt-6.2-sol"), ("pmEffort", "medium"),
                             ("explorerModel", "gpt-6-luna"), ("explorerEffort", "medium"),
                             ("escalationModel", "gpt-6.3-astra"), ("escalationEffort", "medium"),
                             ("workerModel", "gpt-6-luna"),
                             ("workerEffort", "medium"), ("helperModel", "gpt-6-luna"),
                             ("waitMs", "600000")):
            with self.subTest(key=key):
                self.assertRegex(text, rf"`{key}`[^\n]*`{re.escape(default)}`")

    def test_session_config_names_the_codex_settings_file(self):
        text = (SKILL_DIR / "references" / "session-config.md").read_text()
        self.assertIn("`.issue-flow.codex.json`", text)
        self.assertNotIn("nested `codex` block", text)
        self.assertNotIn("codex.waitMs", text)

    def test_run_configuration_step_uses_one_plain_text_message(self):
        text = " ".join(section("SKILL.md", "11. **Run configuration", "   **You create worker").split())
        self.assertIn("numbered options", text)
        self.assertIn("end your turn", text)
        self.assertIn(".issue-flow.codex.json", text)

    def test_same_login_confirmation_is_item_zero_in_the_run_configuration_question(self):
        text = " ".join(section("SKILL.md", "11. **Run configuration", "   **You create worker").split())
        self.assertIn("same-login", text)
        self.assertIn("item 0", text)
        self.assertIn("One reply", text)
        self.assertIn("unanswered or deferred", text)
        self.assertIn("does not count as confirmation", text)

    def test_run_configuration_keeps_the_upstream_version_stamp_unchanged(self):
        text = " ".join(section("SKILL.md", "11. **Run configuration", "   **You create worker").split())
        self.assertIn("Record the installed Codex version as `pluginVersion` in `.issue-flow.codex.json` whenever you write that file", text)
        self.assertIn("Leave `.issue-flow.json`'s `pluginVersion` unchanged", text)

    def test_upstream_file_without_codex_block_gets_only_codex_questions(self):
        text = " ".join((SKILL_DIR / "references" / "session-config.md").read_text().split())
        self.assertIn("no `.issue-flow.codex.json`", text)
        self.assertIn("only the Codex questions", text)


def phase_0():
    """Phase 0 without step 11, whose run-configuration text another issue ports."""
    text = section("SKILL.md", "# Phase 0", "# The PM loop")
    start = text.index("\n11. **Run configuration")
    end = text.index("\n12. **State recovery")
    return " ".join((text[:start] + text[end:]).split())


class PhaseZeroTest(unittest.TestCase):
    def test_stops_when_the_preflight_ran_line_is_missing(self):
        text = phase_0()
        self.assertIn("issue-flow preflight: ran", text)
        self.assertIn("/hooks", text)

    def test_names_the_setup_project_check(self):
        text = phase_0()
        self.assertIn("setup_project.py check --project", text)
        self.assertIn("$issue-flow:setup", text)

    def test_names_the_sandbox_probe_and_the_issue_flow_profile(self):
        text = phase_0()
        self.assertIn("git update-ref refs/issue-flow/probe HEAD", text)
        self.assertIn("git update-ref -d refs/issue-flow/probe", text)
        self.assertIn("git ls-remote", text)
        self.assertIn("issue_flow", text)

    def test_checks_run_in_order(self):
        text = phase_0()
        marks = ["preflight: ran", "agent_type", "setup_project.py check", "refs/issue-flow/probe"]
        positions = [text.index(mark) for mark in marks]
        self.assertEqual(positions, sorted(positions))

    def test_names_the_truncated_digest_line(self):
        self.assertIn("digest truncated (time budget)", phase_0())

    def test_runs_the_no_ci_suite_in_a_created_worktree(self):
        text = phase_0()
        self.assertIn("worktree.py create", text)
        self.assertIn('fork_turns: "none"', text)
        self.assertIn("workdir", text)

    def test_lists_mcp_servers_with_codex_only(self):
        self.assertIn("codex mcp list", phase_0())

    def test_links_the_same_login_rule(self):
        self.assertIn("references/collaboration.md#same-login-sessions", phase_0())

    def test_same_login_rule_holds_all_writes_until_explicit_confirmation(self):
        text = " ".join((SKILL_DIR / "references" / "collaboration.md").read_text().split())
        same_login = text.split("## Same-login sessions", 1)[1].split("## 2 —", 1)[0]
        self.assertIn("last 30 minutes", same_login)
        self.assertIn("run-configuration question", same_login)
        self.assertIn("explicitly confirm", same_login)
        self.assertIn("unanswered or deferred", same_login)
        self.assertIn("Do not write to the status issue, claim an issue, or spawn a worker", same_login)

    def test_has_no_claude_only_tools(self):
        text = phase_0()
        for word in ("claude mcp", "claude plugin", "ToolSearch", "isolation", "AskUserQuestion"):
            self.assertNotIn(word, text)


def stage_c2():
    return section("SKILL.md", "### C2", "## Stage D")


def stage_d():
    return section("SKILL.md", "## Stage D", "## Stage E")


def deploy_reference():
    return (SKILL_DIR / "references" / "deploy.md").read_text()


def forge_ci_section():
    path = SKILL_DIR.parent.parent / "references" / "forge.md"
    lines = path.read_text().splitlines()
    first = next(i for i, line in enumerate(lines) if line.startswith("### Actions and CI"))
    last = next(i for i, line in enumerate(lines) if i > first and line.startswith("## Capability gaps"))
    return "\n".join(lines[first:last])


def ci_watcher_agent():
    return (SKILL_DIR.parent.parent / "agents" / "ci-watcher.md").read_text()


class CiWatcherTextTest(unittest.TestCase):
    def test_c2_and_stage_d_spawn_a_ci_watcher_with_fork_turns_none(self):
        for name, text in (("C2", stage_c2()), ("Stage D", stage_d())):
            with self.subTest(section=name):
                self.assertIn('agent_type: "ci_watcher"', text)
                self.assertIn('fork_turns: "none"', text)
                self.assertIn("list_agents", text)

    def test_watchers_are_named_by_pr_and_by_sha(self):
        self.assertIn("ci_<pr>", stage_c2())
        self.assertIn("deploy_<sha7>", stage_d())

    def test_standalone_ci_failure_goes_to_the_worker_with_followup_task(self):
        text = " ".join(stage_c().split())
        self.assertRegex(text, r"standalone[^.]*followup_task")

    def test_c2_names_the_watcher_error_and_missing_rules(self):
        text = " ".join(stage_c2().split())
        self.assertIn("spawn one more watcher", text)
        self.assertIn("verify_ci_ran.py", text)
        self.assertIn("timeout", text)

    def test_stage_d_maps_the_deploy_wait_states(self):
        text = stage_d()
        for state in ("succeeded", "failed", "rolled-back", "superseded", "missing", "timeout"):
            with self.subTest(state=state):
                self.assertIn(f"`{state}`", text)

    def test_stage_d_spawns_the_deploy_verifier_role_and_skips_when_missing(self):
        text = " ".join(stage_d().split())
        self.assertIn('agent_type: "deploy_verifier"', text)
        self.assertIn("skip the browser check", text)

    def test_stage_d_checks_playwright_and_serializes_browser_roles(self):
        text = " ".join(stage_d().split())
        self.assertIn('`codex mcp list`', text)
        self.assertIn("call `wait_agent` until it finishes", text)
        self.assertIn("If no thread slot is free", text)
        self.assertIn("`ux_explorer` role is active", text)

    def test_stage_d_passes_the_deployment_context_and_records_the_verdict(self):
        text = " ".join(stage_d().split())
        self.assertIn('task_name: "verify_deploy_<sha7>"', text)
        self.assertIn('url: <deployed URL from Phase 0>', text)
        self.assertIn('commit: <full SHA from the watcher verdict>', text)
        self.assertIn('issue: #<tracking issue number>', text)
        self.assertIn('FINAL_ANSWER', text)
        for outcome in ("verified", "broken", "unreachable"):
            with self.subTest(outcome=outcome):
                self.assertIn(outcome, text)

    def test_deploy_reference_documents_verifier_preflight_and_brief(self):
        text = " ".join(deploy_reference().split())
        for token in ("returns `succeeded`", "`codex mcp list`", "curl", "list_agents",
                      "`ux_explorer`", "no thread slot is free", "wait_agent",
                      'task_name: "verify_deploy_<sha7>"',
                      "full SHA", "FINAL_ANSWER", "verified | broken | unreachable"):
            with self.subTest(token=token):
                self.assertIn(token, text)

    def test_owned_text_has_no_claude_code_mechanics(self):
        tokens = ("run_in_background", "isolation", "subagent_type", "CLAUDE_PLUGIN_ROOT",
                  ".claude/worktrees", "ToolSearch", "claude mcp add")
        for name, text in (("C2", stage_c2()), ("Stage D", stage_d()),
                           ("deploy.md", deploy_reference()),
                           ("forge.md CI watch", forge_ci_section())):
            for token in tokens:
                with self.subTest(section=name, token=token):
                    self.assertNotIn(token, text)

    def test_c2_and_deploy_reference_use_worktree_py_for_the_dev_tree(self):
        self.assertIn(".worktrees/dev", stage_c2())
        self.assertIn("worktree.py create", stage_c2())
        self.assertIn("worktree.py create", deploy_reference())

    def test_forge_ci_section_describes_the_watcher_not_a_background_shell(self):
        text = forge_ci_section()
        self.assertIn("ci_wait.py", text)
        self.assertIn("ci_watcher", text)

    def test_watcher_instructions_name_both_scripts_and_the_deadlines(self):
        text = " ".join(ci_watcher_agent().split())
        for token in ("ci_wait.py", "deploy_wait.py", "pending", "timeout", "60 minutes",
                      "30 minutes", '"kind"'):
            with self.subTest(token=token):
                self.assertIn(token, text)
class AfterCompactionTest(unittest.TestCase):
    def text(self):
        return section("SKILL.md", "### After a compaction", "### C1")

    def test_names_the_reconcile_line_and_the_tracker_comment(self):
        text = self.text()
        self.assertIn("list_agents", text)
        self.assertIn("worker launched:", text)
        self.assertIn("context compacted", text)

    def test_links_the_respawn_path(self):
        self.assertIn("references/collaboration.md", self.text())

    def test_asks_a_live_worker_for_its_verdict(self):
        self.assertIn("followup_task", self.text())
def stage_e():
    return section("SKILL.md", "## Stage E", "### Project review")


def collaboration():
    return (SKILL_DIR / "references" / "collaboration.md").read_text()


class DigestAndCompatibilityTextTests(unittest.TestCase):
    def test_stage_e_names_the_harness_line(self):
        text = stage_e()
        self.assertIn("harness: codex", text)
        self.assertIn("codex --version", text)

    def test_stage_e_has_no_push_notification(self):
        text = stage_e()
        for word in ("PushNotification", "ToolSearch"):
            self.assertNotIn(word, text)

    def test_stage_e_names_the_upstream_formats(self):
        text = stage_e()
        for word in ("0.17.0", "flow:status", "issue-flow: session status", "issue/<n>-<slug>"):
            self.assertIn(word, text)

    def test_hard_rules_say_subagents_not_workflows(self):
        text = (SKILL_DIR / "SKILL.md").read_text()
        self.assertNotIn("Workflows", text)

    def test_collaboration_has_no_claude_messaging(self):
        text = collaboration()
        for word in ("SendMessage", "agentId", "worktree-agent-"):
            self.assertNotIn(word, text)

    def test_collaboration_routes_corrections_by_followup_task(self):
        text = collaboration()
        self.assertIn("followup_task", text)
        self.assertIn("worker_<n>", text)
        self.assertIn(".worktrees/<task_name>", text)

    def test_collaboration_has_the_respawn_path(self):
        text = " ".join(collaboration().split())
        self.assertIn("worktree.py remove --project <dir> --task worker_<n>", text)

    def test_collaboration_has_the_same_login_heading(self):
        text = collaboration()
        self.assertIn("\n## Same-login sessions\n", text)
        self.assertIn("30 minutes", text)


class NoAskUserQuestionTest(unittest.TestCase):
    def test_the_pm_skill_names_no_ask_user_question_tool(self):
        self.assertNotIn("AskUserQuestion", (SKILL_DIR / "SKILL.md").read_text())


class SpecSkillsInterviewTest(unittest.TestCase):
    root = Path(__file__).resolve().parent.parent
    names = ("project-planner", "project-inherit", "spec-update", "spec-to-issues")

    def skill(self, name):
        return (self.root / "skills" / name / "SKILL.md").read_text()

    def test_spec_skills_use_plain_text_questions_and_end_the_turn(self):
        for name in self.names:
            with self.subTest(skill=name):
                text = self.skill(name)
                self.assertNotIn("AskUserQuestion", text)
                self.assertIn("numbered", text.lower())
                self.assertIn("end your turn", text.lower())
                self.assertRegex(text, r"(?i)at most four|≤\s*4|four questions")

    def test_spec_skills_name_handoffs_with_plugin_namespace(self):
        for name in self.names:
            with self.subTest(skill=name):
                text = self.skill(name)
                for skill in self.names:
                    self.assertNotIn(f"`/{skill}`", text)
                    self.assertNotIn(f'"/{skill}"', text)

    def test_spec_skills_use_codex_explorers_with_a_free_slot_check(self):
        for name in self.names:
            with self.subTest(skill=name):
                text = self.skill(name)
                self.assertIn('agent_type: "explorer"', text)
                self.assertIn('fork_turns: "none"', text)
                self.assertIn('model: "gpt-6-luna"', text)
                self.assertIn('reasoning_effort: "medium"', text)
                self.assertIn("explorerModel", text)
                self.assertIn("explorerEffort", text)
                self.assertIn("list_agents", text)
                self.assertIn("current thread", text.lower())


class BatchGateFixTextTest(unittest.TestCase):
    def test_stage_d_and_the_intro_call_the_deploy_watch_a_subagent(self):
        text = " ".join(section("SKILL.md", "## Stage D", "## Stage E").split())
        intro = " ".join((SKILL_DIR / "SKILL.md").read_text().split())
        self.assertNotIn("one background shell command", intro)
        self.assertNotIn("is **not an agent**", intro)
        self.assertNotIn("background loop", text)
        self.assertIn("`ci_watcher`", intro)

    def test_stage_d_passes_the_configured_deploy_deadline(self):
        text = " ".join(section("SKILL.md", "## Stage D", "## Stage E").split())
        self.assertNotIn("deadline: 30", text)
        self.assertIn("deploy.maxMinutes", text)

    def test_no_file_names_a_push_notification(self):
        for path in ("SKILL.md", "references/batching.md"):
            self.assertNotIn("push notification", (SKILL_DIR / path).read_text(), path)

    def test_session_config_and_external_apis_name_no_claude_mcp_command(self):
        for path in (SKILL_DIR / "references/session-config.md",
                     SKILL_DIR.parent.parent / "references/external-apis.md"):
            self.assertNotIn("claude mcp", path.read_text(), path.name)

class RemainingClaudeMechanicsTest(unittest.TestCase):
    def test_loop_references_do_not_direct_the_pm_to_claude_tools(self):
        root = Path(__file__).resolve().parent.parent
        files = [*root.joinpath("skills/issue-flow").rglob("*.md"),
                 *root.joinpath("references").rglob("*.md")]
        forbidden = re.compile(
            r"WebFetch|ToolSearch|AskUserQuestion|\.claude/settings\.json|"
            r"claude mcp|isolation\s*:\s*[\"']worktree[\"']|(?<!gitea-)ci-watch",
            re.IGNORECASE,
        )
        matches = [(path.relative_to(root), line.strip())
                   for path in files
                   for line in path.read_text().splitlines()
                   if forbidden.search(line)]
        self.assertEqual([], matches)


class SpecSkillsRulePathTest(unittest.TestCase):
    SKILLS = ("project-planner", "spec-update", "spec-to-issues")

    def skill_text(self, name):
        root = Path(__file__).resolve().parent.parent
        return " ".join((root / "skills" / name / "SKILL.md").read_text().split())

    def test_claude_rule_paths_appear_only_beside_the_docs_rules_path(self):
        for name in self.SKILLS:
            text = self.skill_text(name)
            for rule in ("ste", "quality"):
                if f".claude/rules/{rule}.md" in text:
                    self.assertIn(f"docs/rules/{rule}.md", text, f"{name} {rule}")

    def test_planner_and_update_name_no_bare_claude_rules_glob(self):
        for name in ("project-planner", "spec-update"):
            self.assertNotIn("every `.claude/rules/*.md` file", self.skill_text(name))

    def test_planner_writes_agents_md_not_claude_md_for_the_standard(self):
        text = self.skill_text("project-planner")
        self.assertNotIn("`spec.html` prose, `CLAUDE.md`", text)
        self.assertIn("`AGENTS.md`", text)

    def test_never_overwrite_rule_lists_codex_files(self):
        text = self.skill_text("project-planner")
        start = text.index("**Never overwrite existing project files.**")
        rule = text[start:start + 400]
        self.assertIn("`AGENTS.md`", rule)
        self.assertIn("`.codex/config.toml`", rule)

    def test_mirror_filters_codex_paths(self):
        text = self.skill_text("project-planner")
        start = text.index("**mirrored**")
        rule = text[start:start + 500]
        for path in ("`AGENTS.md`", "`docs/rules/`", "`.agents/`", "`.codex/`"):
            self.assertIn(path, rule)

    def test_spec_update_gates_docs_rules_and_codex_writes(self):
        text = self.skill_text("spec-update")
        self.assertIn("anything under `docs/rules/` or `.codex/`", text)


class RunBudgetTextTest(unittest.TestCase):
    def run_configuration(self):
        return " ".join(section("SKILL.md", "11. **Run configuration", "   **You create worker worktrees").split())

    def stop_rule(self):
        return " ".join(section("SKILL.md", "### Stop", "# The worker").split())

    def test_skill_lists_runBudgetPercent_off_and_15(self):
        text = self.run_configuration()
        self.assertIn("`runBudgetPercent`", text)
        self.assertIn("the option `off` (saves `null`, the default)", text)
        self.assertIn("the option `15`", text)

    def test_skill_digest_quota_line(self):
        text = " ".join(section("SKILL.md", "### Status reporting", "### Compatibility").split())
        self.assertIn("`quota: <run share>% of <budget>% budget`", text)
        self.assertIn("`quota: <run share>%, no budget`", text)
        self.assertIn('scripts/usage.py --cwd "$PWD" --since <run start> --json', text)
        self.assertNotIn("--session <id>", text)

    def test_skill_budget_deny_drains_and_stops(self):
        text = self.stop_rule()
        self.assertIn("launch no new work", text)
        for step in ("Gate each live worker", "post the digest", "park the open issues", "end the turn"):
            self.assertIn(step, text)

    def test_skill_spare_tokens_do_not_change_the_budget(self):
        self.assertIn("An operator message about spare tokens is no change to the budget", self.stop_rule())


def flat(text):
    return " ".join(text.split())


class SpawnLimitsTextTest(unittest.TestCase):
    def test_c2_and_phase_0_spawn_suite_as_ci_watcher(self):
        for name, text in (("phase 0", phase_0()), ("C2", flat(stage_c2()))):
            with self.subTest(text=name):
                self.assertIn('task_name: "suite_<n>"', text)
                self.assertIn('agent_type: "ci_watcher"', text)
                self.assertIn("kind: suite", text)
                self.assertIn('"state": "success | failure | error"', text)

    def test_suite_r2_only_after_a_merged_fix(self):
        text = flat(stage_c2())
        self.assertIn("suite_<n>_r2", text)
        self.assertIn("only after a fix for a suite failure is merged", text)

    def test_no_send_message_instruction_to_a_worker(self):
        for path in ("SKILL.md", "references/issue-worker.md", "references/batching.md"):
            for line in (SKILL_DIR / path).read_text().splitlines():
                if "send_message" in line:
                    with self.subTest(path=path):
                        self.assertRegex(line, r"[Nn]ever")

    def test_checkpoint_chain_caps_at_c2_without_reset(self):
        text = flat(c1_bullet("checkpoint"))
        self.assertIn("worker_<n>_c1", text)
        self.assertIn("worker_<n>_c2", text)
        self.assertIn("worker_<n>_e1_c1", text)
        self.assertIn("New commits on the PR do not reset the count", text)
        self.assertNotIn("after 3 consecutive checkpoints", text)
        self.assertNotIn("reset it whenever", text)
        self.assertNotIn("worker_<n>_c<k>", text)

    def test_recovery_list_names_the_escalation_and_rerun_names(self):
        text = flat(section("SKILL.md", "### After a compaction", "Then continue the loop."))
        for name in ("worker_<n>_c1", "worker_<n>_c2", "worker_<n>_e1", "worker_<n>_e1_c1", "suite_<n>_r2"):
            with self.subTest(name=name):
                self.assertIn(name, text)

    def test_brief_has_no_phase_or_scratch_limit(self):
        for name, text in (("stage B", flat(stage_b())),
                           ("issue-worker reference", flat(worker_reference()))):
            with self.subTest(text=name):
                self.assertIn("whole issue in one brief", text)
                self.assertIn("no phase limit", text)
                self.assertIn("no scratch-only limit", text)
                self.assertIn("no instruction to wait for a later PM step", text)

    def test_browser_issue_launches_only_with_no_browser_user(self):
        text = flat(stage_b())
        self.assertIn("needs the browser", text)
        self.assertIn("only when no other browser user is live", text)
        self.assertIn("at launch, not during the build", text)

    def test_no_suite_for_one_sub_issue(self):
        text = flat(section("SKILL.md", "### C1", "- **`needs-feedback`**"))
        self.assertIn("runs no test suite for one sub-issue", text)


def agent_section(name, start, end=None):
    root = Path(__file__).resolve().parent.parent
    text = (root / "agents" / name).read_text()
    part = text[text.index(start):]
    if end:
        part = part[:part.index(end, len(start))]
    return " ".join(part.split())


def turn_budget():
    return agent_section("issue-worker.md", "## Turn budget", "## Return contract")


class WorkerRoleSpawnLimitTextTest(unittest.TestCase):
    def test_worker_checkpoints_only_at_turn_budget(self):
        text = turn_budget()
        self.assertNotIn("fresh phase", text)
        self.assertIn("Return `checkpoint` only when your turn budget is reached", text)

    def test_phase_limit_does_not_stop_the_build(self):
        text = turn_budget()
        self.assertIn("A phase limit in a brief does not stop the build", text)
        self.assertIn("`notesForPM`", text)

    def test_remaining_names_no_pm_wait(self):
        text = turn_budget()
        self.assertIn("names only work that the next worker does", text)
        self.assertIn("never a wait for the PM", text)

    def test_worker_runs_conventions_test_command_once(self):
        text = agent_section("issue-worker.md", "5. **Verify.**", "## Hard limits")
        self.assertIn("touched tests while you build", text)
        self.assertIn("`conventions` test command once, before you return `ready-to-merge`", text)

    def test_ci_watcher_describes_suite_kind(self):
        text = agent_section("ci-watcher.md", "## Inputs")
        self.assertIn("kind: ci | deploy | suite", text)
        self.assertIn("run `command` once in `worktree`", text)
        self.assertIn('{"kind": "suite", "sha": "<sha>", "state": "success | failure | error", "url": null, "detail"', text)

    def test_spec_skills_end_with_new_session_handoff(self):
        sections = {
            "project-planner": ("## Phase 5", "## Output checklist"),
            "project-inherit": ("## Phase 5", "## Output checklist"),
            "spec-to-issues": ("## 5", "## Rules"),
            "spec-update": ("5. **Handoff.**", "## Refresh mode"),
        }
        root = Path(__file__).resolve().parent.parent
        for skill, (start, end) in sections.items():
            with self.subTest(skill=skill):
                text = (root / "skills" / skill / "SKILL.md").read_text()
                part = " ".join(text[text.index(start):].split("\n" + end)[0].split())
                self.assertIn("start a new Codex session with `codex -p issue-flow -a never`", part)
                self.assertIn("`$issue-flow:issue-flow`", part)

class CrossCheckFetchTextTest(unittest.TestCase):
    def test_the_worker_reads_the_cross_check_through_the_trusted_reader(self):
        root = Path(__file__).resolve().parent.parent
        for path in ("agents/issue-worker.md", "roles/issue-worker.toml"):
            text = " ".join((root / path).read_text().split())
            self.assertIn("trusted_text.py", text, path)
            self.assertIn("filtered comments", text, path)
            self.assertNotIn("gh api repos/<owner>/<repo>/issues/comments/<id>", text, path)


def step_1c():
    text = section("SKILL.md", "  1c. **Independent criteria check.**", "  2. **Conflict vs")
    return " ".join(text.split())


class CriteriaCheckGateTextTest(unittest.TestCase):
    def test_step_1c_spawns_check_n_with_the_criteria_checker_role(self):
        text = step_1c()
        self.assertIn('`task_name: "check_<n>"`', text)
        self.assertIn('`agent_type: "criteria_checker"`', text)
        self.assertIn('`fork_turns: "none"`', text)
        self.assertIn("`spawn_agent`", text)
        self.assertIn("`wait_agent`", text)
        self.assertIn("no `model`", text)

    def test_check_brief_has_no_worker_claims(self):
        text = step_1c()
        for field in ("`issue`", "`head`", "`headSha`", "`base`", "`remote`", "`testCommand`", "`worktree`", "`criteria`"):
            self.assertIn(field, text)
        self.assertIn("Never put the worker's verdict, its `criteria`, its `localChecks`, the PR body, or a comment URL in the brief.", text)

    def test_check_worktree_is_created_detached_before_the_checker_spawns(self):
        text = step_1c()
        self.assertIn("worktree.py create --project <dir> --task check_<n> --detach <headSha>", text)
        self.assertLess(text.index("worktree.py create"), text.index("spawn_agent"))

    def test_check_worktree_is_removed_with_merged_after_the_verdict(self):
        self.assertIn("worktree.py remove --project <dir> --task check_<n> --merged", step_1c())

    def test_stale_check_worktree_removal_uses_merged(self):
        text = step_1c()
        self.assertIn("A stale check worktree", text)
        stale = text[text.index("A stale check worktree"):text.index("Spawn the checker")]
        self.assertIn("worktree.py remove --project <dir> --task check_<n> --merged", stale)

    def test_gate_merges_only_the_checked_head_sha(self):
        text = step_1c()
        self.assertIn("Merge only the commit at the checker's `headSha`", text)
        self.assertIn("run the check again", text)

    def test_rework_round_uses_followup_task_with_status_and_evidence(self):
        text = step_1c()
        self.assertIn("`followup_task` to `worker_<n>`", text)
        self.assertIn("`status` and `evidence`", text)
        self.assertIn('"Escalation" (below)', text)

    def test_no_verdict_json_spawns_the_next_unused_check_name(self):
        self.assertIn("spawn the checker once more with the next unused check name", step_1c())

    def test_a_second_answer_with_no_verdict_keeps_the_member_in_review(self):
        self.assertIn("Keep the member `status:in-review`", step_1c())

    def test_check_names_run_out_to_status_blocked(self):
        text = step_1c()
        for name in ("`check_<n>`", "`check_<n>_2`", "`check_<n>_3`", "`check_<n>_4`"):
            self.assertIn(name, text)
        self.assertIn("all four names are used", text)
        self.assertIn("`status:blocked`", text)

    def test_standalone_gate_runs_the_check_with_base_dev(self):
        text = " ".join(section("SKILL.md", "  **Standalone/hotfix", "  **Anything that goes back").split())
        self.assertIn("criteria check of step 1c", text)
        self.assertIn("`base` set to `dev`", text)

    def test_check_cost_points_to_the_feature_10_eval(self):
        text = step_1c()
        self.assertIn("evals/BASELINE.md", text)
        self.assertNotIn("$0.03", text)
        self.assertNotIn("Sonnet", text)

    def test_the_worker_reference_row_names_the_criteria_check(self):
        row = next(l for l in (SKILL_DIR / "references/issue-worker.md").read_text().splitlines() if l.startswith("| `ready-to-merge`"))
        self.assertIn("criteria check", row)
        self.assertIn("step 1c", row)

    def test_the_go_back_paragraph_covers_a_check_finding(self):
        text = " ".join(section("SKILL.md", "  **Anything that goes back", "### C2").split())
        self.assertIn("a criterion that the check finds `unmet` or `unclear`", text)




def escalation_section():
    text = section("SKILL.md", "  **Escalation.**", "### C2")
    return " ".join(text.split())


class EscalationTextTest(unittest.TestCase):
    def test_escalation_has_two_triggers_only(self):
        text = escalation_section()
        self.assertIn("two triggers, and no others", text)
        self.assertIn("The re-check fails.", text)
        self.assertIn("The worker returns `blocked` for a technical reason", text)

    def test_needs_feedback_and_checkpoint_never_escalate(self):
        text = escalation_section()
        self.assertIn("A `needs-feedback` verdict never escalates, and neither does a `checkpoint`", text)

    def test_second_escalation_goes_to_status_blocked(self):
        text = escalation_section()
        self.assertIn("at most one escalation", text)
        self.assertIn("`escalated:` comment", text)
        self.assertIn("`forge.issue.status.set <n> status:blocked`", text)

    def test_pm_comments_escalated_before_the_spawn(self):
        text = escalation_section()
        self.assertIn("**Comment before the spawn:** `escalated: <reason>`", text)
        self.assertLess(text.index("Comment before the spawn"), text.index("spawn_agent"))

    def test_escalation_spawn_names_worker_n_e1_with_the_escalation_role(self):
        text = escalation_section()
        for part in ('`task_name: "worker_<n>_e1"`', '`agent_type: "issue_worker_escalated"`',
                     '`fork_turns: "none"`', "no `model` and no `reasoning_effort`",
                     "`escalationModel` and `escalationEffort`"):
            self.assertIn(part, text)

    def test_escalation_brief_carries_published_base_pr_and_escalation_field(self):
        text = escalation_section()
        self.assertIn("`base: <remote>/issue/<n>-<slug>`", text)
        self.assertIn("the same `crossCheck`", text)
        self.assertIn("the PR number in the plan", text)
        self.assertIn("`escalation:` field", text)
        self.assertIn("worktree.py create --project <dir> --task worker_<n>_e1", text)

    def test_e1_checkpoint_replacement_keeps_role_and_escalation_field(self):
        text = escalation_section()
        self.assertIn("`worker_<n>_e1_c1`", text)
        self.assertIn("the same `escalation:` field", text)
        self.assertIn("no second `escalated:` comment", text)

    def test_escalated_worker_check_takes_the_next_unused_name(self):
        text = escalation_section()
        self.assertIn("next unused name of the check chain", text)
        self.assertNotIn("`check_<n>_3`.", text)

    def test_escalation_removes_the_worktree_of_the_worker_that_returned_the_verdict(self):
        text = escalation_section()
        self.assertIn("`worker_<n>_c1`, or `worker_<n>_c2`", text)
        self.assertNotIn("--task worker_<n>`)", text)

    def test_blocked_bullet_points_to_the_escalation(self):
        text = " ".join(section("SKILL.md", "- **`blocked`**", "- **`checkpoint`**").split())
        self.assertIn("is the blocker technical?", text)
        self.assertIn('"Escalation" (below)', text)

    def test_checkpoint_bullet_names_the_escalation_role_for_e1_replacements(self):
        text = " ".join(section("SKILL.md", "- **`checkpoint`**", "- **`ready-to-merge`**").split())
        self.assertIn('`"issue_worker_escalated"` when `<next_name>` is `worker_<n>_e1_c1`', text)

    def test_model_tiers_state_that_the_escalation_sets_no_model(self):
        text = section("SKILL.md", "**Model tiers.**", "## The batch model")
        self.assertIn("issue_worker_escalated", text)

    def test_worker_reference_lists_the_escalation_field_and_outcomes(self):
        text = worker_reference()
        self.assertIn("escalation:", text)
        text = " ".join((SKILL_DIR / "references/issue-worker.md").read_text().split())
        self.assertIn("technical `blocker`", text)

    def test_worker_role_has_escalation_section(self):
        for path in ("agents/issue-worker.md", "roles/issue-worker.toml",
                     "roles/issue-worker-escalated.toml"):
            text = " ".join((SKILL_DIR.parent.parent / path).read_text().split())
            self.assertIn("## Escalation", text, path)
            self.assertIn("Continue the published branch", text, path)
            self.assertIn("Read the findings before the code", text, path)
            self.assertIn("A worker whose brief has `escalation:` is the escalated attempt", text, path)

    def test_no_escalated_to_opus_marker_anywhere(self):
        root = SKILL_DIR.parent.parent
        for path in ("skills/issue-flow/SKILL.md", "skills/issue-flow/references/issue-worker.md",
                     "agents/issue-worker.md", "roles/issue-worker.toml"):
            text = (root / path).read_text()
            self.assertNotIn("escalated to Opus", text, path)
            self.assertNotIn("Opus", text, path)


class WorkerRoleBatchGateFixTextTest(unittest.TestCase):
    def test_the_role_line_names_the_escalation_role_and_no_fixed_model(self):
        text = agent_section("issue-worker.md", "You run as the Codex role", "All tracker calls")
        self.assertIn("`issue_worker_escalated` when your brief carries `escalation:`", text)
        self.assertIn("on the model of your role file", text)
        self.assertNotIn("gpt-6.1-sol", text)

    def test_a_child_on_a_plugin_role_gets_no_model(self):
        text = agent_section("issue-worker.md", "### Hard rules for every subagent", "2. **Spawn only")
        self.assertIn("A child on a plugin role", text)
        self.assertIn("gets no `model`", text)

    def test_a_child_on_a_built_in_role_keeps_the_helper_model(self):
        text = agent_section("issue-worker.md", "### Hard rules for every subagent", "2. **Spawn only")
        self.assertIn('A child on a built-in role takes `model: "gpt-6-luna"`', text)

    def test_the_child_rule_denies_both_worker_roles(self):
        text = agent_section("issue-worker.md", "### Hard rules for every subagent", "2. **Spawn only")
        self.assertIn("`issue_worker` or `issue_worker_escalated`", text)


if __name__ == "__main__":
    unittest.main()


class WorktreeCheckResolvesSymlinksTextTest(unittest.TestCase):
    def test_worker_compares_resolved_paths(self):
        text = agent_section("issue-worker.md", "- **Check the worktree before any work.**", "- **Run every shell command")
        self.assertIn("pwd -P", text)
        self.assertIn("symlink", text)

    def test_scribe_compares_resolved_paths(self):
        text = agent_section("review-scribe.md", "First, run `git rev-parse", "Read the explorers'")
        self.assertIn("pwd -P", text)
        self.assertIn("symlink", text)


class TrustedTrackerTextConsumersTest(unittest.TestCase):
    def test_pm_reads_issue_text_through_the_trusted_reader(self):
        text = (SKILL_DIR / "SKILL.md").read_text()
        self.assertIn("forge.text.read", text)
        self.assertIn("Before a claim", text)
        self.assertIn("Before each launch", text)
        self.assertIn("Do not claim it, change", text)
        self.assertIn("If acceptance was revoked, do not launch the worker", text)

    def test_worker_reads_the_batch_before_its_issue_through_the_reader(self):
        text = (SKILL_DIR.parent.parent / "agents/issue-worker.md").read_text()
        self.assertIn("Read the accepted batch", text)
        self.assertIn("trusted_text.py", text)
        self.assertIn("accepted: false", text)
        self.assertIn("skip the cross-check validation below", text)
        self.assertLess(text.index("Read the accepted batch"), text.index("Then read your issue"))
        self.assertNotIn("gh api repos/<owner>/<repo>/issues/comments/<id>", text)

    def test_collaboration_sweep_uses_the_trusted_reader_for_text(self):
        text = (SKILL_DIR / "references/collaboration.md").read_text()
        self.assertIn("forge.text.read", text)
        self.assertNotIn("forge.issue.view <n>", text)
        self.assertNotIn("forge.pr.view <n>\n", text)

    def test_review_skill_reads_issue_bodies_through_the_reader(self):
        text = (SKILL_DIR.parent / "project-review/SKILL.md").read_text()
        self.assertIn("forge.text.read", text)

    def test_tracker_text_consumers_document_reader_fallback_limits(self):
        text = (SKILL_DIR.parent.parent / "references/forge.md").read_text()
        self.assertIn("denies direct `gh` and `tea` shell reads", text)
        self.assertIn("missing CLI", text)
        self.assertIn("gh issue view <n> --json number,title,state,labels", text)
        self.assertNotIn("gh issue view <n> --comments", text)
        self.assertIn("gh pr view <pr> --json state,reviewDecision,mergeable", text)
        self.assertNotIn("--json state,reviews,mergeable", text)

    def test_mirror_and_spec_skills_read_issue_text_through_the_reader(self):
        root = SKILL_DIR.parent.parent
        for path in ("skills/repo-mirror/SKILL.md", "skills/spec-to-issues/SKILL.md"):
            self.assertIn("forge.text.read", (root / path).read_text(), path)
