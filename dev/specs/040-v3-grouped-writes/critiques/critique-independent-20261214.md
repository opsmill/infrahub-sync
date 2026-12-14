# Critique report: grouped, parallel writes of the V3 apply (independent review)

**Date**: 2026-12-14
**Feature**: [spec.md](../spec.md)
**Plan**: [plan.md](../plan.md), with [research.md](../research.md), [data-model.md](../data-model.md),
[contracts/](../contracts/) and [tasks.md](../tasks.md), at commit `dd0e2bf34`
**Verdict**: PROCEED WITH UPDATES

Reviewer: an agent that did not write the spec. It read the code of this worktree, the Infrahub server at
`infrahub-v1.11.9` and at `v1.12.5-55-g52a00dea28`, infrahub-sdk 1.24.0 as installed, and the V2 branch
`perf/infrahub-grouped-writes` of [#485](https://github.com/opsmill/infrahub-sync/pull/485). No stack and no
live test ran. "Not verified" marks what was not checked.

Severity labels, in words as in the [first critique](critique-2026-12-14.md): Must-Address (blocks the
implementation), Recommendation, Question (needs the product owner).

---

## Executive Summary

The measurement supports the need, and the server code supports the design's main assumptions: Infrahub runs
the aliased mutations of one request one after the other, each in its own database transaction, and keeps
the ones that succeed when another fails. Two problems remain before the implementation:

- On an interrupt, the plan lets worker threads keep sending requests after the stage releases the
  configuration's write lock.
- The move from the upsert to `Create` and `Update` ships at every setting, without a flag, and the
  constitution check does not mention it.

The limit on groups in flight also does not limit how far the apply runs ahead of its saved position.

The product owner's decision also creates risks that the documents do not record:

- `<Kind>Create` has no database retry on the server, where the upsert had one.
- A resend after HTTP 429 is proven safe only for Infrahub's own shed answer.
- A create found by the resume check is not specified as an update.

---

## Product Lens Findings

### Problem Validation

No finding. The profile (97.6 % of the apply spent waiting for one request after the other) supports the
need.

### User Value Assessment

| ID | Severity | Finding | Suggestion |
|----|----------|---------|------------|
| P1 | Question | The resume check sends `<Kind>Update` for every create whose key it finds ([research.md:255-257](../research.md)). It cannot tell a node the stopped execution created from one created outside Sync. So `runs resume` and the automatic resume update a node created outside Sync, while a first apply of the same plan stops on it (spec D2, [spec.md:378-380](../spec.md); FR-011 says such a create "needs a new plan"). | The product owner decides whether a resume may update a node that the reviewed plan recorded as a create. If not, the resume check must refuse a found node that lies outside the uncertain window. |

### Alternative Approaches

| ID | Severity | Finding | Suggestion |
|----|----------|---------|------------|
| P2 | Recommendation | D6 records the 19 other operations of a partly refused group as not confirmed, because the SDK drops the response's `data` ([`infrahub_sdk/client.py:2747-2758`](https://github.com/opsmill/infrahub-sdk-python/blob/v1.24.0/infrahub_sdk/client.py), installed 1.24.0). Infrahub does send `data` beside `errors` ([`graphql/app.py:282-292`](https://github.com/opsmill/infrahub/blob/infrahub-v1.12.5/backend/infrahub/graphql/app.py)). Reading `data` would confirm those 19, keep the saved position moving and leave fewer operations to the resume check. This choice is not considered in the documents. | Add it to research R4 as a rejected or adopted alternative, with its cost: a request sent without `execute_graphql`. |

### Edge Cases & UX

| ID | Severity | Finding | Suggestion |
|----|----------|---------|------------|
| P3 | Recommendation | US1 acceptance 3 ([spec.md:118-119](../spec.md)) promises that a parent's create is answered before its child's. The stored order sorts by tier, then by operation id (`infrahub_sync/plan/writer.py:177-178`). FR-002 only closes a group for a peer that an earlier operation writes. When the child sorts first, nothing reorders it, and the apply fails with `PeerNotFoundError`, as today ([planned-write-and-apply.md:322-326](../../../knowledge/planned-write-and-apply.md)). Whether tier M holds a kind that refers to itself is not verified, so the benchmark may not exercise this case. | Change the scenario to "when the parent comes before the child in the stored order", and add "when the child comes first, the apply stops with `PeerNotFoundError`, as before this change". |

### Success Measurement

| ID | Severity | Finding | Suggestion |
|----|----------|---------|------------|
| P4 | Recommendation | Until the product owner answers, the shipped default is 1 and 1, which still changes the mutation and adds the grouped loop. No criterion measures its time: T042 counts requests in one repetition only ([tasks.md:242](../tasks.md)). | Add SC-008: "At `write_batch_size: 1` and `write_concurrency: 1`, the median `cold` and `changed` apply times are not above the baseline's." Make T042 three timed repetitions of each scenario. |
| P5 | Recommendation | The `cold` baseline mixes 7 repetitions at three commits, and none is at `d014c3420` ([spec.md:436-439](../spec.md)). No task measures the base commit before the change. | Add a task before T009: run `cold` and `changed` three times at `d014c3420`, with the runner fix of T037, and record the result in `measurements/`. |

---

## Engineering Lens Findings

### Architecture Soundness

| ID | Severity | Finding | Suggestion |
|----|----------|---------|------------|
| E1 | Recommendation | FR-015 keys the resume check on "the kind's human-friendly ID, or, for a kind without one, the uniqueness constraint" ([spec.md:306-315](../spec.md)). The coverage check accepts the first complete key among the human-friendly ID and then each constraint (`infrahub_sync/plan/keying.py:218-236`). A kind whose human-friendly ID holds a value the server allocates (`_has_unwritable_hfid_component`, `infrahub_sync/adapters/infrahub.py:2515`) is created through a constraint, and FR-015 would choose a key without values. The existing reader `_planned_create_key` returns `None` for "no node can match"; in a resume, that would send `Create`. Verified: a kind with no human-friendly ID and no constraint is refused before any write (`UnkeyedCreateRefusedError`, `infrahub_sync/adapters/infrahub.py:2500-2513`). | FR-015: "the first key, the human-friendly ID and then each uniqueness constraint, that the coverage check finds complete". R10: reuse `_create_filters` and `_node_create_key` (`infrahub_sync/adapters/infrahub.py:3092-3133`), which already read many keys of one kind in one query and match each node on its whole key, and treat a key without a value as unfilterable, never as "no node". |
| E2 | Recommendation | The way a create found by the resume check is prepared is not specified. Its action stays `create` (R10), so the current code puts the owner on every value (`infrahub_sync/adapters/infrahub.py:2526-2532`) and skips the current-peer read and the delta, which require `action == "update"` (line 2629). This contradicts the edge case at [spec.md:241-243](../spec.md) ("the values get no owner from this run"). | FR-015: "A create found by the check is prepared as an update: the owner goes only on the edges it adds, and the current-peer read and delta of ADR 0074 apply." Add a case to T025. |

### Failure Mode Analysis

| ID | Severity | Finding | Suggestion |
|----|----------|---------|------------|
| E3 | Must-Address | On an interrupt or a defect, R8 calls `executor.shutdown(wait=False, cancel_futures=True)` and re-raises ([research.md:195-201](../research.md)). The stage then leaves the write-lock block (`infrahub_sync/service/flow.py:1733`, released before line 1771; [apply-guard.md:171-176](../../../knowledge/apply-guard.md)). A running worker thread can still send requests: resends after HTTP 429 (the SDK's `rate_limit.py:151-169` loop), and `RelationshipRemove` and `RelationshipAdd` pages (`infrahub_sync/adapters/infrahub.py:2593-2600`). A resume can then take the lock and write while the old threads still write. The V2 `_WriteQueue` waits for its threads (`with ThreadPoolExecutor`). | R8 and FR-011a: "On an interrupt or a defect, the engine cancels the queued groups, sets a stop signal that each worker thread checks before every request it sends (a delta page, the group, or a resend after HTTP 429), and waits for the running groups before it re-raises. The write lock is released only after that wait." The SDK's 429 loop cannot read that signal, so the adapter turns the SDK's 429 resend off for group requests and resends itself, or the plan states the longest wait (30 × 60 s). Add the case to T017. |
| E4 | Recommendation | FR-004 limits the groups waiting for an answer, not the distance between the saved position and the last operation sent. If one group waits (a 429 backoff can last up to 30 × 60 s), later groups are answered, free their slots, and new groups go out, while `committed` stays behind the waiting group. So rule 3 of the window, "500 creates or updates plus `group_span`" ([data-model.md:104-105](../data-model.md)), is not a real bound. The harm is limited today: once liveness ends a killed worker's execution (`infrahub_sync/service/liveness.py:618`), `_last_save_succeeded` returns false and the window holds every remaining operation (`infrahub_sync/service/resume_view.py:132-153`). | FR-004: "A group MUST NOT be sent when it would put more than `write_batch_size × write_concurrency` creates and updates between the first operation not yet answered and the last operation sent." Add a test to T008: the first group does not answer, and the apply sends nothing past that bound. Or remove rule 3. |
| E5 | Recommendation | `mutate_create` has no database retry, while `mutate_update` and `mutate_upsert` have one (`@retry_db_transaction`, [`mutations/main.py:254, 328, 410`](https://github.com/opsmill/infrahub/blob/infrahub-v1.12.5/backend/infrahub/graphql/mutations/main.py); `core/node/create.py` has none at either tag). A create sent through the upsert was retried after a transient database error; a `Create` is not, and the apply stops. With 5 groups at the same time this can happen more often. Not measured. | Add to R1 and FR-016 a live check of 5 groups of creates of one kind sent at the same time, counting transient database errors. Record the result in the new ADR. |
| E6 | Recommendation | The assumption at [spec.md:467-469](../spec.md) says every HTTP 429 means that nothing ran. The server proves it only for its own shed answer, marked `X-Infrahub-Admission: shed` (`api/admission/middleware.py:34-40`, present since 1.11.0). The SDK resends any 429 and does not read the marker (`rate_limit.py:151-169`). A 429 from a proxy in front of Infrahub is not proven. A resent `Create` that had run then fails as "node exists". Each group can also wait for up to 30 retries of 60 s after the write-lock check that authorized it. | Change the assumption to say what is proven and what is not. State the longest wait of a group in FR-022 and in the new ADR. |
| E7 | Recommendation | `_refuse_stale_destination_id` applies to the whole exception (`any(...)` over every error, `infrahub_sync/adapters/infrahub.py:318-322`). T014 reuses it for one alias. The SDK can also raise a subclass chosen from the code of the first error. | T014: "Match `NODE_NOT_FOUND` and HTTP status 404 only in the error whose `path[0]` is the alias of an `Update`; never use the exception's class." Add the case to T018. |

### Security & Privacy

No finding. The messages of each alias leave out the request's variables (contracts/apply-record.md).

### Performance & Scalability

No new finding. E4 of the first critique (current-node reads, one after the other) stands.

### Testing Strategy

| ID | Severity | Finding | Suggestion |
|----|----------|---------|------------|
| E8 | Recommendation | The server code at 1.11.9 and at 1.12.5-55 already shows what research R1 fact 3 calls not known. This is code reading, not a live test. graphql-core runs the root fields of a mutation one after the other (`execute_fields_serially`, `graphql/execution/execute.py:502-506`). Each mutation opens its own transaction (`core/node/create.py:797-819`, `mutations/main.py:305-325`). The mutation fields are nullable (`mutations.create.Field()`, `graphql/manager.py:639-642`). Also, `find_object` falls back to the default filter for an id that is not a UUID (`core/manager.py:509-540`), which the upsert does not do. | Record these facts in R1, with paths and tags. In T002, also assert each error's `path[0]` and the order in which the mutations ran. |
| E9 | Recommendation | T030 asserts "no duplicate node". With `Create`, Infrahub refuses a second node with the same key, so that assertion cannot fail. The risks of a resume are a refusal and an update of the wrong node. | T030: assert that the run ends `applied` and that each resumed node holds the plan's values and peers. |

### Operational Readiness

No new finding.

### Dependencies & Integration

| ID | Severity | Finding | Suggestion |
|----|----------|---------|------------|
| E10 | Recommendation | T027 sets `resume` "from the resume stage in `flow.py`". The value has to cross `execute_run` and `_execute_apply_operation` (`infrahub_sync/execution.py:1240, 1318`) and the plan applier (`infrahub_sync/utils.py:395-411`). If it is lost on the way, `resume` stays false and the resume sends `Create`. | T027: name these three steps, and add a test that the resume stage reaches `apply_plan` with `resume=True`. |

---

## Cross-Lens Insights

| ID | Finding | Product Impact | Engineering Impact | Suggestion |
|----|---------|---------------|-------------------|------------|
| X1 | Constitution principle I: "New mutating behavior MUST ship behind explicit flags" ([constitution.md:51](../../../constitution.md)). The move from the upsert to `Create` and `Update` applies at every setting, and the plan's check of principle I ([plan.md:70](../plan.md)) covers only the grouping. | A create of an existing node now stops a first apply. The peer-list behavior of `Update` rests on a live check that has not run yet. | No setting returns to the upsert. | Plan, row I: "The move from the upsert to `Create` and `Update` is the product owner's decision of 2026-12-14 and applies at every setting. It writes no operation the plan does not hold, and it fails where the upsert converged." State whether principle I applies to it. If it applies, record an exception under the constitution's Governance section in the new ADR (T038). |
| X2 | Contradictions between documents. | Readers get different defaults and claims. | An implementer may follow the wrong text. | See the list below. |

Contradictions (X2):

- [data-model.md:12-13](../data-model.md) gives defaults 20 and 5. FR-019 and T011 give 1 and 1 until the
  product owner answers.
- [data-model.md:94](../data-model.md) says `group_span` is absent "for a one-at-a-time apply". Under FR-023,
  the Infrahub destination always uses the grouped loop, so at 1 and 1 the span is 1.
- US4 ([spec.md:171-172](../spec.md)) says that 1 and 1 writes "as before this change". The mutation and the
  resume check differ.
- FR-011 asks the error to name a create refused "because its node exists". R10
  ([research.md:266-267](../research.md)) says that refusal cannot be recognized without reading Infrahub's
  message.
- [tasks.md:184-185](../tasks.md) names T035, a US5 profile, as US4's independent test. It should be T034.
- The second half of R5's file-object paragraph ([research.md:123-127](../research.md)) describes the delta
  of an ADR 0074 update.

---

## Findings Summary

| Metric | Count |
|--------|-------|
| Must-Address | 2 (E3, X1) |
| Recommendations | 14 |
| Questions | 1 (P1) |
| Product findings | 5 |
| Engineering findings | 10 |
| Cross-lens findings | 2 |

---

## Consolidated Findings Table

| ID | Lens | Severity | Category | Finding | Suggestion |
|----|------|----------|----------|---------|------------|
| E3 | Engineering | Must-Address | Failure modes | Threads write after the lock is released on an interrupt | Stop signal before each request; wait before re-raising |
| X1 | Cross-lens | Must-Address | Constitution I | `Create`/`Update` ships without a flag; check silent | Record it in the plan's check and the ADR |
| E4 | Engineering | Recommendation | Failure modes | Apply runs ahead of its saved position without limit | Limit the distance from the first unanswered operation |
| P1 | Product | Question | User value | Resume updates nodes created outside Sync | Product owner decides |
| P2 | Product | Recommendation | Alternatives | Response `data` dropped, 19 left unconfirmed | Consider reading `data` |
| P3 | Product | Recommendation | Edge cases | Parent-before-child order not guaranteed | Restate US1 acceptance 3 |
| P4 | Product | Recommendation | Success | Shipped default 1 and 1 not timed | Add SC-008 |
| P5 | Product | Recommendation | Success | No baseline at the base commit | Measure `d014c3420` first |
| E1 | Engineering | Recommendation | Architecture | Resume key choice and `None` key | First complete key; reuse the batch reader |
| E2 | Engineering | Recommendation | Architecture | Found create not specified as an update | Prepare it as an update |
| E5 | Engineering | Recommendation | Failure modes | `Create` has no database retry | Live check with 5 groups |
| E6 | Engineering | Recommendation | Failure modes | 429 resend proven only for the shed answer | Restate the assumption; bound the wait |
| E7 | Engineering | Recommendation | Failure modes | Stale-id check matches any error | Match by alias |
| E8 | Engineering | Recommendation | Testing | Server facts readable from code | Record in R1; assert `path[0]` |
| E9 | Engineering | Recommendation | Testing | "No duplicate" cannot fail | Assert values and outcome |
| E10 | Engineering | Recommendation | Integration | `resume` path through three calls | Name them in T027 |
| X2 | Cross-lens | Recommendation | Consistency | Six contradictions | Fix each |

---

## Recommended Actions

### Must-Address (Before Proceeding)

1. **E3**: in research.md R8 and spec FR-011a, replace the `shutdown(wait=False, cancel_futures=True)` rule
   with the rule in E3. Add the case to T017 and T019.
2. **X1**: add the sentence in X1 to plan.md, row I of the constitution check, and the principle I statement to
   T038.

### Recommendations (Strongly Suggested)

1. **E4**: add the limit to FR-004 and R8 and the test to T008, or remove rule 3 of the window from
   data-model.md.
2. **E1, E2, E10**: amend FR-015, R10, T025 and T027 as stated.
3. **E5, E6, E8**: extend R1, FR-016 and T002, and restate the 429 assumption.
4. **E7, E9**: amend T014, T018 and T030.
5. **P2, P3, P4, P5**: amend R4, US1 acceptance 3, the success criteria and the measurement tasks.
6. **X2**: fix the six contradictions.

### Questions (Need Stakeholder Input)

1. **P1**: may a resume update a node that the reviewed plan recorded as a create, when the node was not
   created by the stopped execution?

---

Not verified:

- the thread safety of the SDK's synchronous client beyond what #485 used;
- the server's uniqueness check for constraints with a relationship component under concurrent requests;
- kinds with only a default filter, and the generic-peer group check of R6;
- ADR 0027, ADR 0056 and spec 037 beyond the code paths cited;
- whether a Prefect cancellation reaches the dispatching thread as an exception;
- what `execute_graphql` raises for an HTTP 5xx whose body is not JSON, and whether T020's catch list
  covers it (`RateLimitError` is an `infrahub_sdk.exceptions.Error`, so it is covered).

Sources as read: the #485 code from a local reference of `perf/infrahub-grouped-writes` (the fetch failed);
the SDK from the main checkout's environment (1.24.0); the Infrahub line numbers at `v1.12.5-55-g52a00dea28`,
55 commits after the tag the links name.

---

## Actions taken

Applied on 2026-12-14. A baseline task was inserted first, so every task number above is one lower than in
[tasks.md](../tasks.md) now: T002 here is T003 there, T038 here is T039 there, and so on.

- E3: applied. Stop signal, wait for the running groups, lock released after the wait: spec FR-011a,
  research R8, contracts/grouped-write-surface.md. The SDK's 429 resend is off for group requests; the
  adapter resends itself, checks the signal before each resend, and waits at most `rate_limit_max_retries` ×
  `rate_limit_backoff_max` (30 × 60 s = 1,800 s at the defaults): spec FR-021, research R8. Cases in T018 and
  T019, implementation in T020 and T021 (new numbers). The signal is also set on a lost write lock, and not on
  an operational failure or `should_stop()`, so healthy groups finish their deltas (research R8).
- X1: applied. Plan, constitution check row I; spec D14; ADR task T039. The reading
  needs the product owner's confirmation in the pull request description. The constitution's Governance
  section has an amendment procedure and no exception procedure, so no exception is proposed; what follows
  a rejection is recorded as not decided.
- E4: applied. Distance limit in spec FR-004, research R8 and the data model; test in T009.
- P1: decided. A found node is updated only when its key values hold the run's `source` (ADR 0031,
  `lineage.source.id`); otherwise `CreateNodeExistsError`. Spec FR-015, D13 and US3; research R3 and R10;
  data model `ExistingNode`; tests in T026, error in T007, read in T027. The product owner's confirmation is
  to be asked in the pull request description.
- P2: adopted. Raw request through a second SDK client (`_post`), because `execute_graphql` drops `data`;
  research R4, R5 and R9, spec D6, data model, both contracts; T011, T018, T019, T021.
- P3: applied. Spec US1 scenarios 3 and 4; test in T009.
- P4: applied. Spec SC-008; T043 now runs three repetitions of `cold` and `changed`.
- P5: applied. New task T001 at `d014c3420`; research R12; spec, success criteria; quickstart.
- E1: applied. Spec FR-015; research R10; tests in T026, implementation in T027.
- E2: applied. Spec FR-015 and edge cases; research R10; data model `known_id`; tests in T026.
- E5: applied. Research R1 and R13; spec FR-016; live check in T003; ADR task T039.
- E6: applied. Spec assumptions, FR-021 and FR-022; research R8. Beyond the suggestion, a decision of the
  spec: only a 429 with `X-Infrahub-Admission: shed` is resent (verified present at `infrahub-v1.11.9`; oldest tag holding it is
  `infrahub-v1.11.3`, not 1.11.0); docs task T045.
- E7: applied. Contract, T015 and T019.
- E8: applied. Research R1; assertions in T003.
- E9: applied. Spec US3 and SC-007; T031.
- E10: applied. Research R10; T028 names the three steps and adds the test.
- X2: all six applied. Data model defaults and `group_span`; spec US4; spec FR-011; tasks.md US4
  independent test; research R5.
