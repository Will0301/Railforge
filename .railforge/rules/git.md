# Git Rules

- Commits are allowed only when Railforge reports `READY_TO_COMMIT`.
- `pre-commit` runs `rf commit-check`.
- `pre-push` blocks blocked, failed, or incomplete workflow states.
- Git history is not the workflow source of truth.
