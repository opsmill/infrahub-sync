# Acceptance guide: read only the changed nodes of an Infrahub destination

No Infrahub server provides a safe cursor, so acceptance runs on tests with the test adapter of
FR-012. Run from the repository root.

## Prerequisites

```bash
uv sync
```

## Scenarios

| Scenario | Command | Expected |
| --- | --- | --- |
| Full reads unchanged (FR-001, SC-001) | `uv run invoke tests.tests-unit` | All pass. The plans of existing plan, apply and lineage tests are unchanged; `delete_operations_computed` stays true on full plans. |
| Second plan reads only changed nodes (US1, SC-002) | `uv run pytest -q tests/plan/test_infrahub_warm_destination.py -k second_plan` | The second plan reads with values fewer than 1 % of the nodes of the first; the same creates and updates as a full plan; the id-only read's size is printed by the test. |
| Last changes on a warm plan (US2) | `uv run pytest -q tests/plan/test_infrahub_warm_destination.py -k last_change` | Every updated value shows who last changed it and when; none shows "not recorded". |
| Built-in kind reads in full (US2.2) | `uv run pytest -q tests/adapters/test_infrahub_metadata_read.py -k builtin` | `cursor_tier_for` returns `NONE` for `IpamNamespace`, `TIMESTAMP` for a mapped kind. |
| Rename, delete, collision, ambiguity (US3, FR-006, FR-007, FR-009) | `uv run pytest -q tests/cache/test_destination_warm_read.py` | One record under the new identity; no record of a deleted node; a collision or an `ambiguous` mark makes the kind read in full. |
| Apply after a warm plan (US4, FR-008) | `uv run pytest -q tests/plan/test_infrahub_warm_destination.py -k apply` | Recorded writes and resolved peer ids are equal for the warm and the full plan. |
| Log line (FR-010) | `uv run pytest -q tests/cache/test_destination_warm_read.py -k log` | One line per kind and side with `mode` and `reason`. |

## Checkpoint

```bash
uv run invoke format
uv run invoke lint
uv run ruff check .
uv run ty check .
uv run infrahub-sync --help
uv run infrahub-sync list --directory examples/
```

## Not covered here

US5 (turning warm reads on in the service) waits for the Infrahub team's answer to
[infrahub-request.md](infrahub-request.md) and for the product decisions on deletes.
