# Quickstart: validate the Sync side of writing to destinations other than Infrahub

## Offline checks (every step)

```bash
uv sync --extra dev --extra prefect --extra service
uv run invoke format
uv run invoke lint
uv run invoke tests.tests-unit
```

Targeted suites:

| What | Command | Expected |
| --- | --- | --- |
| Infrahub fingerprints unchanged (SC-002) | `uv run pytest tests/runtime_schema/test_infrahub_fingerprint_unchanged.py` | every recorded value matches |
| Declaration facts (FR-001, FR-002) | `uv run pytest tests/adapter_files/test_destination_declaration.py` | accepted and refused cases as in [contracts/declaration.md](./contracts/declaration.md) |
| No adapter import in the Sync API (SC-003) | `uv run pytest tests/product_store/test_destination_declaration_source.py` | no module of the test adapter in `sys.modules` |
| Run with a destination outside Sync (US1) | `uv run pytest tests/runtime_schema/test_registered_destination.py tests/plan/test_external_destination_apply.py` | plan, apply, verify, resume pass with the test destination |
| HTTP failure classes (SC-004) | `uv run pytest tests/service/test_failure_cause.py -k http_write` | each status class gives the type of [contracts/failure-types.md](./contracts/failure-types.md) |
| Converter (SC-005) | `uv run pytest tests/configuration/test_conversion.py -k destination` | a Peering Manager destination converts |
| Check job (SC-006) | `uv run pytest tests/service/test_destination_check_job.py` | the job result equals the synchronous result |

## Live run against the Peering Manager demo (after spec 031 T281 and the adapters specification)

Prerequisites: a Sync deployment from this branch, the Peering Manager adapter version of the adapters
specification installed, a stored credential with a token of the live demo, and an Infrahub source with peering
data. The demo is shared and can be reset; record its address and the time of the run.

1. Register `examples/infrahub_to_peering-manager` (from the adapters repository) as a configuration. Expected: no
   error finding.
2. `infrahub-sync configs validate <config> <version> --destination`. Expected: the job ends `done`,
   `destination_read: "read"`.
3. `infrahub-sync plan <config>`. Expected: create and update operations, a schema fingerprint, a binding with
   no branch.
4. `infrahub-sync apply <run>`, stopped after a few operations (stop the worker). Expected: the run is
   interrupted.
5. `infrahub-sync verify <run>`. Expected: each operation is `matches`, `differs` or `missing`.
6. `infrahub-sync runs resume <run>`. Expected: no node is written twice; the run succeeds.
7. `infrahub-sync plan <config>` again, with no change to the source. Expected: no create and no update. Sync refuses
   `verify` on a run that holds its write admission (`409 run-execution-conflict`), for every destination, so a new
   plan is the check after a successful apply or resume.
8. Create a schedule with the write target `branch-review`. Expected: `422 destination-has-no-branches`.

Record the result of each step, with the time, in `quickstart-results.md`.
