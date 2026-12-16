# Research: grouped, parallel writes of the V3 apply

Each section gives the decision, the reason and the other choices considered. "Not known" marks what the
sources do not say and what a live check of this spec settles.

## R1. Facts that a live Infrahub must settle before the update path is written

No development stack ran during the preparation of this spec, so three facts are not known:

1. Whether `<Kind>Update` replaces a cardinality-many peer list, and empties it with `[]`. ADR 0012 proved
   it of the upsert on Infrahub 1.10.6 (`tests/integration/test_infrahub_replace_set_shrink_integration.py`).
   ADR 0003, which ADR 0012 superseded, sent a targeted `<kind>Update` with the cardinality-many fields
   for the same purpose, which suggests that the team then expected `Update` to replace; no test proved it.
2. Infrahub's answer to `<Kind>Update` with an id that matches no node. The upsert answers
   `extensions.code` `NODE_NOT_FOUND` with `extensions.http_status` 404 (`_refuse_stale_destination_id`).
3. Whether Infrahub 1.11.9 keeps the mutations that succeed in a request where another mutation fails, and
   whether a refused mutation wrote nothing. #485 states the first for 1.12.5.

**What the server code shows** (read on 2026-12-14 in the Infrahub repository at `v1.12.5-55-g52a00dea28`,
`backend/infrahub/graphql/mutations/main.py`, and in infrahub-sdk 1.24.0, `infrahub_sdk/node/node.py`; not yet
proven by a live test):

- `<Kind>Update` and `<Kind>Upsert` with an `id` end in the same server code. `mutate_update` finds the node
  with `NodeManager.find_object`, which calls `get_one(id=…)` with the metadata options `LINKED_NODES` and
  `TRACKING_POOL`; `mutate_upsert` calls `get_one(id=…)` with the same options. Both then call
  `_call_mutate_update`, which reads the node a second time to compute its locks, and `mutate_update_object`.
  So an `Update` writes a cardinality-many peer list exactly as the upsert does, and fact 1 is expected to
  hold; the live test confirms it.
- A create through the upsert: the SDK sends `<Kind>Upsert` with `exclude_hfid=True`, so the payload holds
  no `hfid` key. For a kind with a human-friendly ID, or with neither a human-friendly ID nor a default
  filter, the server goes straight to `mutate_create`, the code of `<Kind>Create`. For a kind with a default
  filter and no human-friendly ID, the upsert first looks the node up by that filter, one more read than a
  `Create`. When the node exists, the create fails on the human-friendly ID constraint and the upsert reads
  the node and updates it.
- So the upsert costs no more server work than `Create` and `Update`, except one lookup for kinds with a
  default filter and no human-friendly ID. The time of the apply comes from one request for each operation,
  not from the kind of mutation.

**What the independent review read in the server code** ([independent review](critiques/critique-independent-20261214.md),
E5, E8 and P2; read at `infrahub-v1.11.9` and at `v1.12.5-55-g52a00dea28`; code reading, not a live test):

- graphql-core runs the root fields of a mutation one after the other (`execute_fields_serially`,
  `graphql/execution/execute.py`). So the aliases of one group run in the order of the request.
- Each mutation opens its own database transaction (`core/node/create.py`, `mutations/main.py`), and the
  mutation fields are nullable (`graphql/manager.py`). So a refused alias answers `null` and an error whose
  `path[0]` is that alias, and the other aliases keep what they wrote. This is fact 3, read from the code.
- Infrahub sends the answer's `data` beside its `errors` (`backend/infrahub/graphql/app.py` at 1.12.5). Whether
  1.11.9 does the same is checked by the live test.
- `find_object`, which `<Kind>Update` uses, falls back to the kind's default filter for an id that is not a
  UUID (`core/manager.py`). The upsert does not. Whether every recorded destination id of a plan is a UUID is
  not verified; T015 checks that an `Update` is sent only with the id the plan recorded or the resume found.
- `mutate_update` and `mutate_upsert` are decorated with `@retry_db_transaction`; `mutate_create` is not, at
  either tag (`graphql/mutations/main.py`). A create sent through the upsert was retried by the server after
  a transient database error; a `<Kind>Create` is not, and the apply then stops. How often this happens with
  5 groups of creates at the same time is not known. Correction of 2026-12-15: the IPAM mutations have their
  own `mutate_create`, which is decorated with `@retry_db_transaction` at both tags
  (`ipaddress_create` and `ipprefix_create` in `graphql/mutations/ipam.py`), so `IpamPrefixCreate` and
  `IpamIPAddressCreate` are retried by the server.

**Decision**: a new opt-in test file `tests/integration/test_infrahub_grouped_write_integration.py` checks
the three facts, and two more (independent review E5 and P2), on the development Infrahub (1.11.9, the
version `development/docker-compose.infrahub.yml` and `tasks/bench.py` pin) and on 1.12.5
(`VERSION=1.12.5`):

- the answer to a partly refused group holds `data` with the id of each alias that succeeded, read from the
  raw response (R4), and each error's `path[0]` names its alias, in the order of the request;
- 5 groups of 20 creates of one kind, sent at the same time, 10 times: the count of transient database
  errors. The result goes into the new ADR (R13).

The existing shrink test and keyed-write test are changed to send `Update`. These tests run before the update
path is written (tasks, phase 2), and their outcome is recorded in this file:

- if `Update` replaces the list: updates send the list as today (spec D4);
- if it merges: every update with a cardinality-many relationship reads the node's current peers and writes
  the delta of ADR 0074; the update then always goes through the read;
- if the stale-id answer differs: `_refuse_stale_destination_id` matches the new answer; if no answer proves
  that nothing was written, the operation is recorded as not proven;
- if a refused mutation of a group can have written: it is recorded with `wrote = None`, which is the
  default of this plan anyway (R8);
- if 1.11.9 does not send `data` beside `errors`: the aliases without an error in such an answer are
  recorded as not confirmed, as the spec recorded them before the independent review (P2);
- if creates sent at the same time meet transient database errors: the count goes into the new ADR, and
  the documentation of the settings names it; the apply does not send a refused `Create` again (FR-021).
  Replaced on 2026-12-15 by the product owner's decision below: such a write is sent again, alone (spec D15).

**Alternatives**: keep the upsert for updates only. Rejected: the product owner's decision covers both.

**Outcome of the live checks (T004, 2026-12-14 UTC)**. The four tests of
`tests/integration/test_infrahub_grouped_write_integration.py` ran against the development stack started
from this worktree, each time from an empty Infrahub (`dev.destroy`, then `dev.infrahub`, then
`dev.start --preset infrahub` with `VERSION=1.12.5`). The server's `/api/info` answered `1.11.9` and `1.12.5`,
and the images were `registry.opsmill.io/opsmill/infrahub:1.11.9` and `:1.12.5`. Every request was rendered
with `_generate_input_data(exclude_hfid=True)` and `_generate_mutation_query()` and sent with `_post` of a
client whose `Config` copy turns off the SDK's resends (R4). The tests write to a branch they create and
delete.

| Fact and test | 1.11.9 | 1.12.5 |
|---|---|---|
| 1. `test_update_replaces_and_empties_a_cardinality_many_peer_list` | `Update` replaces: 3 → 1 → 0 peers; the unmapped `lead` is kept | Same |
| 2. `test_update_with_an_unknown_id_is_refused_as_not_found_and_writes_nothing` | HTTP 200; one error, `path` `["m0"]`, `extensions.code` `NODE_NOT_FOUND`, `extensions.http_status` 404; `data.m0` is `null`; no node created | Same |
| 3. `test_a_refused_alias_keeps_the_others_and_the_answer_holds_data_beside_errors` | HTTP 200; `data` holds `m0` and `m2` with their ids and `m1` `null`; one error, `path` `["m1"]`, `extensions.code` `UNDEFINED_ERROR`, `extensions.http_status` 422; `m0` and `m2` written, `m1` wrote nothing | Same, except `extensions.code` `UNIQUENESS_VIOLATION` (with `data.fields` `["name"]`) |
| 4. `test_five_groups_of_creates_sent_at_the_same_time_count_transient_database_errors` | 1,000 creates in 50 requests: 1,000 confirmed, 0 refused, 0 transient database errors, every answer HTTP 200, 2.6 s | 1,000 confirmed, 0 refused, 0 transient database errors, every answer HTTP 200, 2.9 s |

What each fact proves, and its limits:

- Fact 1 holds on both versions: updates send the peer list as today (spec D4). The merge branch does not
  apply.
- Fact 2 holds on both versions, inside an HTTP 200 answer: `_refuse_stale_destination_id`'s signature
  (`NODE_NOT_FOUND` and 404 in the same error) is unchanged, and T015 matches it in the error whose `path[0]`
  is the alias of the `Update`.
- A not-found peer of an update (code review of 2026-12-16): the same code and status do not prove that the
  `Update`'s own id matched no node. Infrahub raises `NodeNotFoundError` for the node of the `id`
  (`NodeManager.get_one`, `backend/infrahub/core/manager.py`, line 1063 at `infrahub-v1.11.9` and 1069 at
  `infrahub-v1.12.5`, `identifier=id`), and also for a peer of the input that matches no node
  (`Relationship.get_peer`, `backend/infrahub/core/relationship/model.py`, line 396 at
  `infrahub-v1.11.9` and 393 at `infrahub-v1.12.5`, `identifier=self.get_peer_id()`). Both are answered
  `NODE_NOT_FOUND` with 404. The error's `extensions.data` tells them apart: the catalogue builds
  `NodeNotFoundData(node_kind=exc.node_type, identifier=exc.identifier)`
  (`backend/infrahub/graphql/error_formatter.py`, `_build_payload`, line 60 at `infrahub-v1.11.9` and 65 at
  `infrahub-v1.12.5`; the model in `backend/infrahub/errors/payloads.py`, serialized with `model_dump`). So
  `_proves_node_not_found` also requires `extensions.data.identifier` to equal the write's `known_id`. Any
  other `NODE_NOT_FOUND` of an `Update` alias, with a peer's id or without `data`, is Infrahub's refusal with
  its message and `wrote = None`. The field was read in the source; no measurement of this spec recorded
  `extensions.data` on the wire. Unit tests `test_node_not_found_that_does_not_name_the_update_id_is_infrahubs_refusal`
  and `test_node_not_found_on_the_update_alias_is_a_stale_id_proven_not_written`.
- Fact 3 holds on both versions, including 1.11.9: the answer sends `data` beside `errors`, so the aliases
  without an error are confirmed from `data` (R4); the P2 fallback does not apply. In the test, `m1` creates
  the name that `m0` created: its refusal shows that `m0` was committed before `m1` ran. `m2` refers to the
  tag of `m0` by its human-friendly ID, which shows that `m0` ran before `m2`. That `m1` ran before `m2` rests
  on graphql-core's serial execution, read in the code, not on this test. That a refused mutation wrote
  nothing is shown for a `Create` refused by a uniqueness constraint only; a refusal of another kind is not
  tested, so a refused operation keeps `wrote = None` (R8).
- The code of a refused create differs: `UNDEFINED_ERROR` on 1.11.9 and `UNIQUENESS_VIOLATION` on 1.12.5,
  both with HTTP status 422. R3 therefore cannot rely on a specific code to name a create of an existing node;
  it keeps Infrahub's message.
- Fact 4: no transient database error in 1,000 creates of one kind with a unique name each, on a branch. The
  kind locks do not depend on the branch at 1.11.9 (`get_lock_names_on_object_mutation` and its callers,
  read in the image's `/source/backend`), but the count was measured on a branch, not on the default branch,
  and for a kind without relationships. Whether writes to the default branch, or of kinds with
  relationships, meet transient errors is not known.

**Finding during implementation (T042, 2026-12-15)**: on the NetBox tier M benchmark at 20 and 5, against the
default branch of Infrahub 1.11.9, 2 of 6 `cold` applies stopped because Infrahub refused one `Create` of a group
with a database error: `IpamPrefixCreate` with "50N42: Unexpected error has occurred", and `DcimDeviceCreate` with
"The transaction read outdated data and cannot be recovered due to concurrent data modification. Retry the
transaction.", each `UNDEFINED_ERROR` with `http_status` 500 for its alias. Both runs ended `ambiguous`. None of
the 3 `cold` applies at 1 and 1 stopped. So the count of 0 transient errors of fact 4 does not hold for kinds with
relationships on the default branch at 5 requests in flight
([measurements/grouped-writes-report.md](measurements/grouped-writes-report.md)).

**Decision of the product owner, 2026-12-15 (spec D15)**: when Infrahub refuses a single aliased write with
a transient database error, the adapter sends that same `Create` or `Update` again, alone, a few times at most,
with a short wait and the stop signal read before each resend, never as the upsert. Reason given: each mutation
runs in its own transaction, which the database rolls back on that error, so it wrote nothing.

**How Infrahub reports such an error, read in the source on 2026-12-15** (`infrahub-v1.11.9` and
`v1.12.5-55-g52a00dea28`, the same at both; the driver `neo4j` 6.2.0 at 1.11.9 and 6.4.1 at 1.12.5):

- An exception raised in a mutation's resolver becomes a GraphQL error of that alias, whose `message` is the
  exception's `message` attribute (graphql-core `located_error`). Infrahub's formatter
  (`graphql/error_formatter.py`) adds `extensions.code` from its catalogue, which has no database error, so
  `UNDEFINED_ERROR`, `extensions.http_status` 500, and an empty `extensions.data`. The answer itself is HTTP
  200 (`graphql/app.py`). The Neo4j code and the GQL status of the error are not in the answer.
- For a Neo4j server error, the message is the server's message. The kept server log of run
  `20261215T0414-f403dae8` ties "The transaction read outdated data and cannot be recovered due to concurrent
  data modification. Retry the transaction." to `Neo.TransientError.Transaction.Outdated`, GQL status 50N27.
- "50N42: Unexpected error has occurred. See debug log for details." is the driver's own text
  (`_UNKNOWN_GQL_MESSAGE` in `neo4j/exceptions.py`, at 6.2.0 and 6.4.1): the `message` of a driver error that
  carries no server message, such as `SessionExpired`, `ServiceUnavailable` or `IncompleteCommit`, the last
  of which means the outcome of a commit is not known. It names no transient error class. It was answered for
  `IpamPrefixCreate`, whose server retry catches every `TransientError`, so it was not one.
- So the adapter counts as transient only an alias of an HTTP 200 answer with exactly one error, whose code is `UNDEFINED_ERROR`
  and whose message is exactly one of the messages that a server log tied to a `Neo.TransientError.*` code.
  Today that is only the `Transaction.Outdated` message. Any other error stays refused with `wrote = None`.
  This is a match on a message text, not on a code, because the answer holds no code; the driver documents
  that the message is not meant to be relied on in a program. A change of that text in a later Neo4j turns
  the resend off, and the apply stops as before.
- What runs after a mutation's transaction, in the same alias: for a create, `create_node` applies profiles
  in a second write when the node has profiles (`core/node/create.py`); `build_graphql_response` reads
  nothing for the selection `ok object { id }` (`Node.to_graphql`); and `emit_node_mutation_events` reads the
  database only for a group with member changes (`collect_ancestors`, `groups/parsers.py`) and for a thread
  (`events/generator.py`). An update's `@retry_db_transaction` covers its transaction and its answer. This
  structure is the same at 1.12.5 (`create_node`, `build_graphql_response`, the group and thread reads). At
  1.12.5 the events also read the labels of the node's peers after the commit
  (`core/changelog/relationship_getter.py`, `enrichment.py`), but that read runs under `log_exception_guard`,
  which logs and absorbs any exception, so it cannot fail the alias. So a transient error of a plain create or
  update comes from before or inside its transaction, which the database rolls back. The adapter therefore does not send again a write of a kind that inherits `CoreGroup` or
  `CoreThread`, a write that sets `profiles`, or a write that allocates from a resource pool, whose allocation
  this reading did not follow (`PreparedWrite.transient_resend`).
- An HTTP 500 for the whole request comes from an exception that escaped the GraphQL handler, written by
  `api/exception_handlers.py` with errors that name no alias. The handler awaits metrics after the mutations
  ran (`graphql/app.py`), so such an answer does not prove that nothing was written; its writes stay
  unconfirmed, as before.
- The bound: 3 resends of one write, after a wait drawn between half and all of 0.5 s, 1 s, then 2 s, so at
  most 3.5 s. The apply record and the end line of a grouped apply count the resends (`transient_resends`).

So the decision of this section that applies is: updates send the list as today; the stale-id refusal keeps
its signature; the aliases of a partly refused group are confirmed from `data`; a refused operation is
recorded with `wrote = None`; the count of transient database errors for the new ADR is 0 of 1,000.

The existing shrink and keyed-write tests passed on both versions unchanged (13 tests each). They still send
the upsert through `apply_planned_operation`, so they say nothing about `Update`; T016 moves them to the
`Create` and `Update` path.

**T002 (2026-12-14)**: `uv.lock` pins `infrahub-sdk` 1.24.0; `render_input_block`, `render_query_block` and
`render_variables_to_string` exist; `InfrahubClientSync._post(url, payload, headers=None, timeout=None,
retry_state=None)`, `_graphql_url(branch_name=None, at=None)` and `_request_headers(tracker=None,
priority=None)` match R4; `Config.model_copy(update={"rate_limit_retry_enabled": False, "retry_on_failure":
False})` returns a copy with both false, and a client built from it keeps them.

## R2. The mutation of each operation

**Decision**: a create renders `<Kind>Create`, an update `<Kind>Update`. Both take the input that
`_planned_write_node` and `node._generate_input_data(exclude_hfid=True)` produce today, from a node built as
new, so that no unmapped optional one-peer relationship renders as `null` (ADR 0012, spec D3). For an update,
the id is set on the node as today (`node.id = operation.destination_id`), which the SDK renders as
`data.id`. The selection of the answer is `ok` and `object { id }`.

In the one-at-a-time path, the adapter sends the same rendered mutation as a group of one, through the raw
request of R4, not with `node.save`, because `save` chooses the mutation from the node's state and would send an upsert or an
update of a node marked existing. The checks before the write (`UnkeyedCreateRefusedError`,
`UnaccountedIdentityComponentError`, `ReviewedPayloadFieldMissingError`, `NullRelationshipValueError`, the
emptied one-peer render check) stay, unchanged.

**Alternatives**:

- `node.save()` without `allow_upsert` for a create and `node.update()` for an update. Rejected: `update`
  renders a node marked existing, which sends `null` for unmapped optional one-peer relationships (ADR 0003,
  ADR 0012).
- A create keyed by human-friendly ID sent as `Upsert` only in a resume. Rejected: the existence check of R10
  keeps the product owner's rule in every path.

## R3. A create of a node that already exists

With `Create`, Infrahub refuses a create whose key exists. In a first apply this happens when the node was
created outside Sync after the plan, or by an earlier run that failed. **Decision**: the apply stops and
names the operation with Infrahub's message, `wrote = None` unless R1 shows a refused mutation writes
nothing; the operator makes a new plan, which records the node as an update. A resume does not send a `Create` for a
node whose key it finds (R10). It updates such a node only when the node's lineage shows that this import
wrote it; otherwise it refuses the operation before any write, as a first apply stops on it. This changes the behavior described in
[planned-write-and-apply.md](../../knowledge/planned-write-and-apply.md) ("a create whose identity already
exists converges onto the existing object"), and the documentation says so (FR-022).

## R4. The aliased request

**Decision**: one request per group, built as #485's `_render_upsert_request` does:

- each operation gets the alias `m<index>`, its index in the group;
- each mutation is rendered with `render_input_block` and `render_query_block` of
  `infrahub_sdk.graphql.renderers`, from `_generate_input_data` and `_generate_mutation_query`;
- the variables of all mutations are declared once (the SDK names each with a unique identifier);
- the request is sent as a raw request, not with `client.execute_graphql`: the adapter keeps a second SDK
  client, built from a copy of the adapter client's `Config` with `rate_limit_retry_enabled` false and
  `retry_on_failure` false, and calls its `_post(url=_graphql_url(branch_name=default_branch),
  payload={"query", "variables"}, headers=_request_headers(tracker="mutation-planned-group"))`. `_post` keeps
  the SDK's login, its new login after an expired token and its recorder, and returns the `httpx.Response`
  without reading it. The delta mutations of R5 go through the same path.

Why a raw request (independent review P2 and E3; read in infrahub-sdk 1.24.0 as installed,
`infrahub_sdk/client.py`):

- `execute_graphql` raises `graphql_error_from_response(errors=...)` as soon as the answer holds `errors`,
  and returns `response["data"]` only when it holds none (lines 2747-2758). The ids of the aliases that
  succeeded in a partly refused group are therefore lost.
- The SDK's resend after HTTP 429 (`RateLimitRetryHandler.send`, `infrahub_sdk/rate_limit.py`) is a property
  of the client: `_request` wraps every request of the client in it (lines 4435-4441). It sleeps with
  `time.sleep` and cannot read a stop signal (R8). No argument of one request turns it off, so a second
  client is needed.
- With the resend turned off, `execute_graphql` lets an HTTP 429 fall through to the JSON decoding of its
  body (lines 2736-2745), so the caller cannot read the status or the `Retry-After` and
  `X-Infrahub-Admission` headers. `_post` returns them.

Private SDK calls: `_generate_input_data` is called today; `_generate_mutation_query`, `_post`,
`_graphql_url` and `_request_headers` are added. ADR 0012 removed three private calls; this design brings
back one of them and adds three more. The new ADR records them (R13). A test pins the rendered request for
one create and one update, and a test pins the four private names, so an SDK change that alters them fails a
unit test. Whether `Config` accepts a copy with changed fields (`model_copy(update=...)`) is checked by T002.

**Answer**: the adapter reads the status, then the JSON body:

- HTTP 429: R8, "HTTP 429".
- A body that is not JSON, or a status other than 200 without a GraphQL body: every write of the group is
  not confirmed.
- A JSON body: `data["m<i>"]["object"]["id"]` confirms the write of alias `m<i>`; an error whose `path[0]` is
  `m<i>` refuses it; an alias with neither (`null` without its own error, or an error that names no alias)
  is not confirmed. The error messages of the answer are kept per alias, never the request's variables.

**Alternatives**:

- Keep `execute_graphql` and record the other aliases of a partly refused group as not confirmed (the design
  before the independent review). Rejected: a refused alias of 20 would leave 19 written operations
  unconfirmed, hold back the saved position, and send 19 more operations to the resume check.
- Turn off the SDK's 429 resend on the adapter's only client. Rejected: the reads of the plan and of peer
  resolution can be sent again safely, and keep the SDK's resend.

**Finding during implementation (T016 live run, 2026-12-15, Infrahub 1.11.9)**: the raw request raised its
`AuthenticationError` for an HTTP 403 without the `httpx.HTTPStatusError` as its cause, so
`classify_infrahub_error` read a missing permission as a refused token
(`test_a_missing_permission_is_recorded_as_a_missing_permission` failed). `_decode_mutation_answer` now raises
it from the `HTTPStatusError`, as `execute_graphql` does; unit test
`test_a_403_answer_keeps_the_status_on_the_cause_so_a_missing_permission_is_not_a_refused_token`.

### An HTTP 401 or 403 of a group request (code review of 2026-12-16)

**Question**: does Infrahub answer HTTP 401 or 403 to a mutation request before any mutation of it runs? Until
this review, every write of such a group was recorded as not confirmed.

**Reading of the source**, identical in `infrahub-v1.11.9` and `infrahub-v1.12.5` apart from line numbers (cited
as 1.11.9 / 1.12.5), in `backend/infrahub/graphql/app.py`:

- The request is authenticated first: `authentication_token(...)` (line 131 of 1.11.9) or
  `authenticate_connection(...)` (line 118 of 1.12.5). A refused token raises `AuthorizationError`
  (`backend/infrahub/auth/auth.py`, for example "Invalid token"), whose `HTTP_CODE` is 401
  (`backend/infrahub/exceptions.py`, line 278 / 351).
- `_handle_http_request` then checks the permissions of the analyzed query with
  `await self._evaluate_permissions(...)` (line 243 / 240). A missing permission raises
  `PermissionDeniedError`, whose `HTTP_CODE` is 403 (`exceptions.py`, line 293 / 366), and the handler
  re-raises it.
- Only after both does it run the query, `execute_graphql_query(...)` (line 274 / 271), and the answer of an
  executed query is always `JSONResponse(..., status_code=200)` (line 300 / 297). `execute_graphql_query`
  (`backend/infrahub/graphql/execution.py`) returns an `ExecutionResult` for a schema, parse or validation
  error and otherwise returns graphql-core's `execute`, which puts an error raised by a resolver, a
  `PermissionDeniedError` included, in that result. The docstring of `generic_api_exception_handler` says the
  same: an exception raised in a resolver never reaches it.
- The exceptions raised before the execution leave the application through the handlers registered in
  `backend/infrahub/server.py` (`add_exception_handler(ForwardableError, ...)` and `(Error, ...)`, line
  248-249 / 256-257). `generic_api_exception_handler` (`backend/infrahub/api/exception_handlers.py`)
  answers a path under `/graphql` with `_graphql_envelope`: `data` null, and one error per message whose
  `extensions` hold the catalogue `code` (a name), `http_status` and `data`; the answer's status is the
  exception's `HTTP_CODE` (line 74 of both).

**Decision**: an HTTP 401 or 403 answer whose body is that envelope (`data` null, at least one error, each
with a string `extensions.code` and an `extensions.http_status` equal to the status of the answer) proves
that no mutation of the request ran. Each write of the group is then refused with `wrote = False`, with
Infrahub's message, and the SDK's `AuthenticationError`, raised from the `httpx.HTTPStatusError`, stays the
error of each write, so `classify_infrahub_error` still tells a missing permission from a refused token. Any
other 401 or 403, such as one from a proxy in front of Infrahub, proves nothing and leaves every write
unconfirmed, as before. This applies to the first request of a group only: a 401 or 403 on a page of an
ADR 0074 delta comes after the node's `Update` ran, and the resend after a transient database error keeps its
earlier handling. Unit tests `test_infrahubs_own_401_or_403_refuses_every_write_of_the_group_as_not_written`
and `test_a_403_without_infrahubs_envelope_leaves_the_group_unconfirmed`.

## R5. Operations sent alone, and the ADR 0074 delta

**Decision**:

- An operation on a kind whose schema supports file objects, or with an edge allocated from a resource pool
  (`clear_lineage_on_pool_edges` finds one), is a group of one.
- An operation with a relationship of 10 or more peers to resolve (`_LARGE_RELATIONSHIP_PEERS`, the
  threshold of ADR 0074) is a group of one, so that a large peer list cannot make a group of 20 exceed the
  SDK's 60 s timeout and leave all 20 unconfirmed (critique E3). If it is an update, its delta follows its
  `Update` in the same way as below.
- An update whose current peers are read only because an owner is set (fewer than 10 peers to resolve)
  stays in a group. Its current-node read happens in the preparation, on the dispatching thread.
- The delta of an ADR 0074 update: its `RelationshipRemove` and `RelationshipAdd` mutations are sent by the
  worker thread of its group, after the group's answer confirmed its `Update`, one page per mutation as
  today, through the raw request of R4. This holds also when another alias of the same group was refused:
  a confirmed `Update` still gets its deltas. The worker thread checks the stop signal of R8 before each
  page. The operation counts as applied only when every delta mutation was answered without error. A
  failed delta mutation makes the operation failed with `wrote = None`; a delta not sent because the stop
  signal was set makes the operation not confirmed.
- File objects: whether an operation of a saved plan can carry file content is not known. Its payload is a
  reviewed mapping of values, and #485 says that only `save` uploads a file. Before such an operation moves
  from `save` to the new mutation, a task reads the SDK's `save` path for a node with file object support and
  records whether it uploads anything for a planned payload; if it does, such operations keep a `save` of
  their own, with `Create` semantics for a create, and the update path is decided then.

**The SDK's `save` path for a kind with file object support (T010, 2026-12-15)**, read in infrahub-sdk 1.24.0
as installed (`infrahub_sdk/node/node.py`, `InfrahubNodeSync.save` and `InfrahubNodeSync.create`): the apply
called `save(allow_upsert=True)`, which always goes to `create()`. For a node with file object support,
`create()` raises `ValueError` ("Cannot create … without file content") when no content was set with
`upload_from_path` or `upload_from_bytes`, before any request. The apply never sets file content: a planned
payload is a mapping of values. So `save` uploaded nothing for a planned payload; it refused every planned
create and update of such a kind on the client, before any request. The raw path of R4 has no such client-side
refusal.

**Decision of the orchestrator (2026-12-15, T013/T014 chunk)**: keep the behaviour from before this spec.
`prepare_planned_write` refuses every create and update of a kind with file object support, after every other
check of the write (where `save` ran), with the SDK's class (`ValueError`) and text ("Cannot create `<Kind>`
without file content. Use upload_from_path() or upload_from_bytes() to provide file content before saving.").
No request is sent. `ValueError` is outside `OPERATIONAL_APPLY_FAILURES`, so the apply treats it as a defect,
as it did at `d014c3420` (the loop caught only `GraphQLError` around `save`): it propagates unchanged with the
apply record attached. Tests: `test_an_operation_of_a_kind_with_file_objects_is_refused_before_any_request_as_before`
(`tests/adapters/test_infrahub_grouped_writes.py`) and
`test_a_file_object_refusal_of_the_preparation_propagates_unchanged_with_the_record`
(`tests/plan/test_grouped_apply.py`). So the first case of FR-006 (an operation of a kind with file objects
is sent alone) is never reached: no such operation is sent. What Infrahub answers to a `Create` without a
file stays unknown.

**Alternative**: group the delta mutations too. Rejected for this spec: the `changed` scenario's figures do
not show the deltas as a cost; measured cost first.

## R6. Group formation and the order of writes

**Decision**: the engine walks the stored order and forms groups:

- a recorded delete is recorded as skipped and does not close a group;
- a group closes at `write_batch_size` operations, at a change of tier, before an operation sent alone, and
  before an operation that refers to a peer written by the open group or by a group in flight;
- at a change of tier, and before an operation whose peer is written by a group in flight, the engine waits
  until every group in flight is answered (a barrier);
- the peers of an operation are resolved when it joins a group, so the barrier must come first.

The peer check compares the reference's canonical identity (the key of `PeerResolver._key`) with the
identities of the operations in the open group and in flight. A reference to a generic kind (a peer kind
that is not a node kind of the plan) is compared on its identity alone, for every kind of the open group and
in flight, which can close a group too often but never too late. The stored order already places a peer of
another kind in an earlier tier, except in the three cases of
[planned-write-and-apply.md](../../knowledge/planned-write-and-apply.md#peer-resolution): self-references,
an optional edge dropped to break a cycle, and an explicit `order:`. Under `order:`, `tier_of` gives each
kind its own tier (`infrahub_sync/plan/derive.py`), so groups hold one kind.

**Alternatives**: a group of one kind, as #485 does. Rejected: the stored order sorts by tier, then by
operation id, a hash, so the kinds of one tier alternate and such groups would hold about one operation.

## R7. The engine boundary and other destinations

**Decision**: a new `runtime_checkable` protocol `GroupedWriteDestination` in
`infrahub_sync/plan/write_surface.py` (contracts/grouped-write-surface.md):

- `write_group_limits() -> WriteGroupLimits`: the batch size and the number of groups in flight;
- `prepare_planned_write(operation, peers, existing_id) -> PreparedWrite`: every check and the render, on
  the dispatching thread; raises the same refusals as today;
- `send_planned_group(writes, stop) -> GroupOutcome`: one request and its deltas; safe to call from a worker
  thread; touches no resolver and no store; `stop` is the engine's stop signal (a `threading.Event`, R8),
  read before each request it sends;
- `existing_create_ids(operations, peers) -> Mapping[str, ExistingNode]`: the resume's existence read and
  lineage check (R10).

`Potenda.apply_plan` uses `grouped_apply.apply_in_groups` whenever the destination is a
`GroupedWriteDestination`, at every limit: with limits 1 and 1 each group holds one operation and one group
is in flight, so the resume's existence check (R10) runs at every setting (critique E1). The current loop
runs unchanged only for a destination without the capability. `apply_planned_operation` of the Infrahub
adapter stays, for the protocol and for direct callers, as a prepare and a send of a group of one. Two real callers justify the protocol (constitution, principle VII): the grouped
Infrahub path, and Peering Manager (#479) and every destination without the capability.

## R8. Threads, the write lock and the progress

**Decision**:

- A `ThreadPoolExecutor(max_workers=write_concurrency)` runs `send_planned_group`. Everything else runs on the
  dispatching thread: group formation, peer resolution, the render, `ownership.before_operation()` before
  each group, `progress.should_stop()`, `peers.remember`, the progress calls and the record.
- `ownership.before_operation()` runs once before each group is submitted. The guard holds one PostgreSQL
  session (apply-guard.md), so two threads must not use it at once. Since the second code review of
  2026-12-16, a worker thread also runs it before each resend that follows a wait, under a lock of the engine
  that serializes every proof (see "Second code review of 2026-12-16" below). The profile measured 2.3 s of wall time
  for 10,213 checks; at 20 per group, about 511 checks.
- When a group is answered, the engine records its outcome, calls `peers.remember` for each confirmed id,
  then reports `committed(index, operation)` for every position from the last reported one up to the first
  position not yet applied. `committed` is therefore called in stored order, never ahead of a commit.
  `kind_finished` is called as today, in stored order, as commits are reported.
- On the first failure, or when `should_stop()` returns true, or when the lock check raises, the engine
  submits no new group, waits for every group in flight, records their outcomes, calls `stopped(index)` with
  the first position not applied, and raises. The worker threads share the SDK client object, as #485's
  `_WriteQueue` does; the SDK 1.24.0 opens a new `httpx.Client` for each request
  (`_default_request_method`, `infrahub_sdk/client.py`), so no HTTP connection is shared.
- A group is not sent when it would put more than `write_batch_size × write_concurrency` creates and updates
  between the first operation not yet answered and the last operation sent (independent review E4). The
  limit on groups in flight alone does not bound that distance: when one group waits, for example on HTTP
  429, later groups are answered and free their places while the saved position stays behind the waiting
  group. With this rule, rule 3 of the uncertain window (data-model.md, 500 creates or updates plus
  `group_span`) is a real bound.

The progress observer saves after 500 commits or 30 s, as today; the number of saves does not change.

**Interrupts and defects** (first critique E2, independent review E3): any exception on the dispatching
thread that is not an operational failure (a cancellation of the flow, `KeyboardInterrupt`, a defect in Sync)
stops the loop at once. The engine then:

1. cancels the groups that are queued and not started;
2. sets the stop signal, a `threading.Event` that each worker thread reads before every request it sends: the
   group's request, each page of its delta mutations, and each resend after HTTP 429;
3. waits for the groups already running (`executor.shutdown(wait=True)`), and records their outcomes; a
   group whose request was not sent because of the signal is recorded as failed with `wrote = False`, and an
   operation whose delta pages were cut short by the signal as not confirmed;
4. sets `last_sent_position`, calls `stopped`, and re-raises the original exception with `apply_record`
   attached, as the current loop does.

The write lock is released only after that wait: the stage leaves its write-lock block
(`infrahub_sync/service/flow.py`, [apply-guard.md](../../knowledge/apply-guard.md)) only when `apply_plan`
returns or raises, and `apply_plan` raises only after step 3. So no worker thread of this execution sends a
request after a resume can take the lock. The wait lasts at most one request for each running thread: a
thread finishes the request it is sending, which the SDK client's `timeout` bounds (60 s by default), and
sends no other. A wait before a resend after HTTP 429 ends at once when the signal is set (`stop.wait(delay)`,
not `time.sleep`).

The signal is also set when the write-lock check raises, because another execution may then hold the lock.
It is not set on an operational failure of a group or when `should_stop()` returns true: the lock is still
held, so the running groups finish their resends and delta pages, and their operations end applied or
refused rather than half written. This is a decision of this spec; independent review E3 asked for the
signal on an interrupt and a defect.

A group whose wait before a resend ends on the signal received only shed HTTP 429 answers, so none of its
mutations ran: its operations are refused with `wrote = False`.

**HTTP 429** (independent review E3 and E6): the SDK's resend after HTTP 429 cannot read the stop signal
(R4), so it is off for group requests, and the adapter resends itself. Which 429 answers it resends is a
decision of this spec, from Infrahub's admission code; independent review E6 asked only to restate the
assumption and to state the longest wait.

- It resends only an HTTP 429 that carries the header `X-Infrahub-Admission: shed`. Infrahub's admission
  layer writes that answer before any handler runs, and its source says that a client may resend a request
  that is not idempotent against a 429 "only if the handler never ran, and the body alone cannot promise
  that" (`backend/infrahub/api/admission/middleware.py`, present at `infrahub-v1.11.9` and at
  `v1.12.5-55-g52a00dea28`; the oldest tag that holds it is `infrahub-v1.11.3`).
- An HTTP 429 without that header, for example from a proxy in front of Infrahub, is not resent: every write
  of the group is not confirmed, and the apply stops. An Infrahub older than `infrahub-v1.11.3` sends no
  marker, so against it every HTTP 429 to a group stops the apply.
- The wait before each resend is the `Retry-After` of the answer, at most `rate_limit_backoff_max`, or the
  SDK's jittered backoff from `rate_limit_backoff_base` when the header is absent; the same rule as
  `RateLimitRetryHandler.next_delay`.
- The bound: at most `rate_limit_max_retries` resends for one group, each after a wait of at most
  `rate_limit_backoff_max`. At the defaults (30 and 60 s) a group waits at most 30 × 60 s = 1,800 s, plus
  the time of its requests. This is the same bound as the SDK's own resend at the defaults of #485, and the
  two settings have no upper limit; what changes is that the stop signal ends the wait. The write lock gives
  no other bound, because it is a PostgreSQL session lock with no time limit (apply-guard.md).
- When the resends are used up, the last answer was still a shed 429, so no handler ran: every write of the
  group is refused with `wrote = False`, and the apply stops.
- `rate_limit_retry_enabled: false` turns the adapter's resend off: a shed 429 then refuses the group at once,
  with `wrote = False`.

During that wait the dispatching thread runs no write-lock check for the waiting group. Since the second code
review of 2026-12-16, the worker thread proves the write lock itself before each resend (see below), so the
check that authorized the group no longer stands for a resend sent minutes later. The new ADR records the
longest wait (R13).

**Finding during implementation (T018–T021, 2026-12-15)**:

- The stop rules of T020 were already in `grouped_apply.py` from T013. The engine tests of T018 passed against
  them unchanged; T020 needed no code change.
- A shed HTTP 429 to a page of an `Update`'s relationship changes (ADR 0074) is sent again by the same rule as
  the group's request, because each page is a mutation request (FR-021). When its resends are used up, the
  operation is refused with `wrote = None`, because its `Update` ran; when the stop signal ends the wait, the
  operation is not confirmed.
- The adapter reads the four `rate_limit_*` values from the destination settings, beside `write_batch_size`
  and `write_concurrency`, with the defaults of R11 (`rate_limit_max_retries` 30). It does not read them from
  its SDK client, whose `rate_limit_retry_enabled` is false for mutations. T033 only adds the checks of the
  settings and passes them to the SDK's `Config` for reads.
- The delay follows `RateLimitRetryHandler.next_delay` but is written in the adapter, so it does not depend on
  that SDK class.
- A refused group whose last answer was a shed HTTP 429 carries the new `WriteRequestShedError`
  (`plan/errors.py`, `wrote = False`), whose next action says to wait or lower the write settings, then make a
  new plan. An HTTP 429 without the marker raises the SDK's base `Error` from the `HTTPStatusError`, and the
  group is not confirmed.

**Log line** (critique E6): at the end of a grouped apply, successful or not, one `structlog` line gives
the run id, the number of groups sent, `batch_size`, `concurrency`, and the counts of applied, failed and
unconfirmed operations. No value of a node, no message of Infrahub (the record holds those).

**Known limit** (critique E4): the current-node reads of ADR 0074 updates run on the dispatching thread, one
after the other, while groups wait. The profile of the `changed` apply (R12) measures whether they matter.

### Second code review of 2026-12-16

- While the engine waits for the running groups after an interrupt or a defect, a worker can raise an
  exception that is not an `Exception`, such as `asyncio.CancelledError` or `KeyboardInterrupt`, from
  `future.result()`. That exception is now logged with its class and positions, like any other error of the
  wait, and its group stays not confirmed. The engine still records the apply, calls `stopped` and raises the
  error that started the stop. Before, the worker's exception replaced that error and the record and the
  `stopped` call were skipped.
- The engine reads the answers of every finished group before it submits a group, not only before it
  prepares an operation. Before, an operation sent alone right after the open group was submitted even when
  the open group had already been refused, because no answer was read between the two submissions.
- The engine no longer keeps every group it sent until the end of the apply. When a group is answered, it
  keeps only what the record and the end log need: the highest position sent and the number of groups sent.
  The rendered writes of an answered group are then released, so a large plan does not hold every rendered
  mutation in memory. A group cancelled before it started is not counted as sent, as before.
- A resend after a shed HTTP 429, or after a transient database error, could go out after the write lock was
  lost, because the dispatching thread waits for the running groups and proves the lock only before it
  submits a group. The stop signal the engine passes to `send_planned_group` now proves the write lock at the
  end of each `stop.wait(delay)` that the signal did not end, through `ownership.before_operation()`. One
  lock serializes every proof, from the dispatching thread and from the worker threads, because the guard
  holds one database session. When the proof fails, the engine keeps its error, sets the stop signal and the
  wait returns true: the destination sends nothing more, a group waiting after a shed HTTP 429 is refused
  with `wrote = False` and `sent = False`, and a write waiting after a transient database error keeps the
  refusal of its last answer (`wrote = None`, `sent = True`, because Infrahub refused the first send; only the
  resend is not sent). After the running groups return, the engine raises the error of that proof with
  the record, as for a lock lost before a group. The protocol keeps its signature; the contract states that a
  wait before a resend can end on a lost lock.

## R9. The apply record, the failure record and the uncertain window

An HTTP 401 or 403 that Infrahub answered itself, with its error envelope, refuses every write of the group
with `wrote = False` (code review of 2026-12-16); the reading of the source is in R4, "An HTTP 401 or 403 of
a group request".

**Decision**: `ApplyRecord` gains three fields (data-model.md, contracts/apply-record.md):

- `failed_operations`: each operation Infrahub refused, or a check refused, with `wrote` and the message;
- `unconfirmed_operations`: each operation sent whose outcome is not known: a group that failed as a whole
  (timeout, lost connection, a body that is not JSON, an HTTP 429 without Infrahub's shed marker), an alias
  that the answer neither confirms nor refuses, or an `Update` whose delta pages were cut short (spec D6). An
  alias that answered with its node's id is applied, even when another alias of its group was refused
  (independent review P2);
- `last_sent_position`: the highest plan position sent to Infrahub by this execution.

`failed_operation` stays, naming the first operation of `failed_operations` or `unconfirmed_operations` in
plan order, and `failed_operation_wrote` its `wrote`. `may_have_partially_written` becomes true when any of
those operations has `wrote` other than `False`. The summary keys add `failed_operations`,
`unconfirmed_operations` and `last_sent_position`. The service's failure record
(`failure_cause.py`, `flow.py`) stores the same keys; the CLI prints the counts and the first five
operations; the client model gains the fields as optional.

The uncertain window (`resume_view.uncertain_window`) ends at `last_sent_position` when the failure record
of the latest write execution carries it, and at the failing operation otherwise (records written before
this change). When the last save is known to have succeeded and no failure record names a position, the
window runs through the 500th create or update plus `group_span` (`write_batch_size × write_concurrency`),
which the observer adds to the progress document; the distance rule of R8 keeps the operations sent within
that span. `_last_save_succeeded` compares the marker with the
highest applied position below the first failed or unconfirmed one, instead of `applied[-1]`.

**Finding during implementation (T013, 2026-12-15)**: `GroupOutcome` gained an optional field `errors`
(position → exception, not part of its equality). The adapter fills it with the exception the one-at-a-time
write raised for each refused or unconfirmed write (Infrahub's `GraphQLError`, `StaleDestinationIdError`, the
transport or authentication error of the request). Without it, the engine could not keep the behaviour of the
one-at-a-time loop that tests pin through `Potenda.apply_plan`: the uniqueness remedy, the classification of a
timeout and of a refused token, and the failure's cause chain
(`tests/adapters/test_infrahub_planned_write.py`). The engine reads it only to describe the failed operation
and to chain it as the cause of `OperationApplyFailedError`; `Refusal.message` is unchanged. With no exception,
the engine's summary says only "a refusal by the destination" or "a write whose outcome the destination did not
confirm". T022 still has to list the refused operations and to replace the fallback "re-applying the plan
converges it", which is false for a refused `Create`.

The engine prepares an operation before the write-lock proof of its group (R8), so the first operation's
preparation, with its peer reads, now precedes the first proof; `tests/plan/test_apply_gate.py` changes its
expectation accordingly. The real Infrahub adapter has `existing_create_ids` only as a placeholder that raises
`NotImplementedError` until T027, so that it is a `GroupedWriteDestination`; the engine does not call it before
T028.

**Finding during implementation (T022–T024, 2026-12-15)**:

- `_failure_reach_and_remedy` also serves the one-at-a-time loop of other destinations, so it is unchanged.
  The grouped apply uses `_grouped_reach_and_remedy`, which reads the whole record: the first failed
  operation can be proven not written while a later one was refused or not confirmed. It never advises
  applying the same plan again. A stale id, the three resume refusals and `WriteRequestShedError` keep their
  own next action when nothing else may have written.
- For the same reason, `OperationApplyFailedError` and the verdict of `flow.py` (`interrupted`/`ambiguous`)
  now read `may_have_partially_written` instead of `failed_operation_wrote`.
- The failure's message lists the first five refused operations, each message cut to 200 characters, and
  counts the others. The CLI prints the count and the first operation, as contracts/apply-record.md shows,
  not the first five that this decision states.
- The service's failure record redacts each refused operation's message again with the run's secrets and caps
  it at `MAX_REJECTED_WRITE_MESSAGE` (`failed_operations_evidence`), so a destination other than Infrahub
  cannot store an uncapped message. The client model sets no length limit on the message, so a long one
  never makes the CLI drop the whole failure record.

**Finding during implementation (T025, T029, T030, 2026-12-15)**:

- The grouped apply gives its `batch_size × concurrency` to the progress observer through an optional method
  `uses_group_span`, before its first group; an observer without it is not asked. `ApplyProgress` gained the
  optional field `group_span` (at least 1), so each marker the worker saves carries it.
- `last_sent_position` ends the window only when it is a number. The one-at-a-time loop never sets it, and a
  grouped apply that sent nothing records `null`; the window then ends at the failing operation.
- A marker without `group_span` is read as 1, so the window after a successful save holds 501 creates and
  updates instead of 500. The tests that pinned 500 now pin 501.
- `_last_save_succeeded` takes the plan's operations, to find the highest applied position below the first
  failed or unconfirmed operation of the record.

**Second code review of 2026-12-16**: the window's end came only from the latest write execution's record.
When a first apply sent up to position 99 with the marker at 19, and a resume then sent up to 39 and failed,
the window was 20 to 39, and positions 40 to 99, which the first apply may have written, were left out. The
end is now never before the highest position an earlier write execution sent and the marker has not passed.
The failure records are stored by purpose, so a second resume replaces the first resume's record; reading the
stored records alone would lose what the first resume sent. So each write execution's failure record carries
`carried_last_sent_position`, the highest position the records stored before it name, its own carried
position included, and the view takes the largest of that position and the earlier records still stored. The
window never ends before that position, and the position does not replace `last_sent_position`: a latest
execution that recorded no failure still leaves every remaining operation uncertain.

Known limit: only positions that a stored failure record names are carried. An earlier execution killed before
it wrote a record had a window that ran to the end of the plan, or through 500 commits plus `group_span`; once
a later execution writes a record, that end is no longer counted. `carried_last_sent_position` is written only
in the failure record of a write stage (`apply`, `sync`, `resume`).

**Alternatives**: keep one `failed_operation`. Rejected: a group can fail on several operations, and the
others in flight can be confirmed or not; the operator must read each from the run (constitution II).

## R10. The resume's existence check

**Decision**: `apply_plan` gains a keyword `resume: bool`, which the service's resume stage sets
(`infrahub_sync/service/flow.py`, where `stage == "resume"`). It is not derived from `start_after`, because
`resume_start_after` returns `None` when the stopped execution saved no position (a worker killed before
its first save after 500 commits or 30 s), and such a resume starts at the first operation. When `resume` is
true, the engine asks `existing_create_ids` for the creates of each group before it prepares them, one query
per kind of the group.

The value crosses three calls between the stage and the engine (independent review E10), and each passes it
on:

1. `execute_run` and `_execute_apply_operation` in `infrahub_sync/execution.py`, which the resume stage of
   `infrahub_sync/service/flow.py` calls;
2. the plan applier's `apply_plan` in `infrahub_sync/utils.py`, which calls the engine;
3. `Potenda.apply_plan` in `infrahub_sync/potenda/__init__.py`.

A test checks that the resume stage reaches `Potenda.apply_plan` with `resume=True`: a value lost on the way
would leave `resume` false, and the resume would send `Create`.

**The key** (independent review E1) is the first key that the create coverage check finds complete, in the
order the check reads them: the human-friendly ID, then each uniqueness constraint
(`infrahub_sync/plan/keying.py`; `writable_convergence_reason`, `refuse_unkeyed_create_coverage`). A kind whose
human-friendly ID holds a value that the server allocates (`_has_unwritable_hfid_component`) is therefore keyed
on the constraint its create covers. Each relationship component is filtered on `<relationship>__ids` of the
resolved peer. `verify`'s create key is not reused as it is: for a kind without a human-friendly ID it leaves
out a constraint component that is a relationship
([planned-write-and-apply.md](../../knowledge/planned-write-and-apply.md#the-progress-marker-and-resume)), so
one match could be another parent's node and the resume would update the wrong node.

The read reuses `_create_filters` and `_node_create_key` of `infrahub_sync/adapters/infrahub.py`, which already
read the keys of many creates of one kind in one query and match each node on its whole key. A key with a
component that has no value, or whose peer resolves to no node, cannot be filtered: the resume refuses it
before any write (`CreateKeyUnfilterableError`, `wrote = False`) and the operator makes a new plan. It is
never read as "no node". The reader `_planned_create_key` returns `None` for that case today, which means "no
node can match" in `verify`; in a resume, that reading would send `Create`.

**The lineage of a found node** (independent review P1, decided when the review was applied). A create of the
plan writes the run's source on every attribute value and relationship edge it sends
([ADR 0031](../../adr/0031-an-import-writes-as-the-account-of-its-token.md); `source=lineage.source.id` in
`apply_planned_operation`). The source is always set: it is the node the sync configuration names in `source`, or the
import account when it names none (`ResolvedLineage.source`; the manifest records its kind and name in
`PlanLineageRecord.source`). The owner is not used, because it is `None` when the sync configuration names no owner. So
the existence read asks for the properties of the key's attribute values (`property=True` of the SDK's
`filters`), and compares the `source` id of each with `lineage.source.id`, which the apply resolved before its
first write:

- No node: the create is sent as `<Kind>Create`.
- One node whose key attributes all hold the run's source: the create is prepared as an update with that id
  (`existing_id`), and sent as `<Kind>Update`. Its record entry keeps its original operation id and action.
- One node with another source, or none: the resume refuses the operation before any write
  (`CreateNodeExistsError`, `wrote = False`), as a first apply stops on it. The message names the kind, the
  key and the node's id, says that the node exists in Infrahub and was not written by this import, and that a
  new plan records it as an update.
- Several nodes: the operation is refused before any write (`CreateKeyAmbiguousError`, `wrote = False`).

For a key with no attribute (only relationship components), the source of the key's relationship edges is
read instead. In infrahub-sdk 1.24.0, `property=True` adds `source { id }` to the query of each attribute
(`Attribute._generate_query_data`, `infrahub_sdk/node/attribute.py`) and to the `properties` of each
relationship edge (`RelatedNode._generate_query_data`, `infrahub_sdk/node/related_node.py`). That is the query
the SDK builds; the answer of a live Infrahub is checked by the tests of T026 against a double and by T031
live.

Limits of the lineage check:

- It shows that a run with the same source wrote the node, not that the stopped execution did. An earlier run
  of the same configuration, or another configuration that names the same source or uses a token of
  the same account, also matches.
- Whether an edit of a value in Infrahub changes its source is not known. If it does, such a node is refused,
  and a new plan settles it.

**A found create is prepared as an update** (independent review E2): the owner goes only on the edges it adds,
and the current-peer read and the delta of ADR 0074 apply, as for an update of the plan. In
`apply_planned_operation` today these depend on `operation.action == "update"`; `prepare_planned_write` takes
them from `existing_id` as well. The record entry keeps the action `create`.

Every create of the resume is checked, not only those of the uncertain window: the engine does not hold the
window, and the window can run to the end of the plan after a killed worker. The cost is one read per kind
and group in a resume only. A first apply sends no read.

**Finding during implementation (T026–T028, T031, 2026-12-15)**:

- The key is chosen by `first_complete_key` (`infrahub_sync/plan/keying.py`), which shares its loop with
  `writable_convergence_reason`, so the check and the coverage check cannot choose different keys. A
  relationship component must be of cardinality one and name one peer that resolves to one node; otherwise,
  and for a component without a usable value, a kind the destination does not declare, or a create with no
  complete key, the answer is `unfilterable`.
- `ExistingNode` gained two optional fields that are not part of its equality: `key` (the values the check
  filtered on, a relationship by its peer's identity) and `component` (`ExistingNode.unfilterable_on`). The
  three errors need a key or a component, and the engine has neither otherwise. The engine raises the error
  inside the preparation step, so it is recorded as a refusal before any request, with `wrote = False`.
- The walk prepares each operation when it joins a group, so the engine asks for a window of creates: from
  the create it prepares, until a change of tier, an operation whose peer the open group, a group in flight or
  an earlier operation of the window writes, or `batch_size` operations. A child whose parent this resume has
  not written yet is therefore checked after the parent's group is answered. At limits 1 and 1 this is one
  read per create.
- One read is one `client.filters` call for each kind and key shape, with `property=True`; the SDK reads its
  pages. The unit tests count `filters` calls (one for 20 creates of one kind), not HTTP pages.
- An error of the read (an SDK or transport error) is raised from the preparation step: an operational one is
  recorded as a refusal with `wrote = None`, as `_wrote` reads it; a defect propagates.
- In infrahub-sdk 1.24.0 the `source` of an attribute is a `NodeProperty` (`.source.id`), and the `source` of a
  relationship edge is the id as a string. Live on Infrahub 1.11.9 (T031, 2026-12-15), the key values that
  a grouped apply wrote hold the import account as `source`, and a tag created without a source is refused
  with `CreateNodeExistsError`.
- A key of relationship components alone is not reachable: Infrahub 1.11.9 accepts only the relationship's
  name in a uniqueness constraint (`["team"]`; `team__name__value` is refused with "cannot use attributes of
  related node, only the relationship"), and the create coverage check (`unkeyed_create_coverage_reason`)
  refuses such a component because the identity holds a nested peer there. A kind without a human-friendly ID
  whose constraint holds a relationship, such as (device, name), is refused by the coverage check before any
  write, so the existence check reads it but the preparation refuses it. The live answer for the `source` of
  a relationship edge read as a key is therefore not known.
- `resume` crosses a fourth call that this decision does not name: `_run_apply_lifecycle` in
  `infrahub_sync/execution.py`. `execute_run` takes it as the private keyword `_resume`. Automatic resume
  (ADR 0056) submits the same `resume` stage of `flow.py`, so the one place that sets it covers both.

**Second code review of 2026-12-16**:

- `verify` (`read_planned_nodes`) read a create on its human-friendly ID, while this check reads it on the first
  key its create coverage check finds complete. For a kind whose human-friendly ID holds a value the server
  allocates, such as a ticket number, `verify` found no node and reported `missing` for a ticket that exists
  and differs, and an automatic resume goes on after `missing`. Both reads now choose the key with one
  function, `_create_key_paths`. When no key is complete, `verify` still reads the human-friendly ID or, for a
  kind that declares none, the identity's direct values, as before; a key peer that resolves to no node is
  still `missing` for `verify`.
- Both reads matched a node's key against the create's key by comparing JSON texts, so a planned 42.0 did not
  match a number read back as 42. A component of a numeric attribute is now compared by its numeric value;
  every other component keeps its JSON text, so the texts "042" and "42" stay two keys. The numeric kinds are
  those of the SDK's schema in infrahub-sdk 1.24.0: `Number`, `NumberPool` and `Bandwidth`. That SDK refuses
  any other kind name, so a `Float` or `Decimal` attribute cannot reach this adapter today; both names are
  compared as numbers too, in case a later schema declares them. A boolean is never compared as a number.
  The query filter (`_create_filters`) still sends the planned value as it is. Whether Infrahub's
  `<attribute>__values` filter of a `Number` attribute matches a planned 42.0 against a stored 42 is not
  known: the unit tests answer every node of the kind, and no live test covers it.

**Alternatives**:

- Send `Create` and, on a "node exists" refusal, read the node and send `Update`. Rejected: the refusal
  would have to be recognized from Infrahub's message text.
- Update every node the check finds, whatever its lineage (the design before the independent review).
  Rejected: a resume would then update a node created outside Sync, while a first apply of the same plan
  stops on it (spec D2).
- Use the `verify` report. Rejected: it is stored for at most 2,000 operations and can be stale.

## R11. Settings

**Decision**:

- `write_batch_size` and `write_concurrency`: integers of at least 1, checked by
  `infrahub_positive_int_setting` in `capabilities.py` (findings `invalid-write-batch-size`,
  `invalid-write-concurrency`) and listed in `allowed_settings` of `infrahub.adapter.json`. Defaults 20 and
  5, the product owner's decision of 2026-12-15 (spec D16); they were 1 and 1 until then (critique X1). The
  concurrency default is 5, not `max_concurrent_execution`. The checks moved to
  `infrahub_sync/configuration/infrahub_write_settings.py` on 2026-12-15, because `capabilities.py` passed
  Pylint's limit of 1,000 lines. The defaults are two constants,
  `DEFAULT_WRITE_BATCH_SIZE` and `DEFAULT_WRITE_CONCURRENCY`, so the answer changes two lines and the
  documentation.
- `rate_limit_retry_enabled`, `rate_limit_max_retries`, `rate_limit_backoff_base`, `rate_limit_backoff_max`:
  passed by `infrahub_sdk_config` to the SDK's `Config`, which has these four fields in SDK 1.24 (defaults
  true, 10, 0.5, 60.0). Sync sets `rate_limit_max_retries` to 30 when the setting is absent, as #485 does.
  The SDK's resend applies them to the reads; the adapter's own resend of group requests (R8) applies the
  same four values, and the client of group requests has the SDK's resend off.
- `retry_on_failure` is not set and stays at the SDK's default, false: a group of creates sent again after a
  timeout could create nodes twice.

The settings belong to the configuration version; a plan made with one version applies only with it.

**Findings during implementation (T032–T035, 2026-12-15)**:

- `rate_limit_backoff_max` is compared with `rate_limit_backoff_base`, or with the SDK's base, 0.5, when the base
  is not set. When the base is itself refused, it has its own finding and the maximum is checked alone, so one
  wrong value gives one finding. A value of `null` counts as not set, as for the other settings of the adapter.
- A boolean is refused for every numeric setting: in Python `True` is an integer.
- `infrahub_sdk_config` set `rate_limit_max_retries` to 30 whenever the setting was absent, from T034 on. The
  SDK's environment variable `INFRAHUB_RATE_LIMIT_MAX_RETRIES` then had no effect, and the branch review of a
  scheduled run (`infrahub_sync.service.branch_review`) resent a read up to 30 times after HTTP 429, not 10.
  Corrected in phase 9 (2026-12-15): the number of resends is the sync configuration's setting, else the environment
  variable (read in any letter case, as the SDK reads it), else 30 for the destination adapter and its own
  resend of group requests. The branch review passes no default, so without a setting it keeps the SDK's
  behavior before this spec: the environment variable, else 10. A setting of the sync configuration applies to both.
- The settings check of registration and the adapter share the checks of `capabilities.py`; a value that
  registration refuses raises `ValueError` when the adapter builds its client.
- The static guard `test_literal_setting_accesses_are_declared_or_deliberately_refused[infrahub]` failed from
  T013 on, because the adapter read `write_batch_size` and `write_concurrency` before they were declared. T033
  declares them, and `infrahub_sdk_config` reads the four `rate_limit_*` names as literals.
- The test of T035 drives `apply_in_groups` with the Infrahub adapter and a client that counts requests. It
  passed when written, because the loop of T013 already sends one group at a time at limits 1 and 1. At 2 and 2
  the same counter sees two mutations per request and requests sent before the earlier answer.

## R12. The benchmark runner

**Decision**: `run_cell` of `tasks/bench.py`, for the line `v3`, calls `dev.install_demo_adapter` after
`start_sync` and before it registers the configuration, as the scratch wrapper did. `run_cell` also gains two
options, `--write-batch-size` and `--write-concurrency`, which set those destination settings in the sync configuration
it registers (`stack.sync_configuration(worker=True)`) and are stored in each result record, so that a record says how
it wrote. Without the options the sync configuration is unchanged and the defaults apply. A unit test checks the
order of the calls with the runner's commands replaced. A wrapper of the runner remains needed only for the
CPU samples of SC-006, which `quickstart.md` describes as a separate command.

The `changed` apply takes about 140 ms per write before this change, for a reason not known (critique P4).
A py-spy profile of one `changed` apply, before and after the change, with the method of
[measurements/v3-apply-profile.md](measurements/v3-apply-profile.md), records where the time goes.

**A baseline at the base commit** (independent review P5). The `cold` baseline of
[measurements/baseline-tier-m.json](measurements/baseline-tier-m.json) mixes 7 repetitions at three commits,
none of them `d014c3420`. The first task measures `cold` and `changed` three times each at `d014c3420`, before
any code change, and writes `measurements/baseline-d014c3420.json`. The runner at `d014c3420` does not install
the NetBox adapter, so that measurement uses a temporary worktree at `d014c3420` whose only change is the
install step of `tasks/bench.py` (`dev.install_demo_adapter` after `start_sync`, the step that T038 adds); its
diff is stored beside the result. The success criteria SC-001, SC-002 and SC-008 compare with this baseline
when it exists, and with `baseline-tier-m.json` otherwise; the report says which one it used.

**The default settings are timed too** (independent review P4). Until the product owner answered on
2026-12-15, the shipped default was 1 and 1, which already changes the mutation and runs the grouped loop. SC-008 compares its
`cold` and `changed` apply times with the baseline, three repetitions each (T043).

**Findings during implementation (T037–T038, 2026-12-15)**:

- The options are `--write-batch-size` and `--write-concurrency`, integers; 0, the default, keeps the
  sync configuration's settings. A value below 0, or an option on the line `v2`, is refused before any stack command
  (`write_options` in `tasks/bench.py`). The record holds `write_batch_size` and `write_concurrency`, `null`
  when the option was not given, also on a failed record.
- The install step reads the adapter source token from `INFRAHUB_SYNC_DEV_ADAPTER_SOURCE_TOKEN`, as the step of
  T001 did. The unit tests replace `dev.install_demo_adapter` for every test of the runner, so none sends a
  request to a Sync API that runs on the host.
- `bench.report` and `medians` group records by commit, tier, scenario and provenance, not by the write
  settings: records of one commit with different write options are pooled in one median. T042 and T043 must
  write their records to separate files or compare the records directly, until the report separates them.

**Finding during implementation (T036, 2026-12-15)**: the profile of one `changed` apply of tier M at
`d014c3420` ([measurements/changed-apply-profile-before.md](measurements/changed-apply-profile-before.md))
explains the 140 ms per write. Of the 13.1 s for 92 writes, 6.6 s are the 92 upserts (about 71 ms each) and
6.2 s are peer queries of `PeerResolver.resolve`, at most 136 of the 137 queries of the apply window (about 45 ms each), sent one at a time because the peers of
a `changed` apply are nodes of the cold sync, which the memo does not hold and `prime` does not read below
`_LARGE_RELATIONSHIP_PEERS`. Grouped writes can shorten only the first part. No sample shows a current-node read of an
ADR 0074 update, so the profile does not measure them. The build of the development image at a scratch worktree needs the
submodule `frontend/vendor/infrahub` (`git submodule update --init frontend/vendor/infrahub`).

**Findings during implementation (T041–T043, 2026-12-15)**, from
[measurements/grouped-writes-report.md](measurements/grouped-writes-report.md) and
[measurements/changed-apply-profile-after.md](measurements/changed-apply-profile-after.md):

- `cold` at 20 and 5: median apply 119.0 s over the 4 applies that ended of 6 (SC-001's 90 s is missed); 512
  mutation requests; 0 HTTP 429 answers. 2 applies stopped on a database error (R1).
- `changed` at 20 and 5: median 12.70 s, against the baseline's 12.93 s. The profile shows 9 group requests of
  about 1.2 s each and the 137 peer queries sent one at a time, as before; at most two groups were in flight.
- At 1 and 1: `cold` 260.2 s with 10,213 mutation requests, `changed` 12.32 s with 92, both within the noise of
  the baseline (SC-005, SC-008).
- Every record that ended has the T001 digest of its scenario and the baseline's node counts.
- The runner needs the tier M dump in the worktree's own `.netbox/dumps/`; it was copied from the main checkout,
  with the SHA-256 of the baseline. `apply_split.py` of T036 matched `node.save` and full file paths; the grouped
  path calls `send_planned_group` on worker threads, and py-spy writes short file names there
  (`infrahub.py`), so the adapted script matches function names only.

## R13. Documents

**Decision**:

- A new ADR, "A planned write is a Create or an Update, sent in groups", numbered when written. It
  supersedes ADR 0012, amends ADR 0027 (the resume relies on the existence check and the lineage check, not
  on the upsert) and ADR 0074 (the delta follows an `Update`, not an upsert). It also records:
    - the reading of constitution principle I in plan.md's constitution check, row I, and the product
      owner's answer to it (independent review X1);
    - the private SDK calls of R4;
    - the longest wait of a group after HTTP 429 (R8) and the wait of an interrupt;
    - the count of transient database errors of the live check of R1 (independent review E5).
- `dev/knowledge/planned-write-and-apply.md`: the steps of one operation, the group loop, the record, the
  window, the resume check; `dev/knowledge/apply-guard.md`: one check per group.
- `docs/docs/integrations/infrahub.mdx`: the settings, a section on the load on the Infrahub server, how to
  return to one write at a time, and the create of an existing node.
- A news fragment under `changelog/`.

## R14. What stays out

From #485: member changes without a read, the order of peers, the unmapped peer kinds and the parallel peer
reads (spec D10); the follow-up of 2026-12-15 reads the peers of an apply once per kind instead (R15). Grouped
writes for destinations other than Infrahub. A setting that changes the group size
of a run already planned.

## R15. Follow-ups of 2026-12-15: the peer reads of an apply, and the slower grouped apply

The product owner asked for two follow-ups on 2026-12-15 (tasks T049 to T051). R14 had left the parallel peer
reads of #485 out of this spec; the first follow-up brings a different form of them in.

### Where an apply resolved its peers before T049

- The engine prepares each create and update on the dispatching thread, when the walk reaches it
  (`_GroupedApply._prepare`), before the operation joins a group. `InfrahubAdapter.prepare_planned_write`
  calls `PeerResolver.resolve` for each peer of the operation.
- `resolve` reads its memo first. The memo holds every node the apply wrote (`remember`, from each group's
  answer) and every peer resolved before. A peer that is not in the memo is read with one query
  (`_query`, SDK `filters` with the peer's human-friendly ID or direct values), so each such peer costs one
  request, on the dispatching thread, one after the other.
- `prime` reads many peers of one kind in one query, but runs only when one operation has at least
  `_LARGE_RELATIONSHIP_PEERS` (10) peers left to resolve, and only for a kind whose human-friendly ID has only
  direct attributes. In the `changed` apply of tier M no operation reached 10 such peers, so `prime` never ran
  (the profile of T041 has no sample in it), and the peers took at most 136 queries. The change file updates
  and creates interfaces, IP addresses, devices, prefixes, one tag and one VLAN; in the mapping their peers are
  devices, IP addresses, link aggregation interfaces, VLANs, IP namespaces, VRFs, device types, platforms,
  locations and tags. How the 136 queries split by kind was not counted.
- In a `cold` apply every peer is a node the apply wrote in an earlier tier, so the memo resolves it: one
  query in the apply window (the read of `check_plan`).

### Decision: one read per kind for a window of operations (T049)

The reads can be grouped, so they are batched rather than sent in parallel threads.

- A second optional protocol, `PeerReadingDestination.read_planned_peers` (contracts/grouped-write-surface.md).
  The engine calls it on the dispatching thread, before it prepares an operation whose peers were not read yet,
  with the creates and updates from that operation until a change of tier or `batch_size * concurrency`
  operations (100 at the defaults), the most the distance limit lets the walk send before it waits.
- A peer that an operation of the plan writes, and whose answer has not come, is left out of the read
  (`_unanswered`: compared on the kind and identity for a kind of the plan, on the identity alone for another
  kind, as `_peer_keys` compares). Such a peer is resolved after that answer, from the memo, as before; the
  barrier of R6 is unchanged.
- The Infrahub adapter collects the peers of the window by kind and reads each kind with at least two peers
  to resolve through `prime`, with a threshold of 2 for this call. `prime` now also reads a kind whose
  human-friendly ID crosses a relationship (each component filtered with `<path>__values`, the server's stored
  `hfid` selected with `only=["hfid"]`, matched as text) and a kind without a human-friendly ID (each direct
  value filtered with `<attribute>__values`, matched on every value). As before, it memoizes only a peer that
  matches exactly one node; any other peer is resolved alone by the preparation, which raises the same
  `PeerNotFoundError` or `PeerAmbiguousError`.
- The window ends before the first operation with 10 or more peers left to resolve, so that operation's own
  preparation still counts them, reads its current peers and is sent alone (R5).
- Nothing else changes: the order of writes, the groups, the plan, the write lock proof before each group and
  the secrets rules. At `write_batch_size: 1` and `write_concurrency: 1` the window holds one operation.

**Tests**: `tests/plan/test_grouped_apply_peer_reads.py`. Twelve updates with three peers each (a
human-friendly ID of one attribute, one that crosses a relationship, and none) sent 36 queries before T049 and
send 3, one per kind; a plan whose peers it writes itself sends none; a peer the read does not find is queried
alone and stops the apply as before; an operation with 12 peers is still sent alone; the engine leaves out a
peer whose writer has no answer.

### The measurement of T049 (T050)

On 2026-12-15 between 12:44 and 13:14 UTC, on the machine of the baseline, `changed` cells of tier M ran at the
defaults (20 and 5, no flags), alternating the commit of T049 (`662ef4f3b`) and the commit before it
(`02c032ee4`), with the method of [measurements/grouped-writes-report.md](measurements/grouped-writes-report.md):

| Commit | `changed` apply, in the order measured | Median | Requests in the apply window |
| --- | --- | --- | --- |
| `662ef4f3b` (T049) | 10.15 s, 9.90 s, 10.50 s | 10.15 s | 9 mutations, 13 queries |
| `02c032ee4` | 12.77 s, 12.78 s | 12.77 s | 9 mutations, 137 queries |

- SC-002 (at most 12.93 s) is met: 10.15 s, 2.78 s below the target and below the lowest `changed` apply of the
  baseline (12.53 s).
- Every apply ended with the T001 digest `99a537e2…`, 0 problems, 0 left-out and 0 kept records, and the end
  line `groups_sent=9 batch_size=20 concurrency=5 transient_resends=0`. No apply stopped.
- The queries fell from 137 to 13: the read of `check_plan` and 12 peer reads. The capture does not record the
  kind of each query, so how the 12 split by kind, and whether a peer was still read alone, is not known.
  The Infrahub server logs of the three applies hold no GraphQL error and no traceback.

### Was the grouped apply slower after `bb32e7eb9`? (T051)

At `bb32e7eb9`, with 20 and 5 set, the `cold` apply took a median of 119.0 s; at `e3db95748`, at the
same values as defaults, 142.5 s. Between the two commits the code of the apply changed only by the resend of a
transient database error and the defaults (`git diff bb32e7eb9..02c032ee4 -- infrahub_sync tasks development`);
the runner (`tasks/`, `development/`) did not change.

On 2026-12-15 between 12:09 and 12:44 UTC, on the same machine, the two commits were measured one after the
other, alternating, from scratch worktrees (`bb32e7eb9` and `02c032ee4`), with the same runner, the same tier M
dump (SHA-256 `d7db985c…`), the same Infrahub image and `--write-batch-size 20 --write-concurrency 5`:

| Commit | `cold` apply, in the order measured | Median |
| --- | --- | --- |
| `bb32e7eb9` | 117.3 s, 120.0 s, 119.4 s | 119.4 s |
| `02c032ee4` | 121.1 s, 116.1 s, 121.1 s | 121.1 s |
| `02c032ee4`, defaults (no flags) | 121.2 s | |

Every apply ended with the T001 digest `c2b49f72…`, 512 mutation requests and 1 query, and the end line
`batch_size=20 concurrency=5`. The difference of the medians, 1.7 s, is smaller than the range of each commit
(2.7 s and 5.0 s), so there is no gap to bisect: the code does not cause the 142.5 s of the earlier session.
What caused it is not known; the state of the machine during that session was not recorded. The `hivemind` containers that run beside the stack used about
1 % of one CPU in both sessions, so they do not explain it. SC-001 (at most 90 s) is not met: about 120 s.

After T049, one `cold` cell at the defaults from the spec worktree (`b70a35ea6`, whose code is that of
`662ef4f3b`) took 125.5 s, with the T001 digest, 512 mutation requests, 1 query and no resend. One repetition
does not show whether T049 changes the `cold` apply: 125.5 s is 4.4 s above the highest of the six cells above.
The window reads add work on the dispatching thread for each window of 100 operations (the identity of each
peer is encoded to compare it with the plan's writers), and that work was not profiled.

One of these applies (`02c032ee4`, the third) sent one write again after a transient database error
(`transient_resends=1`), and ended with the T001 digest: the first resend seen on tier M.
