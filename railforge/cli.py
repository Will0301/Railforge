"""Command line interface for Railforge."""

from __future__ import annotations

import argparse
import json
import sys

from .errors import RailforgeError
from .repo import find_repo_root
from .workflow import Railforge


COMMAND_GROUPS = (
    (
        "set up a repository",
        (
            ("install", "Create the Railforge layout and configure git hooks"),
            ("init", "Create the Railforge layout without touching git config"),
            ("uninstall", "Remove Railforge managed files and hooks"),
            ("doctor", "Check that the installation is healthy"),
            ("repair", "Suggest fixes for a broken installation"),
        ),
    ),
    (
        "inspect the workflow",
        (
            ("status", "Show the current state, task, bid and allowed next states"),
            ("next", "Show the next eligible task"),
            ("audit", "List the recorded workflow events"),
            ("audit-check", "Verify the audit log hash chain"),
        ),
    ),
    (
        "move through the full flow",
        (
            ("transition", "Move to the next state: transition <STATE> [--requirement ID] [--card ID]"),
            ("requirement-check", "Validate the active requirement document"),
            ("graph-check", "Validate the task graph"),
            ("bid-check", "Validate the bid for the current task"),
            ("bid-approve", "Approve the bid and move to BID_APPROVED"),
        ),
    ),
    (
        "move through the quick flow (small changes)",
        (
            (
                "quick-approve",
                "Approve a quick run: needs a compact requirement and a bid within "
                "quick.max_files; quick.max_lines is enforced by scope-check",
            ),
        ),
    ),
    (
        "implement and verify",
        (
            ("scope-check", "Fail if files outside the bid changed (and quick limits in a quick run)"),
            ("validate", "Run scope check and the configured quality gates"),
            ("review-check", "Validate review.json and apply its decision"),
            ("complete-task", "Close the task; READY_TO_COMMIT when none is left"),
        ),
    ),
    (
        "git gates",
        (
            ("commit-check", "Tell whether a commit is allowed (READY_TO_COMMIT)"),
            ("push-check", "Tell whether a push is allowed (COMMITTED or DONE)"),
        ),
    ),
    (
        "recover",
        (("reset-runtime", "Reset runtime state to IDLE (requires --force)"),),
    ),
    ("get help", (("help", "Show help for a command: help [<command>]"),)),
)

SUMMARIES = {name: summary for _, commands in COMMAND_GROUPS for name, summary in commands}


def _overview() -> str:
    lines = ["usage: rf <command> [<args>]", "", "Railforge: workflow-controlled development inside your repository.", ""]
    for title, commands in COMMAND_GROUPS:
        lines.append(f"{title}")
        for name, summary in commands:
            lines.append(f"   {name:<20}{summary}")
        lines.append("")
    lines.append("See 'rf help <command>' to read about a specific command.")
    return "\n".join(lines)


class _RailforgeParser(argparse.ArgumentParser):
    def format_help(self) -> str:
        if self.prog == "rf":
            return _overview() + "\n"
        return super().format_help()


def build_parser() -> argparse.ArgumentParser:
    parser = _RailforgeParser(prog="rf", add_help=True)
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="<command>", parser_class=argparse.ArgumentParser)

    def add(name: str) -> argparse.ArgumentParser:
        return subparsers.add_parser(name, help=SUMMARIES[name], description=SUMMARIES[name])

    for name in (
        "install",
        "uninstall",
        "init",
        "status",
        "doctor",
        "requirement-check",
        "graph-check",
        "bid-check",
        "bid-approve",
        "quick-approve",
        "scope-check",
        "validate",
        "review-check",
        "complete-task",
        "commit-check",
        "push-check",
        "audit",
        "audit-check",
        "repair",
    ):
        add(name)

    next_parser = add("next")
    next_parser.add_argument("--json", action="store_true", dest="as_json", help="print the task as JSON")

    transition = add("transition")
    transition.add_argument("target", help="target state, for example REQUIREMENTS_PENDING")
    transition.add_argument("--requirement", help="requirement id, needed when leaving IDLE")
    transition.add_argument("--card", help="card id, needed when entering PLANNING or PLAN_READY")

    reset = add("reset-runtime")
    reset.add_argument("--force", action="store_true", help="confirm the reset")

    help_parser = add("help")
    help_parser.add_argument("topic", nargs="?", help="command to describe")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        root = find_repo_root()
        railforge = Railforge(root)
        return _dispatch(railforge, args)
    except RailforgeError as exc:
        print(str(exc), file=sys.stderr)
        return exc.exit_code


def _dispatch(railforge: Railforge, args: argparse.Namespace) -> int:
    command = args.command

    if command == "help":
        parser = build_parser()
        if args.topic and args.topic != "help":
            if args.topic not in SUMMARIES:
                raise RailforgeError("CLI_ERROR", f"Unknown command: {args.topic}")
            parser.parse_args([args.topic, "--help"])
        print(_overview())
    elif command == "install":
        print(railforge.install())
    elif command == "uninstall":
        print(railforge.uninstall())
    elif command == "init":
        print(railforge.init())
    elif command == "status":
        print(railforge.status())
    elif command == "doctor":
        print(railforge.doctor())
    elif command == "next":
        next_task = railforge.next_task()
        if args.as_json:
            print(json.dumps({"task": next_task}))
        else:
            print(next_task or "")
    elif command == "transition":
        print(railforge.transition(args.target, requirement=args.requirement, card=args.card))
    elif command == "requirement-check":
        print(railforge.requirement_check())
    elif command == "graph-check":
        print(railforge.graph_check())
    elif command == "bid-check":
        print(railforge.bid_check())
    elif command == "bid-approve":
        print(railforge.bid_approve())
    elif command == "quick-approve":
        print(railforge.quick_approve())
    elif command == "scope-check":
        print(railforge.scope_check())
    elif command == "validate":
        print(railforge.validate())
    elif command == "review-check":
        print(railforge.review_check())
    elif command == "complete-task":
        print(railforge.complete_task())
    elif command == "commit-check":
        print(railforge.commit_check())
    elif command == "push-check":
        print(railforge.push_check())
    elif command == "audit":
        print(railforge.audit())
    elif command == "audit-check":
        print(railforge.audit_check())
    elif command == "repair":
        print(railforge.repair())
    elif command == "reset-runtime":
        print(railforge.reset_runtime(force=args.force))
    else:  # pragma: no cover
        raise RailforgeError("CLI_ERROR", f"Unsupported command: {command}")
    return 0
