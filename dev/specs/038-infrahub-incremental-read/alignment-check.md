# Alignment check: spec 038 against its source

**Source**: the handoff of 2026-12-11 on the incremental read of the Infrahub adapter in v3
(its "Decisions", "Blockers" and "Next" sections), and the product owner's choice of the same
day: keep full reads now and ask the Infrahub team for a safe bound. The one-line request that
started the preparation carries no requirement of its own.

**Verdict**: ⚠️ MINOR DRIFT (proceeding)

## Findings

| Severity | Category | Source reference | Spec reference | Description |
| --- | --- | --- | --- | --- |
| Minor | Changed | "Next": scope the service entry point and cursor persistence | FR-002, FR-003, Clarifications, research R1 | The source asks to scope them. The spec scopes them and defers both to US5, because the service plans in a scratch folder deleted after each stage, so saved cursors could not reach the next plan. The scoping is done; the building is deferred, with the reason recorded. |
| Minor | Added | "Next": delete detection | FR-007, research R5 | The source names delete detection as a product question. The spec keeps delete proposals as an open decision, as the source asks, but adds an id-only read so that a node deleted in Infrahub leaves no stale record. This is a correctness rule found while specifying, not a delete proposal. |
| None | Added | — | FR-009, FR-014, FR-015, FR-016, FR-010 | The identity mark, the full read of kinds that reference a renamed or dropped peer, the integration check of `updated_at`, the guard that the product adapter has no safe cursor, and the log line come from the clarification and the critique. They make the source's items safe; they do not change their meaning. |
| None | Covered | "Next": safe cursor; metadata gate (NONE for built-in kinds only); renames in `apply_changed_rows`; peer resolution on apply after a warm read; `full_resync_every` | Summary, FR-004, FR-006, FR-008, "Decisions left open" | Each item is present with the source's meaning. |
| None | Covered | "Blockers": no safe cursor source; enabling warm reads is a product decision | Summary, FR-011, US5, "Decisions left open" | Recorded as decided (full reads now, request drafted) and as open (deletes, cadence). |

## Action

Proceed. No remediation pass was run.
