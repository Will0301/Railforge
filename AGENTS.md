This repository uses Railforge.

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
