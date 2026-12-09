# Alignment check: spec 037 against issue #469

## Source

[GitHub issue #469](https://github.com/opsmill/infrahub-sync/issues/469), read with `gh issue view`
on 2026-12-08, and the inline request: "Every request that writes then calls complete_mutation
must return the stored answer (or rerun safely) after a process stop between write and receipt
completion."

## Verdict

⚠️ MINOR DRIFT (proceeding)

## Findings

| Severity | Category | PRD reference | Spec reference | Description |
| --- | --- | --- | --- | --- |
| None | — | Problem: a stop between the removal and `complete_mutation` leaves the receipt `processing`, and a retry answers `409 idempotency-in-progress` | Summary, US1 | Covered. |
| None | — | "Other requests that may have the same gap": install, adapter sources, credentials, schedules, configurations, runs | US2, FR-003, research R1 | Covered. Research R1 checks each one: runs start and run actions have no gap and get tests only, as the issue allows ("whether each one … is not checked yet"). |
| None | — | Needed: "returns the stored answer, or lets the request run again safely" | FR-001, FR-002, FR-004 | Covered. |
| None | — | Needed: "applies to every request above that has the gap, in the same way" | FR-003 | Covered. |
| Minor | added | Not in the issue | FR-007 | A failure inside a live process, not only a stop. Added because the same code path (`complete_mutation` outside the `try` in the removal) gives the same symptom; it does not change the scope of requests. |
| Minor | added | Not in the issue | FR-008, US4 | A stuck receipt must not block other requests on a run. Research R7 finds that no code change is needed; it adds one test. |
| Minor | added | Not in the issue | FR-010 | Secrets stay out of stored answers. Restates an existing rule for the new storage path. |
| Minor | changed | Needed: "or lets the request run again safely" | FR-002, FR-006, US3 | After a stop before the change, the request runs again only once the first attempt is 15 minutes old; until then the retry still answers `409`. A request running longer than 15 minutes can be taken over by a retry. The issue sets no time; the wait follows from the mechanism and is stated so the user can confirm it. |
| Note | decided | "Not decided yet: same transaction, or recover a `processing` receipt older than a set time" | Research R2, R3 (spec stays neutral) | The plan does both: the answer is stored with the change, and an old claim can be claimed again after 15 minutes, with the claim time as a check. The issue left this open; it is a decision for the user to confirm, not drift. |

## Action

Proceed. The additions are clarifications of the same problem and do not add requests or change
what a client sees beyond the issue. The mechanism decision in research R2 and R3 is surfaced in
the completion summary for the user to confirm.
