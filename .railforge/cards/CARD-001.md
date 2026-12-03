# CARD-001

## Requirements

REQ-001

## Objective

Implement quick mode: `QUICK_PENDING` state, `rf quick-approve`, configurable
limits (10 files, 500 lines) enforced by scope-check, docs and tests.

## Definition of Done

- Requirement satisfied
- Implementation complete
- Tests passing
- Review approved

## Risks

- Changing the transition table could break the existing flow; mitigated by the
  existing test suite.
- Line counting must fail closed and ignore Railforge bookkeeping paths.

## Dependencies

None.
