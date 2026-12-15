# Extraction Record

**Extracted on**: 2026-12-15
**Extracted by**: speckit.opsmill.extract

## ADRs Created

None. The amendment of 2026-11-23 to
[ADR 0021](../../../adr/0021-a-failure-record-holds-a-structured-cause.md) already records
R1 to R7: the failure type `write_guard_contended`, the session label
`infrahub-sync-guard:<run ID>`, why the label is neither private nor trusted, and the three
templates of the cause.

## Knowledge Updated

None. [`dev/knowledge/apply-guard.md`](../../../knowledge/apply-guard.md) already describes the
label, how the waiting session reads the holder of the lock, `write_holder_state`, and the
"Product store on PostgreSQL" pull-request job (R10).

## Guidelines Updated

None. [`dev/guidelines/testing-tiers.md`](../../../guidelines/testing-tiers.md) already lists the
PostgreSQL job.

## Skipped

- R9 (earlier branch content) and R11 (`activeRunId` in the web interface): implementation
  details that the code records.
- `plan.md`, `quickstart.md`, critiques and reports: execution records.

## Archive

Spec directory moved to `dev/specs/archive/028-write-lock-holder/` as a historical record.
