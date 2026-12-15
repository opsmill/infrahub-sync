# Extraction Record

**Extracted on**: 2026-12-15
**Extracted by**: speckit.opsmill.extract

## ADRs Created

None. [ADR 0055](../../../adr/0055-the-health-endpoint-replaces-status.md), written with this
spec, records R-1 to R-8. Its `Source` now points to this archive directory.

## Knowledge Updated

- [`dev/knowledge/deployment-health.md`](../../../knowledge/deployment-health.md) (new page,
  from R-1 to R-7): the answer, the overall status, the four component checks, rounds and the
  time limit, the error categories, the shared liveness rule `worker_is_live`, and the worker
  container's health check.
- [`dev/knowledge/index.md`](../../../knowledge/index.md) (Configuration and execution): link to
  the new page.

## Guidelines Updated

None.

## Skipped

- R-9 (Python versions) and R-10 (documentation and decision record): one-off decisions.
- `plan.md`, `contracts/health-api.md`: the contract is in ADR 0055 and the user documentation.

## Archive

Spec directory moved to `dev/specs/archive/029-api-health/` as a historical record.
