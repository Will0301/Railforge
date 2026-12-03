# Quick State

Allowed:

- Write a compact requirement (`## Objective`, `## Acceptance Criteria`).
- Produce `.railforge/runtime/bid.json` for `TASK-001`.
- Run `rf quick-approve`.

Forbidden:

- Modify product source code before `rf quick-approve`.
- Exceed `quick.max_files` or `quick.max_lines`; block the run and use the full flow.
- Use quick mode with an open discovery.
