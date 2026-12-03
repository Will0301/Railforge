"""Railforge workflow engine."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .audit import append_event, read_events, verify_chain
from .bids import path_within_scope, validate_bid
from .constants import (
    ACTIVE_TASK_STATES,
    BID_REQUIRED_STATES,
    CARD_STATES,
    FULL_REQUIREMENT_HEADERS,
    IGNORED_SCOPE_PREFIXES,
    QUICK_CARD_PREFIX,
    QUICK_DEFAULTS,
    QUICK_REQUIREMENT_HEADERS,
    QUICK_TASK_ID,
    REQUIREMENT_STATES,
    REVIEW_DECISIONS,
    STATES,
    TRANSITIONS,
)
from .errors import RailforgeError
from .gittools import changed_line_count, current_hooks_path, is_git_repo, modified_paths, run_git
from .io import load_json, write_json_atomic, write_text_atomic
from .lock import runtime_lock
from .tasks import all_tasks_completed, get_task, mark_task_completed, select_next_task, validate_task_graph

DEFAULT_STATE = {
    "version": 1,
    "card": None,
    "requirement": None,
    "current_task": None,
    "state": "IDLE",
    "run_id": None,
}

DEFAULT_TASKS = {"card": None, "tasks": []}
DEFAULT_BID = {
    "task": None,
    "summary": "",
    "create_files": [],
    "modify_files": [],
    "delete_files": [],
    "tests_expected": [],
    "risk": "low",
}
DEFAULT_VALIDATION = {"task": None, "passed": False, "checks": {}}
DEFAULT_REVIEW = {
    "task": None,
    "decision": "pending",
    "findings": [],
    "requirements_satisfied": False,
}
DEFAULT_PROJECT = {
    "version": 1,
    "scope": {"always_allowed": [".railforge/discoveries/"]},
    "git": {"require_done_before_push": True},
    "quick": dict(QUICK_DEFAULTS),
}
DEFAULT_WORKFLOW = {"version": 1, "name": "railforge-mvp", "single_active_task": True, "fail_closed": True}
DEFAULT_COMMANDS = {"build": [], "lint": [], "unit_test": [], "integration_test": []}
MANAGED_AGENTS_CONTENT = """This repository uses Railforge.

Before making any development change:

1. Read `.railforge/PRINCIPLES.md`.
2. Execute `.railforge/bin/rf status`.
3. Read the rules associated with the current state.
4. Never modify `.railforge/runtime/state.json` manually.
5. Never skip workflow states.
6. Never implement outside the active task.
7. Never expand scope silently.
8. Never commit unless Railforge reports `READY_TO_COMMIT`.
9. Use `.railforge/bin/rf` for workflow transitions.
10. If requirements are ambiguous, create a discovery and stop implementation.

NEVER edit files under `.railforge/runtime` directly.

State changes must be performed using the Railforge CLI.
"""

REQUIRED_DIRS = (
    ".railforge/bin",
    ".railforge/config",
    ".railforge/rules",
    ".railforge/templates",
    ".railforge/requirements",
    ".railforge/cards",
    ".railforge/bids",
    ".railforge/discoveries",
    ".railforge/runtime",
    ".railforge/integrations/codex",
    ".githooks",
)


@dataclass(frozen=True)
class Paths:
    root: Path
    railforge: Path
    runtime: Path
    config: Path
    requirements: Path
    cards: Path
    bids: Path
    discoveries: Path
    hooks: Path


class Railforge:
    def __init__(self, root: Path):
        self.paths = Paths(
            root=root,
            railforge=root / ".railforge",
            runtime=root / ".railforge" / "runtime",
            config=root / ".railforge" / "config",
            requirements=root / ".railforge" / "requirements",
            cards=root / ".railforge" / "cards",
            bids=root / ".railforge" / "bids",
            discoveries=root / ".railforge" / "discoveries",
            hooks=root / ".githooks",
        )

    @property
    def state_path(self) -> Path:
        return self.paths.runtime / "state.json"

    @property
    def tasks_path(self) -> Path:
        return self.paths.runtime / "tasks.json"

    @property
    def bid_path(self) -> Path:
        return self.paths.runtime / "bid.json"

    @property
    def validation_path(self) -> Path:
        return self.paths.runtime / "validation.json"

    @property
    def review_path(self) -> Path:
        return self.paths.runtime / "review.json"

    @property
    def events_path(self) -> Path:
        return self.paths.runtime / "events.jsonl"

    @property
    def lock_path(self) -> Path:
        return self.paths.runtime / ".lock"

    def ensure_layout(self) -> None:
        for relative in REQUIRED_DIRS:
            (self.paths.root / relative).mkdir(parents=True, exist_ok=True)

        self._write_default_json_if_missing(self.state_path, DEFAULT_STATE)
        self._write_default_json_if_missing(self.tasks_path, DEFAULT_TASKS)
        self._write_default_json_if_missing(self.bid_path, DEFAULT_BID)
        self._write_default_json_if_missing(self.validation_path, DEFAULT_VALIDATION)
        self._write_default_json_if_missing(self.review_path, DEFAULT_REVIEW)
        self._write_default_json_if_missing(self.paths.config / "project.json", DEFAULT_PROJECT)
        self._write_default_json_if_missing(self.paths.config / "workflow.json", DEFAULT_WORKFLOW)
        self._write_default_json_if_missing(self.paths.config / "commands.json", DEFAULT_COMMANDS)
        if not self.events_path.exists():
            write_text_atomic(self.events_path, "")

    def install(self) -> str:
        if shutil.which("git") is None:
            raise RailforgeError("DEPENDENCY_MISSING", "git is required")
        if sys.version_info < (3, 9):
            raise RailforgeError("DEPENDENCY_MISSING", "Python 3.9+ is required")

        self.ensure_layout()
        if not is_git_repo(self.paths.root):
            raise RailforgeError("GIT_ERROR", "Railforge install requires a git repository")

        run_git(self.paths.root, "config", "core.hooksPath", ".githooks")
        self.doctor()
        return (
            f"Railforge {__version__}\n"
            "Install complete.\n"
            "Next steps:\n"
            "1. Review .railforge/PRINCIPLES.md\n"
            "2. Run ./.railforge/bin/rf status\n"
            "3. Start with REQUIREMENTS_PENDING"
        )

    def uninstall(self) -> str:
        if is_git_repo(self.paths.root) and current_hooks_path(self.paths.root) == ".githooks":
            run_git(self.paths.root, "config", "--unset", "core.hooksPath", check=False)

        removed: list[str] = []
        for relative in (".railforge", ".githooks", "railforge"):
            path = self.paths.root / relative
            if path.exists():
                shutil.rmtree(path)
                removed.append(relative)

        tests_dir = self.paths.root / "tests"
        test_file = tests_dir / "test_railforge.py"
        if test_file.exists():
            test_file.unlink()
            removed.append("tests/test_railforge.py")
        if tests_dir.exists() and not any(tests_dir.iterdir()):
            tests_dir.rmdir()
            removed.append("tests/")

        agents_path = self.paths.root / "AGENTS.md"
        if agents_path.exists() and agents_path.read_text(encoding="utf-8").strip() == MANAGED_AGENTS_CONTENT.strip():
            agents_path.unlink()
            removed.append("AGENTS.md")

        if not removed:
            return "Railforge uninstall found no managed files to remove."

        return "Railforge uninstall complete.\nRemoved:\n" + "\n".join(f"- {item}" for item in removed)

    def init(self) -> str:
        self.ensure_layout()
        return "Railforge layout initialized."

    def status(self) -> str:
        self.integrity_check()
        state = self.load_state()
        tasks = self.load_tasks()

        lines = ["Railforge", "", f"Card: {state['card']}", f"Requirement: {state['requirement']}", "", "State:", state["state"], "", "Task:"]
        lines.append(str(state["current_task"]))
        lines.append("")
        lines.append("Dependencies:")
        if state["current_task"]:
            task = get_task(tasks, state["current_task"])
            if task["depends_on"]:
                for dependency in task["depends_on"]:
                    dep_task = get_task(tasks, dependency)
                    marker = "✓" if dep_task["status"] == "completed" else " "
                    lines.append(f"{dependency} {marker}".rstrip())
            else:
                lines.append("None")
        else:
            lines.append("None")

        lines.extend(["", "Bid:"])
        bid = self.load_bid()
        bid_ok = self._bid_matches_state(state, bid)
        lines.append(f"approved {'✓' if bid_ok else 'x'}")
        lines.extend(["", "Scope:"])
        allowed = self._allowed_scope_paths()
        lines.append(f"{len(allowed)} files allowed")
        lines.extend(["", "Next allowed state:"])
        next_states = TRANSITIONS[state["state"]]
        lines.append(", ".join(next_states) if next_states else "None")
        return "\n".join(lines)

    def doctor(self) -> str:
        self.ensure_layout()
        checks: list[tuple[str, bool]] = []
        checks.append(("Git repository", is_git_repo(self.paths.root)))
        checks.append(("AGENTS.md", (self.paths.root / "AGENTS.md").exists()))
        checks.append(("Railforge structure", all((self.paths.root / relative).exists() for relative in REQUIRED_DIRS)))

        state_ok = self._safe_check(self._validate_state_only)
        checks.append(("state.json", state_ok))

        graph_ok = self._safe_check(self.graph_check)
        checks.append(("task graph", graph_ok))

        hooks_ok = current_hooks_path(self.paths.root) == ".githooks"
        checks.append(("Git hooks", hooks_ok))

        commands_ok = self._safe_check(self._validate_commands_config)
        checks.append(("commands config", commands_ok))

        checks.append(("quick limits", self._safe_check(self._quick_limits)))

        audit_ok = self._safe_check(self.audit_check)
        checks.append(("audit chain", audit_ok))

        failures = [label for label, passed in checks if not passed]
        lines = [f"{label:<26} {'✓' if passed else 'x'}" for label, passed in checks]
        output = "\n".join(lines)
        if failures:
            raise RailforgeError("DOCTOR_FAILED", output)
        return output

    def repair(self) -> str:
        recommendations = []
        if not is_git_repo(self.paths.root):
            recommendations.append("- Initialize or restore the git repository.")
        if not (self.paths.root / "AGENTS.md").exists():
            recommendations.append("- Restore AGENTS.md from the Railforge skeleton.")
        try:
            self.integrity_check()
        except RailforgeError as exc:
            recommendations.append(f"- Resolve integrity error: {exc}")
        if current_hooks_path(self.paths.root) != ".githooks":
            recommendations.append("- Run `./.railforge/bin/rf install` to configure local hooks.")
        if not recommendations:
            recommendations.append("- No repair actions recommended.")
        return "Railforge repair recommendations:\n" + "\n".join(recommendations)

    def next_task(self) -> str | None:
        self.integrity_check()
        return select_next_task(self.load_tasks())

    def requirement_check(self) -> str:
        self.integrity_check()
        state = self.load_state()
        requirement_id = state["requirement"]
        if not requirement_id:
            raise RailforgeError("REQUIREMENT_INVALID", "No active requirement in state")
        path = self.paths.requirements / f"{requirement_id}.md"
        if not path.exists():
            raise RailforgeError("REQUIREMENT_INVALID", f"Missing requirement file: {path}")
        content = path.read_text(encoding="utf-8")
        headers = QUICK_REQUIREMENT_HEADERS if state["state"] == "QUICK_PENDING" else FULL_REQUIREMENT_HEADERS
        for header in headers:
            if header not in content:
                raise RailforgeError("REQUIREMENT_INVALID", f"Missing requirement section: {header}")
        return f"Requirement {requirement_id} is valid."

    def graph_check(self) -> str:
        tasks = self.load_tasks()
        validate_task_graph(tasks)
        state = self.load_state()
        if state["card"] and tasks.get("card") != state["card"]:
            raise RailforgeError("TASK_GRAPH_INVALID", "Task graph card must match state.card")
        return "Task graph is valid."

    def bid_check(self) -> str:
        self.integrity_check()
        state = self.load_state()
        if state["state"] != "BIDDING":
            raise RailforgeError("BID_INVALID", "Bid checks are only allowed in BIDDING")
        allowed = validate_bid(self.load_bid(), state["current_task"])
        return "Bid is valid.\nAllowed paths:\n" + "\n".join(allowed or ["(none)"])

    def bid_approve(self) -> str:
        with runtime_lock(self.lock_path):
            self.integrity_check()
            state = self.load_state()
            if state["state"] != "BIDDING":
                raise RailforgeError("BID_INVALID", "Bid approval requires BIDDING")
            bid = self.load_bid()
            allowed = validate_bid(bid, state["current_task"])
            self._apply_transition(state, "BID_APPROVED")
            self._append_event("BID_APPROVED", task=state["current_task"], files=allowed)
        return "Bid approved."

    def quick_approve(self) -> str:
        with runtime_lock(self.lock_path):
            self.integrity_check()
            state = self.load_state()
            if state["state"] != "QUICK_PENDING":
                raise RailforgeError("QUICK_INVALID", "Quick approval requires QUICK_PENDING")
            self.requirement_check()

            open_discoveries = sorted(
                path.name for path in self.paths.discoveries.iterdir() if path.is_file() and path.name != ".gitkeep"
            )
            if open_discoveries:
                raise RailforgeError(
                    "QUICK_INVALID",
                    "Quick mode requires no open discoveries; use the full flow: " + ", ".join(open_discoveries),
                )

            limits = self._quick_limits()
            allowed = validate_bid(self.load_bid(), QUICK_TASK_ID)
            if len(allowed) > limits["max_files"]:
                raise RailforgeError(
                    "QUICK_LIMIT_EXCEEDED",
                    f"Bid lists {len(allowed)} files; quick mode allows {limits['max_files']}. Use the full flow.",
                )

            requirement = state["requirement"]
            card_id = f"{QUICK_CARD_PREFIX}{requirement}"
            write_text_atomic(
                self.paths.cards / f"{card_id}.md",
                f"# {card_id}\n\n## Requirements\n\n{requirement}\n\n## Objective\n\nQuick run for {requirement}.\n\n"
                "## Definition of Done\n\n- Requirement satisfied\n- Validation passed\n- Review approved\n\n"
                "## Risks\n\n- Bounded by quick limits.\n\n## Dependencies\n\nNone.\n",
            )
            write_json_atomic(
                self.tasks_path,
                {
                    "card": card_id,
                    "tasks": [{"id": QUICK_TASK_ID, "title": f"Quick {requirement}", "status": "pending", "depends_on": []}],
                },
            )
            self._write_state({**state, "card": card_id, "current_task": QUICK_TASK_ID, "state": "BID_APPROVED"})
            self._append_event("STATE_TRANSITION", from_state="QUICK_PENDING", to="BID_APPROVED", task=QUICK_TASK_ID)
            self._append_event("QUICK_APPROVED", task=QUICK_TASK_ID, files=allowed)
        return "Quick run approved."

    def scope_check(self) -> str:
        self.integrity_check()
        state = self.load_state()
        if state["state"] not in {"IMPLEMENTING", "VALIDATING", "VALIDATION_FAILED", "REVIEWING", "REVIEW_FAILED", "TASK_COMPLETED", "READY_TO_COMMIT"}:
            raise RailforgeError("SCOPE_VIOLATION", "Scope checks require an implementation context")
        bid = self.load_bid()
        allowed_paths = set(validate_bid(bid, bid["task"]))
        always_allowed = self.load_project().get("scope", {}).get("always_allowed", [])

        violations = []
        for path in sorted(modified_paths(self.paths.root)):
            if not path_within_scope(path, allowed_paths, always_allowed):
                violations.append(path)

        if violations:
            self._append_event("SCOPE_VIOLATION", task=state["current_task"], files=violations)
            raise RailforgeError("SCOPE_VIOLATION", ", ".join(violations))
        if self._is_quick(state):
            max_lines = self._quick_limits()["max_lines"]
            changed = changed_line_count(self.paths.root, IGNORED_SCOPE_PREFIXES)
            if changed > max_lines:
                self._append_event("QUICK_LIMIT_EXCEEDED", task=state["current_task"], lines=changed, max_lines=max_lines)
                raise RailforgeError(
                    "QUICK_LIMIT_EXCEEDED",
                    f"{changed} lines changed; quick mode allows {max_lines}. Block this run and use the full flow.",
                )
        return "Scope check passed."

    def validate(self) -> str:
        with runtime_lock(self.lock_path):
            self.integrity_check()
            state = self.load_state()
            if state["state"] != "VALIDATING":
                raise RailforgeError("VALIDATION_FAILED", "Run `rf transition VALIDATING` before validate")

            checks = {}
            self.scope_check()
            checks["scope"] = "passed"

            commands = self.load_commands()
            for gate in ("build", "lint", "unit_test", "integration_test"):
                gate_commands = commands.get(gate, [])
                if not gate_commands:
                    checks[gate] = "skipped"
                    continue
                for command in gate_commands:
                    self._append_event("COMMAND_STARTED", task=state["current_task"], command=command, gate=gate)
                    result = subprocess.run(
                        command,
                        cwd=self.paths.root,
                        shell=True,
                        text=True,
                        capture_output=True,
                        check=False,
                    )
                    self._append_event(
                        "COMMAND_FINISHED",
                        task=state["current_task"],
                        command=command,
                        gate=gate,
                        exit_code=result.returncode,
                    )
                    if result.returncode != 0:
                        checks[gate] = "failed"
                        validation = {
                            "task": state["current_task"],
                            "passed": False,
                            "checks": checks,
                            "failed_command": command,
                            "stdout": result.stdout,
                            "stderr": result.stderr,
                        }
                        write_json_atomic(self.validation_path, validation)
                        self._apply_transition(state, "VALIDATION_FAILED")
                        self._append_event("VALIDATION_FAILED", task=state["current_task"], gate=gate, command=command)
                        raise RailforgeError(
                            "VALIDATION_FAILED",
                            result.stderr.strip() or result.stdout.strip() or f"{gate} failed",
                        )
                checks[gate] = "passed"

            validation = {"task": state["current_task"], "passed": True, "checks": checks}
            write_json_atomic(self.validation_path, validation)
            self._apply_transition(state, "REVIEWING")
        return "Validation passed."

    def review_check(self) -> str:
        with runtime_lock(self.lock_path):
            self.integrity_check()
            state = self.load_state()
            if state["state"] != "REVIEWING":
                raise RailforgeError("REVIEW_INVALID", "Review checks require REVIEWING")

            review = self.load_review()
            if review.get("task") != state["current_task"]:
                raise RailforgeError("REVIEW_INVALID", "Review task must match current_task")
            if review.get("decision") not in REVIEW_DECISIONS:
                raise RailforgeError("REVIEW_INVALID", "Review decision must be approved or rejected")
            if not isinstance(review.get("findings"), list):
                raise RailforgeError("REVIEW_INVALID", "Review findings must be a list")
            if not isinstance(review.get("requirements_satisfied"), bool):
                raise RailforgeError("REVIEW_INVALID", "requirements_satisfied must be boolean")

            target = "TASK_COMPLETED" if review["decision"] == "approved" else "REVIEW_FAILED"
            self._apply_transition(state, target)
        return "Review approved." if self.load_state()["state"] == "TASK_COMPLETED" else "Review rejected."

    def complete_task(self) -> str:
        with runtime_lock(self.lock_path):
            self.integrity_check()
            state = self.load_state()
            if state["state"] != "TASK_COMPLETED":
                raise RailforgeError("TASK_NOT_COMPLETED", "complete-task requires TASK_COMPLETED")

            tasks = mark_task_completed(self.load_tasks(), state["current_task"])
            write_json_atomic(self.tasks_path, tasks)
            self._append_event("TASK_COMPLETED", task=state["current_task"])

            next_task = select_next_task(tasks)
            state["current_task"] = next_task
            if next_task:
                self._reset_runtime_artifacts()
                self._write_state({**state, "state": "BIDDING"})
                self._append_event("TASK_SELECTED", task=next_task)
                return f"Task completed. Next task: {next_task}"

            self._write_state({**state, "state": "READY_TO_COMMIT", "current_task": None})
            self._append_event("COMMIT_AUTHORIZED", task=None)
            return "Task completed. Workflow is READY_TO_COMMIT."

    def commit_check(self) -> str:
        self.integrity_check()
        try:
            self._require_commit_ready()
        except RailforgeError:
            state = self.load_state()
            lines = [
                "Railforge advisory.",
                f"Current state: {state['state']}",
                "Expected state: READY_TO_COMMIT",
                "Voce tem certeza?",
                "Recommended next step:",
                "./.railforge/bin/rf status",
            ]
            return "\n".join(lines)
        return "Commit allowed. Railforge is READY_TO_COMMIT."

    def push_check(self) -> str:
        self.integrity_check()
        try:
            self._require_push_ready()
        except RailforgeError:
            state = self.load_state()
            lines = [
                "Railforge advisory.",
                f"Current state: {state['state']}",
                "Expected state: COMMITTED or DONE",
                "Voce tem certeza?",
                "Recommended next step:",
                "./.railforge/bin/rf status",
            ]
            return "\n".join(lines)
        return "Push allowed. Railforge is COMMITTED or DONE."

    def audit(self) -> str:
        self.integrity_check()
        events = read_events(self.events_path)
        if not events:
            return "No audit events recorded."
        lines = []
        for event in events:
            lines.append(
                f"{event['timestamp']} {event.get('event')} "
                f"{event.get('from', '')} {event.get('to', '')}".strip()
            )
        return "\n".join(lines)

    def audit_check(self) -> str:
        verify_chain(self.events_path)
        return "Audit chain is valid."

    def reset_runtime(self, *, force: bool = False) -> str:
        if not force:
            raise RailforgeError("RESET_DENIED", "Use --force to reset runtime")
        with runtime_lock(self.lock_path):
            self.ensure_layout()
            self._write_state(DEFAULT_STATE)
            write_json_atomic(self.tasks_path, DEFAULT_TASKS)
            write_json_atomic(self.bid_path, DEFAULT_BID)
            write_json_atomic(self.validation_path, DEFAULT_VALIDATION)
            write_json_atomic(self.review_path, DEFAULT_REVIEW)
            write_text_atomic(self.events_path, "")
        return "Runtime reset to initial state."

    def transition(self, target: str, *, requirement: str | None = None, card: str | None = None) -> str:
        with runtime_lock(self.lock_path):
            self.integrity_check()
            state = self.load_state()
            current = state["state"]
            if target not in STATES:
                raise RailforgeError("INVALID_STATE", f"Unknown target state: {target}")
            if target not in TRANSITIONS.get(current, []):
                raise RailforgeError("INVALID_TRANSITION", f"{current} -> {target} is not allowed")
            self._run_transition_guard(state, target, requirement=requirement, card=card)

            updated = dict(state)
            if current == "IDLE" and target in {"REQUIREMENTS_PENDING", "QUICK_PENDING"}:
                if not requirement:
                    raise RailforgeError("INVALID_TRANSITION", "Starting requirements requires --requirement")
                updated["requirement"] = requirement
                updated["run_id"] = state["run_id"] or self._new_run_id()
            elif current == "REQUIREMENTS_VALIDATED" and target == "PLANNING" and card:
                updated["card"] = card
            elif current == "PLANNING" and target == "PLAN_READY":
                updated["card"] = card or state["card"]
            elif current == "TASK_GRAPH_READY" and target == "BIDDING":
                next_task = select_next_task(self.load_tasks())
                if not next_task:
                    raise RailforgeError("TASK_NOT_FOUND", "No eligible task available")
                updated["current_task"] = next_task
            elif current in {"VALIDATION_FAILED", "REVIEW_FAILED"} and target == "BIDDING":
                self._reset_runtime_artifacts()
            elif current == "TASK_COMPLETED" and target == "READY_TO_COMMIT":
                updated["current_task"] = None
            updated["state"] = target

            self._write_state(updated)
            self._append_event("STATE_TRANSITION", from_state=current, to=target, task=updated["current_task"])
            if current == "TASK_GRAPH_READY" and target == "BIDDING":
                self._append_event("TASK_SELECTED", task=updated["current_task"])
        return f"Transitioned to {target}."

    def integrity_check(self) -> None:
        self.ensure_layout()
        self._validate_state_only()
        try:
            validate_task_graph(self.load_tasks())
        except RailforgeError as exc:
            raise RailforgeError("STATE_CORRUPTED", str(exc)) from exc
        self._validate_commands_config()
        verify_chain(self.events_path)

        state = self.load_state()
        if state["requirement"]:
            path = self.paths.requirements / f"{state['requirement']}.md"
            if not path.exists():
                raise RailforgeError("STATE_CORRUPTED", f"Missing active requirement file: {path}")
        if state["card"]:
            path = self.paths.cards / f"{state['card']}.md"
            if not path.exists():
                raise RailforgeError("STATE_CORRUPTED", f"Missing active card file: {path}")
        if state["current_task"]:
            try:
                get_task(self.load_tasks(), state["current_task"])
            except RailforgeError as exc:
                raise RailforgeError("STATE_CORRUPTED", f"Invalid current task: {state['current_task']}") from exc
        if state["state"] in BID_REQUIRED_STATES:
            try:
                validate_bid(self.load_bid(), state["current_task"])
            except RailforgeError as exc:
                raise RailforgeError("STATE_CORRUPTED", str(exc)) from exc

    def load_state(self) -> dict:
        return load_json(self.state_path, name="state.json")

    def load_tasks(self) -> dict:
        return load_json(self.tasks_path, name="tasks.json")

    def load_bid(self) -> dict:
        return load_json(self.bid_path, name="bid.json")

    def load_validation(self) -> dict:
        return load_json(self.validation_path, name="validation.json")

    def load_review(self) -> dict:
        return load_json(self.review_path, name="review.json")

    def load_project(self) -> dict:
        return load_json(self.paths.config / "project.json", name="project.json")

    def load_commands(self) -> dict:
        return load_json(self.paths.config / "commands.json", name="commands.json")

    def _validate_state_only(self) -> None:
        state = self.load_state()
        required = {"version", "card", "requirement", "current_task", "state", "run_id"}
        if not isinstance(state, dict) or set(state) != required:
            raise RailforgeError("STATE_CORRUPTED", "state.json has invalid shape")
        if state["state"] not in STATES:
            raise RailforgeError("STATE_CORRUPTED", f"Unknown state: {state['state']}")
        if state["state"] in REQUIREMENT_STATES and not state["requirement"]:
            raise RailforgeError("STATE_CORRUPTED", "Active requirement is required in this state")
        if state["state"] in CARD_STATES and not state["card"]:
            raise RailforgeError("STATE_CORRUPTED", "Active card is required in this state")
        if state["state"] in ACTIVE_TASK_STATES and not state["current_task"]:
            raise RailforgeError("STATE_CORRUPTED", "Active task is required in this state")
        if state["state"] in {"READY_TO_COMMIT", "COMMITTED", "DONE"} and state["current_task"] is not None:
            raise RailforgeError("STATE_CORRUPTED", "current_task must be null after task completion")

    def _validate_commands_config(self) -> None:
        commands = self.load_commands()
        if not isinstance(commands, dict):
            raise RailforgeError("STATE_CORRUPTED", "commands.json must be an object")
        for key in ("build", "lint", "unit_test", "integration_test"):
            value = commands.get(key)
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise RailforgeError("STATE_CORRUPTED", f"commands.{key} must be a list of strings")

    def _run_transition_guard(self, state: dict, target: str, *, requirement: str | None, card: str | None) -> None:
        current = state["state"]
        if current == "QUICK_PENDING" and target == "BID_APPROVED":
            raise RailforgeError("INVALID_TRANSITION", "Use `rf quick-approve` to leave QUICK_PENDING")
        if current == "IDLE" and target in {"REQUIREMENTS_PENDING", "QUICK_PENDING"}:
            if not requirement:
                raise RailforgeError("INVALID_TRANSITION", "Requirement id is required")
            return
        if current == "REQUIREMENTS_PENDING" and target == "REQUIREMENTS_VALIDATED":
            self.requirement_check()
            return
        if current == "PLANNING" and target == "PLAN_READY":
            card_id = card or state["card"]
            if not card_id:
                raise RailforgeError("INVALID_TRANSITION", "PLAN_READY requires --card or state.card")
            card_path = self.paths.cards / f"{card_id}.md"
            if not card_path.exists():
                raise RailforgeError("INVALID_TRANSITION", f"Missing card file: {card_path}")
            content = card_path.read_text(encoding="utf-8")
            for header in ("## Requirements", "## Objective", "## Definition of Done", "## Risks", "## Dependencies"):
                if header not in content:
                    raise RailforgeError("INVALID_TRANSITION", f"Missing card section: {header}")
            return
        if current == "PLAN_READY" and target == "TASK_GRAPH_READY":
            self.graph_check()
            return
        if current == "TASK_GRAPH_READY" and target == "BIDDING":
            next_task = select_next_task(self.load_tasks())
            if not next_task:
                raise RailforgeError("TASK_NOT_FOUND", "No eligible task available")
            return
        if current == "BIDDING" and target == "BID_APPROVED":
            validate_bid(self.load_bid(), state["current_task"])
            return
        if current == "BID_APPROVED" and target == "IMPLEMENTING":
            validate_bid(self.load_bid(), state["current_task"])
            return
        if current == "IMPLEMENTING" and target == "VALIDATING":
            self.scope_check()
            return
        if current == "VALIDATING" and target == "REVIEWING":
            validation = self.load_validation()
            if validation.get("task") != state["current_task"] or not validation.get("passed"):
                raise RailforgeError("INVALID_TRANSITION", "Passing validation.json is required")
            return
        if current == "VALIDATING" and target == "VALIDATION_FAILED":
            validation = self.load_validation()
            if validation.get("task") != state["current_task"] or validation.get("passed") is not False:
                raise RailforgeError("INVALID_TRANSITION", "Failed validation.json is required")
            return
        if current == "REVIEWING" and target == "TASK_COMPLETED":
            review = self.load_review()
            if review.get("task") != state["current_task"] or review.get("decision") != "approved":
                raise RailforgeError("INVALID_TRANSITION", "Approved review.json is required")
            return
        if current == "REVIEWING" and target == "REVIEW_FAILED":
            review = self.load_review()
            if review.get("task") != state["current_task"] or review.get("decision") != "rejected":
                raise RailforgeError("INVALID_TRANSITION", "Rejected review.json is required")
            return
        if current == "TASK_COMPLETED" and target == "BIDDING":
            if not select_next_task(self.load_tasks()):
                raise RailforgeError("INVALID_TRANSITION", "No next task is eligible")
            return
        if current == "TASK_COMPLETED" and target == "READY_TO_COMMIT":
            if not all_tasks_completed(mark_task_completed(self.load_tasks(), state["current_task"])):
                raise RailforgeError("INVALID_TRANSITION", "All tasks must be completed before commit")
            return
        if current == "READY_TO_COMMIT" and target == "COMMITTED":
            self._require_commit_ready()
            return

    def _append_event(self, event_name: str, **payload) -> None:
        event = {
            "run": self.load_state()["run_id"],
            "event": event_name,
        }
        if "from_state" in payload:
            event["from"] = payload.pop("from_state")
        event.update(payload)
        append_event(self.events_path, event)

    def _allowed_scope_paths(self) -> list[str]:
        bid = self.load_bid()
        if bid.get("task") is None:
            return []
        try:
            return validate_bid(bid, bid["task"])
        except RailforgeError:
            return []

    def _is_quick(self, state: dict) -> bool:
        return bool(state["card"] and state["card"].startswith(QUICK_CARD_PREFIX))

    def _quick_limits(self) -> dict:
        config = self.load_project().get("quick", {})
        if not isinstance(config, dict):
            raise RailforgeError("STATE_CORRUPTED", "project.json quick must be an object")
        limits = {}
        for key, default in QUICK_DEFAULTS.items():
            value = config.get(key, default)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise RailforgeError("STATE_CORRUPTED", f"quick.{key} must be a positive integer")
            limits[key] = value
        return limits

    def _bid_matches_state(self, state: dict, bid: dict) -> bool:
        return bool(state["current_task"] and bid.get("task") == state["current_task"])

    def _write_default_json_if_missing(self, path: Path, data: dict) -> None:
        if not path.exists():
            write_json_atomic(path, data)

    def _write_state(self, state: dict) -> None:
        write_json_atomic(self.state_path, state)

    def _apply_transition(self, state: dict, target: str) -> None:
        current = state["state"]
        if target not in TRANSITIONS.get(current, []):
            raise RailforgeError("INVALID_TRANSITION", f"{current} -> {target} is not allowed")
        updated = dict(state)
        updated["state"] = target
        self._write_state(updated)
        self._append_event("STATE_TRANSITION", from_state=current, to=target, task=updated["current_task"])

    def _reset_runtime_artifacts(self) -> None:
        write_json_atomic(self.bid_path, DEFAULT_BID)
        write_json_atomic(self.validation_path, DEFAULT_VALIDATION)
        write_json_atomic(self.review_path, DEFAULT_REVIEW)

    def _safe_check(self, func) -> bool:
        try:
            func()
        except RailforgeError:
            return False
        return True

    def _require_commit_ready(self) -> None:
        state = self.load_state()
        if state["state"] != "READY_TO_COMMIT":
            raise RailforgeError("BLOCK_COMMIT", "state must be READY_TO_COMMIT")
        if not all_tasks_completed(self.load_tasks()):
            raise RailforgeError("BLOCK_COMMIT", "all tasks must be completed")
        self.scope_check()

    def _require_push_ready(self) -> None:
        state = self.load_state()
        config = self.load_project()
        if state["state"] in {"BLOCKED", "IMPLEMENTING", "VALIDATING", "VALIDATION_FAILED", "REVIEWING", "REVIEW_FAILED"}:
            raise RailforgeError("BLOCK_PUSH", f"push forbidden in state {state['state']}")
        if config.get("git", {}).get("require_done_before_push", True) and state["state"] not in {"COMMITTED", "DONE"}:
            raise RailforgeError("BLOCK_PUSH", "push requires COMMITTED or DONE")

    def _new_run_id(self) -> str:
        existing = self.load_state().get("run_id")
        if existing:
            return existing
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        return f"RUN-{stamp}"
