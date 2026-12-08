# Acceptance guide for the removal of plan approval

## Prerequisites

- The full development profile: `uv sync --extra dev --extra prefect --extra service`, and
  `pnpm install --frozen-lockfile` in `frontend/`.
- For the live steps (4 and 5), the development stack (`uv run invoke dev.start`) on a new
  product database. Docker must answer.

## 1. The command and the route are gone

```bash
uv run infrahub-sync --help        # no "approve"
uv run infrahub-sync runs --help   # no "approve"
uv run infrahub-sync approve run-1 # "No such command", exit code 2
```

`tests/service/test_http_api.py` pins the 404 on `POST /runs/{run_id}/approve` and the missing
`approval` and `approval_required` fields ([removed interfaces](contracts/removed-interfaces.md)).

## 2. The old setting changes nothing

```bash
uv run pytest tests/service -q -k "old_setting"
```

Apply, sync, automatic resume and a default-branch schedule succeed with
`INFRAHUB_SYNC_REQUIRE_APPROVAL=true`, and the service starts with the value `maybe`.

## 3. An earlier database is refused at start-up

```bash
uv run pytest tests/product_store -q -k "earlier and approval"
```

The refusal names `product_runs` and its approval columns ([stored data](data-model.md)).

## 4. Live: apply by checksum (needs Docker)

Start the stack with `INFRAHUB_SYNC_REQUIRE_APPROVAL=true` added to the API service, plan a run,
then `uv run infrahub-sync apply RUN_ID --expected-checksum CHECKSUM`. Expected: the write runs.

## 5. Live: web interface (needs Docker)

Open a planned run: no approve button and no approval section. Open the schedule form for a
default-branch write: no approval rule text.

## 6. Nothing remains

Run the search of [research R2](research.md#r2--mentions-of-approv-that-stay) and check each
remaining file against its table.
