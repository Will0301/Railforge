# Railforge Principles

## P1 - Requirements First

No code before requirements.

## P2 - State Controlled

Every development action belongs to a workflow state.

## P3 - No State Skipping

Transitions must use Railforge.

## P4 - Task Graph Driven

Work follows the dependency graph.

## P5 - Single Active Task

The MVP allows one active task per worktree.

## P6 - Bid Before Build

Implementation requires approved scope.

## P7 - No Silent Expansion

New work requires discovery and replanning.

## P8 - Validation Is Mandatory

Configured quality gates must pass before review.

## P9 - Git Is Controlled

Commits require workflow authorization.

## P10 - Artifacts Are Truth

Filesystem artifacts beat conversation history.

## P11 - Agent Is Untrusted

Railforge never relies exclusively on agent compliance.

## P12 - Fail Closed

If Railforge cannot prove an action is allowed, it denies the action.

## Limits

Railforge is not a hostile-process sandbox. It aims to prevent accidental
workflow drift, silent scope creep, premature commits, and state corruption.
