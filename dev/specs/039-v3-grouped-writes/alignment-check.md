# Alignment check: spec 039 against its source

**Source**: the feature description of 2026-12-14 that started this preparation (the measurements, what #485
did on V2, what V3 already has, the five questions to settle, the benchmark harness), and the product
owner's requirement of the same day: "we should not need to use upsert as the plan tell us if it's exists
or not, so similar to rest of v3 without upsert", with its three points to decide and test (the resume of a
create, the peer list of an update, ADR 0012). The source has no URL.

**Verdict**: MINOR DRIFT (proceeding)

## Findings

| Severity | Category | Source reference | Spec reference | Description |
| --- | --- | --- | --- | --- |
| Minor | Changed | "Decide the default `write_batch_size` and `write_concurrency`" | D8, "Decisions left open", FR-019, T047 | The source asks to decide the defaults and to leave open only what needs the product owner. The spec recommends 20 and 5 but leaves the default to the product owner, because constitution principle I says new mutating behavior ships behind explicit flags; until the answer, the default is 1 and 1 and the benchmark sets 20 and 5. The load and the return to one write at a time are decided. |
| Minor | Changed | "measurements on a local Infrahub 1.12.5" | Sources, "Infrahub versions" | The measurement files and `tasks/bench.py` say Infrahub 1.11.9 for the V3 figures; only #485's V2 figures are on 1.12.5. The spec cites each as its source states and runs the live checks on both versions. |
| None | Added | — | FR-006 (10 or more peers), FR-011a, FR-024a, SC-002 profile | The critique added: large-peer operations sent alone, the interrupt rule, a log line, and a profile of the `changed` apply. They make the source's items safe or measurable; they do not change their meaning. |
| None | Covered | Product owner: `Create` and `Update`, recorded with date and quote | Clarifications, D2, FR-007 | Recorded as the product owner's decision, with the statement that it changes the current V3 behavior (`node.save(allow_upsert=True)`, ADR 0012). |
| None | Covered | Product owner (1): resume of a create that may already be written | D6, FR-012, FR-015, research R9, R10 | The SDK drops the response data of a request with errors, so the record cannot tell from the aliased results which creates committed; they are recorded as not confirmed, and a resume checks each create's existence first. |
| None | Covered | Product owner (2): `Update` and a peer list, checked on 1.12.5; ADR 0074 otherwise | FR-009, FR-016, D4, research R1, T003, T004, T014 | A live check on 1.11.9 and 1.12.5 decides before the update path is written. |
| None | Covered | Product owner (3): ADR 0012 superseded with a new ADR | D5, research R13, T039 | Supersedes ADR 0012, amends ADR 0027 and ADR 0074. |
| None | Covered | Group formation and write order | D1, FR-002, FR-003, research R6 | Same tier, mixed kinds, barrier on a peer written by the open group or a group in flight. |
| None | Covered | Position, partly written group, apply record, write-lock check | FR-012 to FR-014, FR-017, research R8, R9 | — |
| None | Covered | Other #485 changes in or out | D9, D10 | 429 settings in; member changes without a read, peer order, unmapped kinds, parallel peer reads out, each with a reason. |
| None | Covered | Success criteria on tier M, first sync and 1 % changes, operations unchanged, data equal | SC-001 to SC-007 | Against the recorded baseline, median of three repetitions. |
| None | Covered | Benchmark runner defect; how the measurement is repeated | FR-025, US6, plan "How the measurement is repeated", quickstart | Fixed in this spec. |
| None | Covered | Copy and cite the profile | measurements/v3-apply-profile.md, Sources | Copied without change. |

## Action

Proceed. No remediation pass was run.
