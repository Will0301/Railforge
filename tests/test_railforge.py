from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from railforge.bids import validate_bid
from railforge.errors import RailforgeError
from railforge.tasks import select_next_task, validate_task_graph


class RepoHarnessTestCase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repo_root = Path(self.temp_dir.name) / "repo"
        source_root = Path(__file__).resolve().parents[1]
        shutil.copytree(
            source_root,
            self.repo_root,
            ignore=shutil.ignore_patterns(".git", ".idea", "__pycache__", "*.pyc"),
        )
        (self.repo_root / "src").mkdir(exist_ok=True)
        (self.repo_root / "src" / "app.txt").write_text("baseline\n", encoding="utf-8")

        # Start every test from a clean workflow, even if the source repo has an active run.
        for folder in ("requirements", "cards", "bids", "discoveries"):
            directory = self.repo_root / ".railforge" / folder
            if directory.exists():
                shutil.rmtree(directory)
        self.run_cmd(["git", "init"])
        self.run_cmd(["git", "config", "user.name", "Railforge Test"])
        self.run_cmd(["git", "config", "user.email", "railforge@example.com"])
        self.run_rf("reset-runtime", "--force")
        self.run_rf("install")
        self.run_cmd(["git", "add", "."])
        self.run_cmd(["git", "commit", "--no-verify", "-m", "baseline"])

    def tearDown(self):
        self.temp_dir.cleanup()

    def run_cmd(self, command: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            command,
            cwd=self.repo_root,
            text=True,
            capture_output=True,
            check=False,
        )
        if check and result.returncode != 0:
            self.fail(
                f"Command failed: {' '.join(command)}\n"
                f"stdout:\n{result.stdout}\n"
                f"stderr:\n{result.stderr}"
            )
        return result

    def run_rf(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return self.run_cmd([sys.executable, ".railforge/bin/rf", *args], check=check)

    def write_json(self, relative_path: str, payload) -> None:
        path = self.repo_root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def write_requirement(self) -> None:
        content = textwrap.dedent(
            """\
            # REQ-001

            ## Objective

            Implement a simple local workflow.

            ## Acceptance Criteria

            - The workflow advances deterministically.

            ## Constraints

            - Use the local repository only.

            ## Non-goals

            - External services.
            """
        )
        (self.repo_root / ".railforge" / "requirements" / "REQ-001.md").write_text(content, encoding="utf-8")

    def write_card(self) -> None:
        content = textwrap.dedent(
            """\
            # CARD-001

            ## Requirements

            REQ-001

            ## Objective

            Exercise the deterministic workflow.

            ## Definition of Done

            - Requirement satisfied
            - Implementation complete
            - Tests passing
            - Review approved

            ## Risks

            - Regression in workflow enforcement.

            ## Dependencies

            None.
            """
        )
        (self.repo_root / ".railforge" / "cards" / "CARD-001.md").write_text(content, encoding="utf-8")

    def write_single_task_graph(self) -> None:
        self.write_json(
            ".railforge/runtime/tasks.json",
            {
                "card": "CARD-001",
                "tasks": [
                    {
                        "id": "TASK-001",
                        "title": "Modify the tracked source file",
                        "status": "pending",
                        "depends_on": [],
                    }
                ],
            },
        )

    def write_commands(self, *, passing: bool) -> None:
        command = 'python3 -c "print(\'ok\')"' if passing else 'python3 -c "import sys; sys.exit(1)"'
        self.write_json(
            ".railforge/config/commands.json",
            {
                "build": [],
                "lint": [],
                "unit_test": [command],
                "integration_test": [],
            },
        )

    def write_bid(self, *, extra_modify_files: list[str] | None = None) -> None:
        modify_files = ["src/app.txt"]
        if extra_modify_files:
            modify_files.extend(extra_modify_files)
        self.write_json(
            ".railforge/runtime/bid.json",
            {
                "task": "TASK-001",
                "summary": "Update the tracked source file",
                "create_files": [],
                "modify_files": modify_files,
                "delete_files": [],
                "tests_expected": [],
                "risk": "medium",
            },
        )

    def write_review(self, decision: str = "approved") -> None:
        self.write_json(
            ".railforge/runtime/review.json",
            {
                "task": "TASK-001",
                "decision": decision,
                "findings": [],
                "requirements_satisfied": decision == "approved",
            },
        )

    def advance_to_bidding(self) -> None:
        self.write_requirement()
        self.run_rf("transition", "REQUIREMENTS_PENDING", "--requirement", "REQ-001")
        self.run_rf("requirement-check")
        self.run_rf("transition", "REQUIREMENTS_VALIDATED")
        self.write_card()
        self.run_rf("transition", "PLANNING", "--card", "CARD-001")
        self.run_rf("transition", "PLAN_READY", "--card", "CARD-001")
        self.write_single_task_graph()
        self.run_rf("transition", "TASK_GRAPH_READY")
        self.run_rf("transition", "BIDDING")

    def advance_to_implementing(self) -> None:
        self.advance_to_bidding()
        self.write_bid()
        self.run_rf("bid-check")
        self.run_rf("bid-approve")
        self.run_rf("transition", "IMPLEMENTING")

    def advance_to_ready_to_commit(self) -> None:
        self.advance_to_implementing()
        (self.repo_root / "src" / "app.txt").write_text("implemented\n", encoding="utf-8")
        self.write_commands(passing=True)
        self.run_rf("transition", "VALIDATING")
        self.run_rf("validate")
        self.write_review("approved")
        self.run_rf("review-check")
        self.run_rf("complete-task")


class StateMachineTests(RepoHarnessTestCase):
    def test_cannot_skip_requirements(self):
        result = self.run_rf("transition", "PLANNING", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("INVALID_TRANSITION", result.stderr)

    def test_cannot_skip_planning(self):
        self.write_requirement()
        self.run_rf("transition", "REQUIREMENTS_PENDING", "--requirement", "REQ-001")
        self.run_rf("requirement-check")
        self.run_rf("transition", "REQUIREMENTS_VALIDATED")
        result = self.run_rf("transition", "TASK_GRAPH_READY", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("INVALID_TRANSITION", result.stderr)

    def test_cannot_implement_without_bid(self):
        self.advance_to_bidding()
        result = self.run_rf("transition", "IMPLEMENTING", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("INVALID_TRANSITION", result.stderr)

    def test_cannot_review_before_validation(self):
        self.advance_to_implementing()
        result = self.run_rf("transition", "REVIEWING", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("INVALID_TRANSITION", result.stderr)

    def test_cannot_commit_before_review(self):
        self.advance_to_implementing()
        result = self.run_rf("commit-check")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Voce tem certeza?", result.stdout)

    def test_cannot_transition_from_done_to_implementing(self):
        self.write_json(
            ".railforge/runtime/state.json",
            {
                "version": 1,
                "card": "CARD-001",
                "requirement": "REQ-001",
                "current_task": None,
                "state": "DONE",
                "run_id": "RUN-TEST",
            },
        )
        self.write_requirement()
        self.write_card()
        self.write_single_task_graph()
        result = self.run_rf("transition", "IMPLEMENTING", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("INVALID_TRANSITION", result.stderr)


class DagTests(unittest.TestCase):
    def test_reject_cycle(self):
        with self.assertRaises(RailforgeError):
            validate_task_graph(
                {
                    "card": "CARD-001",
                    "tasks": [
                        {"id": "TASK-001", "title": "A", "status": "pending", "depends_on": ["TASK-002"]},
                        {"id": "TASK-002", "title": "B", "status": "pending", "depends_on": ["TASK-001"]},
                    ],
                }
            )

    def test_reject_duplicate_id(self):
        with self.assertRaises(RailforgeError):
            validate_task_graph(
                {
                    "card": "CARD-001",
                    "tasks": [
                        {"id": "TASK-001", "title": "A", "status": "pending", "depends_on": []},
                        {"id": "TASK-001", "title": "B", "status": "pending", "depends_on": []},
                    ],
                }
            )

    def test_reject_missing_dependency(self):
        with self.assertRaises(RailforgeError):
            validate_task_graph(
                {
                    "card": "CARD-001",
                    "tasks": [
                        {"id": "TASK-001", "title": "A", "status": "pending", "depends_on": ["TASK-999"]},
                    ],
                }
            )

    def test_reject_self_dependency(self):
        with self.assertRaises(RailforgeError):
            validate_task_graph(
                {
                    "card": "CARD-001",
                    "tasks": [
                        {"id": "TASK-001", "title": "A", "status": "pending", "depends_on": ["TASK-001"]},
                    ],
                }
            )

    def test_select_first_eligible_task(self):
        task = select_next_task(
            {
                "card": "CARD-001",
                "tasks": [
                    {"id": "TASK-002", "title": "Second", "status": "pending", "depends_on": []},
                    {"id": "TASK-001", "title": "First", "status": "pending", "depends_on": []},
                ],
            }
        )
        self.assertEqual(task, "TASK-001")


class ScopeTests(RepoHarnessTestCase):
    def test_allow_bid_file(self):
        self.advance_to_implementing()
        (self.repo_root / "src" / "app.txt").write_text("updated\n", encoding="utf-8")
        result = self.run_rf("scope-check")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Scope check passed", result.stdout)

    def test_reject_unlisted_file(self):
        self.advance_to_implementing()
        (self.repo_root / "src" / "app.txt").write_text("updated\n", encoding="utf-8")
        (self.repo_root / "src" / "extra.txt").write_text("unexpected\n", encoding="utf-8")
        result = self.run_rf("scope-check", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SCOPE_VIOLATION", result.stderr)
        self.assertIn("src/extra.txt", result.stderr)

    def test_reject_parent_path(self):
        with self.assertRaises(RailforgeError):
            validate_bid(
                {
                    "task": "TASK-001",
                    "summary": "bad",
                    "create_files": ["../escape.txt"],
                    "modify_files": [],
                    "delete_files": [],
                    "tests_expected": [],
                    "risk": "low",
                },
                "TASK-001",
            )

    def test_reject_git_directory(self):
        with self.assertRaises(RailforgeError):
            validate_bid(
                {
                    "task": "TASK-001",
                    "summary": "bad",
                    "create_files": [".git/config"],
                    "modify_files": [],
                    "delete_files": [],
                    "tests_expected": [],
                    "risk": "low",
                },
                "TASK-001",
            )

    def test_reject_runtime_modification(self):
        with self.assertRaises(RailforgeError):
            validate_bid(
                {
                    "task": "TASK-001",
                    "summary": "bad",
                    "create_files": [".railforge/runtime/state.json"],
                    "modify_files": [],
                    "delete_files": [],
                    "tests_expected": [],
                    "risk": "low",
                },
                "TASK-001",
            )


class GitGateTests(RepoHarnessTestCase):
    def test_commit_warns_but_allows_during_implementation(self):
        self.advance_to_implementing()
        (self.repo_root / "src" / "app.txt").write_text("updated\n", encoding="utf-8")
        self.run_cmd(["git", "add", "."])
        result = self.run_cmd(["git", "commit", "-m", "warn only"], check=False)
        self.assertEqual(result.returncode, 0, msg=result.stderr)

    def test_commit_warns_but_allows_after_failed_validation(self):
        self.advance_to_implementing()
        (self.repo_root / "src" / "app.txt").write_text("updated\n", encoding="utf-8")
        self.write_commands(passing=False)
        self.run_rf("transition", "VALIDATING")
        self.run_rf("validate", check=False)
        self.run_cmd(["git", "add", "."])
        result = self.run_cmd(["git", "commit", "-m", "warn only"], check=False)
        self.assertEqual(result.returncode, 0, msg=result.stderr)

    def test_commit_allowed_when_ready(self):
        self.advance_to_ready_to_commit()
        self.run_cmd(["git", "add", "."])
        result = self.run_cmd(["git", "commit", "-m", "ready"], check=False)
        self.assertEqual(result.returncode, 0, msg=result.stderr)

    def test_commit_check_is_advisory_before_ready(self):
        self.advance_to_implementing()
        result = self.run_rf("commit-check")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Railforge advisory.", result.stdout)
        self.assertIn("Voce tem certeza?", result.stdout)

    def test_push_check_is_advisory_before_done(self):
        self.advance_to_implementing()
        result = self.run_rf("push-check")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Railforge advisory.", result.stdout)
        self.assertIn("Expected state: COMMITTED or DONE", result.stdout)
        self.assertIn("Voce tem certeza?", result.stdout)

    def test_push_warns_but_allows_before_done(self):
        self.advance_to_implementing()
        self.run_cmd(["git", "checkout", "-b", "codex/push-advisory"])
        result = self.run_cmd(["git", "push", "--set-upstream", "origin", "codex/push-advisory"], check=False)
        self.assertNotIn("BLOCK_PUSH", result.stderr)


class UninstallTests(RepoHarnessTestCase):
    def test_uninstall_removes_managed_files_and_hooks(self):
        result = self.run_rf("uninstall")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Railforge uninstall complete", result.stdout)
        self.assertFalse((self.repo_root / ".railforge").exists())
        self.assertFalse((self.repo_root / ".githooks").exists())
        self.assertFalse((self.repo_root / "railforge").exists())
        self.assertFalse((self.repo_root / "AGENTS.md").exists())
        hooks_path = self.run_cmd(["git", "config", "--get", "core.hooksPath"], check=False)
        self.assertNotEqual(hooks_path.stdout.strip(), ".githooks")

    def test_uninstall_keeps_non_managed_agents_file(self):
        agents_path = self.repo_root / "AGENTS.md"
        agents_path.write_text("custom instructions\n", encoding="utf-8")
        result = self.run_rf("uninstall")
        self.assertEqual(result.returncode, 0)
        self.assertTrue(agents_path.exists())


class CorruptionTests(RepoHarnessTestCase):
    def test_invalid_json(self):
        (self.repo_root / ".railforge" / "runtime" / "state.json").write_text("{invalid\n", encoding="utf-8")
        result = self.run_rf("status", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("STATE_CORRUPTED", result.stderr)

    def test_missing_state_field(self):
        self.write_json(".railforge/runtime/state.json", {"state": "IDLE"})
        result = self.run_rf("status", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("STATE_CORRUPTED", result.stderr)

    def test_unknown_state(self):
        self.write_json(
            ".railforge/runtime/state.json",
            {
                "version": 1,
                "card": None,
                "requirement": None,
                "current_task": None,
                "state": "WARP_DRIVE",
                "run_id": None,
            },
        )
        result = self.run_rf("status", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("STATE_CORRUPTED", result.stderr)

    def test_invalid_current_task(self):
        self.write_requirement()
        self.write_card()
        self.write_single_task_graph()
        self.write_json(
            ".railforge/runtime/state.json",
            {
                "version": 1,
                "card": "CARD-001",
                "requirement": "REQ-001",
                "current_task": "TASK-999",
                "state": "BIDDING",
                "run_id": "RUN-TEST",
            },
        )
        result = self.run_rf("status", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("STATE_CORRUPTED", result.stderr)

    def test_broken_audit_hash(self):
        self.write_json(
            ".railforge/runtime/state.json",
            {
                "version": 1,
                "card": None,
                "requirement": None,
                "current_task": None,
                "state": "IDLE",
                "run_id": None,
            },
        )
        (self.repo_root / ".railforge" / "runtime" / "events.jsonl").write_text(
            '{"event":"STATE_TRANSITION","hash":"broken","previous_hash":"","run":null,"timestamp":"2026-08-14T00:00:00Z"}\n',
            encoding="utf-8",
        )
        result = self.run_rf("audit-check", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("STATE_CORRUPTED", result.stderr)


if __name__ == "__main__":
    unittest.main()


class QuickModeTests(RepoHarnessTestCase):
    def write_quick_requirement(self) -> None:
        (self.repo_root / ".railforge" / "requirements" / "REQ-001.md").write_text(
            "# REQ-001\n\n## Objective\n\nTiny change.\n\n## Acceptance Criteria\n\n- It works.\n",
            encoding="utf-8",
        )

    def start_quick(self) -> None:
        self.run_rf("transition", "QUICK_PENDING", "--requirement", "REQ-001")
        self.write_quick_requirement()
        self.write_bid()

    def advance_to_quick_implementing(self) -> None:
        self.start_quick()
        self.run_rf("quick-approve")
        self.run_rf("transition", "IMPLEMENTING")

    def set_quick_config(self, quick) -> None:
        path = self.repo_root / ".railforge" / "config" / "project.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        if quick is None:
            config.pop("quick", None)
        else:
            config["quick"] = quick
        self.write_json(".railforge/config/project.json", config)

    def test_quick_flow_reaches_ready_to_commit(self):
        self.advance_to_quick_implementing()
        self.assertIn("QUICK-REQ-001", self.run_rf("status").stdout)
        (self.repo_root / "src" / "app.txt").write_text("quick\n", encoding="utf-8")
        self.write_commands(passing=True)
        self.run_rf("transition", "VALIDATING")
        self.run_rf("validate")
        self.write_review("approved")
        self.run_rf("review-check")
        self.run_rf("complete-task")
        self.assertIn("READY_TO_COMMIT", self.run_rf("status").stdout)
        self.assertIn("Commit allowed", self.run_rf("commit-check").stdout)
        self.run_rf("audit-check")
        self.assertIn("QUICK_APPROVED", (self.repo_root / ".railforge" / "runtime" / "events.jsonl").read_text())

    def test_quick_only_starts_from_idle(self):
        self.advance_to_bidding()
        result = self.run_rf("transition", "QUICK_PENDING", "--requirement", "REQ-002", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("INVALID_TRANSITION", result.stderr)

    def test_cannot_leave_quick_pending_with_plain_transition(self):
        self.start_quick()
        result = self.run_rf("transition", "BID_APPROVED", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("quick-approve", result.stderr)

    def test_quick_approve_requires_quick_pending(self):
        result = self.run_rf("quick-approve", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("QUICK_INVALID", result.stderr)

    def test_quick_requires_objective_and_acceptance_criteria(self):
        self.run_rf("transition", "QUICK_PENDING", "--requirement", "REQ-001")
        (self.repo_root / ".railforge" / "requirements" / "REQ-001.md").write_text("# REQ-001\n\n## Objective\n\nx\n")
        self.write_bid()
        result = self.run_rf("quick-approve", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("REQUIREMENT_INVALID", result.stderr)

    def test_quick_rejects_bid_over_file_limit(self):
        self.start_quick()
        self.write_bid(extra_modify_files=[f"src/extra{i}.txt" for i in range(10)])
        result = self.run_rf("quick-approve", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("QUICK_LIMIT_EXCEEDED", result.stderr)

    def test_quick_accepts_bid_at_file_limit(self):
        self.start_quick()
        self.write_bid(extra_modify_files=[f"src/extra{i}.txt" for i in range(9)])
        self.run_rf("quick-approve")

    def test_quick_rejects_open_discovery(self):
        self.start_quick()
        (self.repo_root / ".railforge" / "discoveries").mkdir(exist_ok=True)
        (self.repo_root / ".railforge" / "discoveries" / "DISC-001.md").write_text("# DISC-001\n")
        result = self.run_rf("quick-approve", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("QUICK_INVALID", result.stderr)

    def test_quick_blocks_when_line_limit_exceeded(self):
        self.set_quick_config({"max_files": 10, "max_lines": 5})
        self.advance_to_quick_implementing()
        (self.repo_root / "src" / "app.txt").write_text("line\n" * 20, encoding="utf-8")
        result = self.run_rf("transition", "VALIDATING", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("QUICK_LIMIT_EXCEEDED", result.stderr)
        self.assertIn("QUICK_LIMIT_EXCEEDED", (self.repo_root / ".railforge" / "runtime" / "events.jsonl").read_text())

    def test_quick_counts_untracked_files_in_line_limit(self):
        self.set_quick_config({"max_files": 10, "max_lines": 5})
        self.start_quick()
        self.write_bid(extra_modify_files=["src/new.txt"])
        self.run_rf("quick-approve")
        self.run_rf("transition", "IMPLEMENTING")
        (self.repo_root / "src" / "new.txt").write_text("line\n" * 20, encoding="utf-8")
        result = self.run_rf("scope-check", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("QUICK_LIMIT_EXCEEDED", result.stderr)

    def test_quick_allows_changes_within_line_limit(self):
        self.set_quick_config({"max_files": 10, "max_lines": 5})
        self.advance_to_quick_implementing()
        (self.repo_root / "src" / "app.txt").write_text("a\nb\n", encoding="utf-8")
        self.run_rf("transition", "VALIDATING")

    def test_full_flow_has_no_line_limit(self):
        self.set_quick_config({"max_files": 10, "max_lines": 5})
        self.advance_to_implementing()
        (self.repo_root / "src" / "app.txt").write_text("line\n" * 50, encoding="utf-8")
        self.run_rf("transition", "VALIDATING")

    def test_missing_quick_config_uses_defaults(self):
        self.set_quick_config(None)
        self.advance_to_quick_implementing()
        self.run_rf("scope-check")

    def test_invalid_quick_config_fails_closed(self):
        self.set_quick_config({"max_files": 0, "max_lines": 500})
        self.start_quick()
        result = self.run_rf("quick-approve", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("quick.max_files", result.stderr)


class HelpTests(RepoHarnessTestCase):
    def test_overview_groups_commands_with_summaries(self):
        for args in (("--help",), ("help",)):
            output = self.run_rf(*args).stdout
            self.assertIn("usage: rf <command> [<args>]", output)
            self.assertIn("move through the quick flow", output)
            self.assertRegex(output, r"quick-approve\s+Approve a quick run")

    def test_help_for_a_command(self):
        output = self.run_rf("help", "quick-approve").stdout
        self.assertIn("quick.max_files", output)
        self.assertIn("quick.max_lines", output)

    def test_help_for_unknown_command_fails(self):
        result = self.run_rf("help", "nope", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unknown command", result.stderr)

