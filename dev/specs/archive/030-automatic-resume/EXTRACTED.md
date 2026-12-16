# Extraction Record

**Extracted on**: 2026-12-15
**Extracted by**: speckit.opsmill.extract

## ADRs Created

None. [ADR 0056](../../../adr/0056-a-lost-worker-resumes-automatically-when-the-site-allows-it.md),
written with this spec and amended by [ADR 0071](../../../adr/0071-plan-approval-is-removed.md),
records the decisions. Its `Source` now points to this archive directory.

## Knowledge Updated

- [`dev/knowledge/planned-write-and-apply.md`](../../../knowledge/planned-write-and-apply.md)
  (new section "Automatic resume", from R1 to R11 and R15): when a record is written, the
  reasons not to resume, the states of a record, the idempotency keys, the reserved actor and
  its events, and what happens when a person acts while a record waits.

## Guidelines Updated

None.

## Skipped

- R12 (approval): replaced by ADR 0071.
- R13 (constitution amendment) and R14 (database changes): in ADR 0056 and the constitution;
  the table is described in the knowledge section.
- R16: open questions.
- `plan.md`, reports, `run-report.md`, critiques: execution records.

## Archive

Spec directory moved to `dev/specs/archive/030-automatic-resume/` as a historical record.
