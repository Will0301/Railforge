"""Task graph validation and scheduling."""

from __future__ import annotations

from .constants import TASK_STATUSES
from .errors import RailforgeError


def validate_task_graph(document: dict) -> None:
    if not isinstance(document, dict):
        raise RailforgeError("TASK_GRAPH_INVALID", "Task graph must be an object")

    tasks = document.get("tasks")
    if not isinstance(tasks, list):
        raise RailforgeError("TASK_GRAPH_INVALID", "Task graph must contain a tasks list")

    seen: dict[str, dict] = {}
    for task in tasks:
        if not isinstance(task, dict):
            raise RailforgeError("TASK_GRAPH_INVALID", "Every task must be an object")
        task_id = task.get("id")
        title = task.get("title")
        status = task.get("status")
        depends_on = task.get("depends_on")

        if not isinstance(task_id, str) or not task_id:
            raise RailforgeError("TASK_GRAPH_INVALID", "Every task requires a non-empty id")
        if task_id in seen:
            raise RailforgeError("TASK_GRAPH_INVALID", f"Duplicate task id: {task_id}")
        if not isinstance(title, str) or not title:
            raise RailforgeError("TASK_GRAPH_INVALID", f"Task {task_id} requires a title")
        if status not in TASK_STATUSES:
            raise RailforgeError("TASK_GRAPH_INVALID", f"Task {task_id} has invalid status: {status}")
        if not isinstance(depends_on, list):
            raise RailforgeError("TASK_GRAPH_INVALID", f"Task {task_id} must define depends_on as a list")
        if task_id in depends_on:
            raise RailforgeError("TASK_GRAPH_INVALID", f"Task {task_id} cannot depend on itself")
        seen[task_id] = task

    for task_id, task in seen.items():
        for dependency in task["depends_on"]:
            if dependency not in seen:
                raise RailforgeError(
                    "TASK_GRAPH_INVALID",
                    f"Task {task_id} depends on missing task {dependency}",
                )

    _check_for_cycles(seen)


def select_next_task(document: dict) -> str | None:
    validate_task_graph(document)
    completed = {task["id"] for task in document["tasks"] if task["status"] == "completed"}
    eligible = [
        task["id"]
        for task in document["tasks"]
        if task["status"] == "pending" and all(dep in completed for dep in task["depends_on"])
    ]
    return sorted(eligible)[0] if eligible else None


def get_task(document: dict, task_id: str) -> dict:
    validate_task_graph(document)
    for task in document["tasks"]:
        if task["id"] == task_id:
            return task
    raise RailforgeError("TASK_NOT_FOUND", f"Task {task_id} does not exist")


def mark_task_completed(document: dict, task_id: str) -> dict:
    validate_task_graph(document)
    updated = dict(document)
    updated["tasks"] = [dict(task) for task in document["tasks"]]
    for task in updated["tasks"]:
        if task["id"] == task_id:
            task["status"] = "completed"
            return updated
    raise RailforgeError("TASK_NOT_FOUND", f"Task {task_id} does not exist")


def all_tasks_completed(document: dict) -> bool:
    validate_task_graph(document)
    return all(task["status"] == "completed" for task in document["tasks"])


def _check_for_cycles(tasks_by_id: dict[str, dict]) -> None:
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(task_id: str) -> None:
        if task_id in visiting:
            raise RailforgeError("TASK_GRAPH_INVALID", f"Cycle detected involving {task_id}")
        if task_id in visited:
            return
        visiting.add(task_id)
        for dependency in tasks_by_id[task_id]["depends_on"]:
            visit(dependency)
        visiting.remove(task_id)
        visited.add(task_id)

    for task_id in sorted(tasks_by_id):
        visit(task_id)
