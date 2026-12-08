# Alignment check: spec against the design

## Source

- The design "Remove plan approval from Infrahub Sync V3" (2026-12-08), commit `fadfc0ba3` and
  its status line change in `2e4bf0915` on `feature/v3-develop`.
- The implementation plan of the same date, commit `2e4bf0915`.
- The decisions listed in the request that started this spec.

## Verdict

⚠️ MINOR DRIFT (proceeding). Every goal, non-goal, anti-goal and "What changes" item of the
design is in the spec (FR-01 to FR-15) and in the task list. The differences below are
deliberate and recorded in `research.md`.

## Findings

| Severity | Category | Design reference | Spec reference | Description |
| --- | --- | --- | --- | --- |
| Minor | changed | Constraints: "starts after PR #466 merges" | Assumptions; research R5 | Work starts from the PR #466 branch now and is rebased after the merge. Same files; the user asked to start. |
| Minor | changed | Constitution: "2.0.0" | FR-11; research R7 | The constitution on this branch is 2.3.0 (PR #463), so the major version is 3.0.0; after the merge of PR #465, which set 3.0.0, it is 4.0.0. The approved wording is unchanged. |
| Minor | added | Constraints: "a database is discarded and created again" | Edge cases; data-model; research R1 | An earlier database is refused at start-up through the existing removed-column check, with a message that says to replace it. It makes the design's constraint visible; it is not a migration. |
| Minor | changed | Documentation: "Archived specs under `dev/specs/archive/` stay" | FR-13; research R2 | The specs that are not archived yet (017 to 034) are also left as records. The design did not consider them. |
| Minor | changed | Documentation: ADR 0052 and 0056 "approval parts" superseded | FR-12 | Their status says "Amended by ADR 0071", as the implementation plan says; ADR 0037 is "Superseded". |
| None | detail | Left to the builder: ADR number | Plan item 1 | ADR 0071, because `feat/git-only-adapter-alpha` uses 0067 to 0070. |

## Action

Proceed to implementation. Report the constitution version (R7) to the user.
