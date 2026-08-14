"""Command line interface for Railforge."""

from __future__ import annotations

import argparse
import json
import sys

from .errors import RailforgeError
from .repo import find_repo_root
from .workflow import Railforge


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rf")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("install")
    subparsers.add_parser("uninstall")
    subparsers.add_parser("init")
    subparsers.add_parser("status")
    subparsers.add_parser("doctor")

    next_parser = subparsers.add_parser("next")
    next_parser.add_argument("--json", action="store_true", dest="as_json")

    transition = subparsers.add_parser("transition")
    transition.add_argument("target")
    transition.add_argument("--requirement")
    transition.add_argument("--card")

    subparsers.add_parser("requirement-check")
    subparsers.add_parser("graph-check")
    subparsers.add_parser("bid-check")
    subparsers.add_parser("bid-approve")
    subparsers.add_parser("scope-check")
    subparsers.add_parser("validate")
    subparsers.add_parser("review-check")
    subparsers.add_parser("complete-task")
    subparsers.add_parser("commit-check")
    subparsers.add_parser("push-check")
    subparsers.add_parser("audit")
    subparsers.add_parser("audit-check")
    subparsers.add_parser("repair")

    reset = subparsers.add_parser("reset-runtime")
    reset.add_argument("--force", action="store_true")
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

    if command == "install":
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
