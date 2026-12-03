# Workflow

## Source of truth

- Chat conversation != state
- LLM memory != state
- Agent reasoning != state

Railforge state is stored in repository artifacts.

## Canonical flow

1. `IDLE`
2. `REQUIREMENTS_PENDING`
3. `REQUIREMENTS_VALIDATED`
4. `PLANNING`
5. `PLAN_READY`
6. `TASK_GRAPH_READY`
7. `BIDDING`
8. `BID_APPROVED`
9. `IMPLEMENTING`
10. `VALIDATING`
11. `REVIEWING`
12. `TASK_COMPLETED`
13. `READY_TO_COMMIT`
14. `COMMITTED`
15. `DONE`

## Quick flow

Small changes may use `QUICK_PENDING` instead of states 2 to 8:

`IDLE` -> `QUICK_PENDING` -> (`rf quick-approve`) -> `BID_APPROVED`, then the
canonical flow continues from `IMPLEMENTING`. Limits come from
`quick` in `config/project.json` (default 10 files, 500 lines).

Failure states:

- `BLOCKED`
- `VALIDATION_FAILED`
- `REVIEW_FAILED`

## Rules

- Never skip states.
- Never edit runtime files manually.
- Never implement outside the active task.
- Never commit before `READY_TO_COMMIT`.
- When ambiguous, stop and create a discovery.
