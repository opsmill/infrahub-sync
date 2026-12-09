# Spec 036 test results

This file records the test runs of spec 036. The live quickstart against the Peering Manager demo
(T031 in [tasks.md](./tasks.md), steps in [quickstart.md](./quickstart.md)) ran on 2026-12-09 and
stopped at step 3: the plan fails because the `peeringmanager` adapter cannot read the `status` of a
Peering Manager BGP group. See
[T031: live quickstart against the Peering Manager demo](#t031-live-quickstart-against-the-peering-manager-demo).

## T019: Infrahub fingerprints and the full unit tier after Phases 3 and 4

- Date and time: 2026-12-08T16:55:44Z (start) to 2026-12-08T16:57:54Z (end), UTC.
- Branch: `036-write-non-infrahub-destinations`, head `2a917faba44280de02c25effad5ffc93decd11eb`.
- Machine: macOS (Darwin 25.6.0), Python 3.11.8, run on the developer workstation.

### Full unit tier

- Command: `env -u FORCE_COLOR uv run invoke tests.tests-unit`. The task runs
  `pytest -m "not integration and not smoke and not docker and not compose" -n auto`.
- Result: 14250 passed, 5 skipped, 6 expected failures (xfail), 0 failed, in 127 seconds.

The first run, at 2026-12-08T16:52:49Z with the same command but without `env -u FORCE_COLOR`, had
7 failures in `tests/cli/test_adapters_command.py` and `tests/cli/test_convert_command.py`
(14243 passed, 5 skipped, 6 xfailed). The shell of that run sets `FORCE_COLOR=0`. The command line
library reads any value of `FORCE_COLOR` as a request for color, so the usage errors contain color
codes and the tests that compare the error text fail. This branch did not cause these failures:

- The same 7 tests fail at the base commit `6f4840351` with `FORCE_COLOR=0` set.
- The same 8 selected tests pass at the base commit and on this branch when `FORCE_COLOR` is unset.

### T001: Infrahub fingerprints unchanged

- Command: `uv run pytest tests/runtime_schema/test_infrahub_fingerprint_unchanged.py`.
- Result: 6 passed, at 2026-12-08T16:57:54Z. The tests also ran and passed inside the full unit
  tier above.

## Final check after the rebase onto `feat/adapter-runtime-and-browser-session`

This section replaces the T039 check at `48781d1da`, which ran before the rebase.

- Date: 2026-12-08, UTC.
- Branch: `036-write-non-infrahub-destinations`, rebased onto `55c8cbd90`
  (`origin/feat/adapter-runtime-and-browser-session`), head `8bcd64c9d`. This file and the report are
  committed after that head and change no code.
- Machine: macOS (Darwin 25.6.0), run on the developer workstation.

### Full unit tier

- Command: `env -u FORCE_COLOR uv run invoke tests.tests-unit`. The task runs
  `pytest -m "not integration and not smoke and not docker and not compose" -n auto`.
- Result: 16024 passed, 5 skipped, 6 expected failures (xfail), 0 failed, in 140.56 seconds.

### Lint

- Command: `uv run invoke lint`.
- Result: exit code 0. `rumdl`: "Success: No issues found in 211 files". Ruff: "All checks passed!".
  `ty` printed 38 warnings and no error: 36 `unused-ignore-comment` and 2 `possibly-missing-submodule`.
- `pyproject.toml` holds no `[[tool.ty.overrides]]` block (0 matches).

### T001: Infrahub fingerprints unchanged

- Command: `env -u FORCE_COLOR uv run pytest tests/runtime_schema/test_infrahub_fingerprint_unchanged.py -q`.
- Result: 6 passed. The six pinned values were not changed by the rebase.

### One change under `infrahub_sync/adapters/`

- `git diff --stat origin/feat/adapter-runtime-and-browser-session..HEAD -- infrahub_sync/adapters/`: 1 file
  changed, 2 insertions, 1 deletion. It is the edit that the product owner allowed for T017: the `peers`
  parameter of `apply_planned_operation` in `infrahub_sync/adapters/infrahub.py` is typed with the
  `PeerResolver` Protocol.

### Documents

- `uv run invoke docs.generate`: exit code 0, no change to the generated files.

When this check ran, the run through an installed destination adapter (T029, T030) and the live
quickstart (T031) waited for the adapter loader of spec 031 (T281, PR #465), and the destination
check as a worker job (T027, T028, T032) waited for the product owner's decision on constitution
Principle VI. T029 and T030 were done later on 2026-12-08; T031 is recorded below.

## T031: live quickstart against the Peering Manager demo

The run follows the nine steps that the lead set for this run. They cover the steps of
[quickstart.md](./quickstart.md) and of the adapters quickstart
([`dev/specs/002-peeringmanager-destination/quickstart.md`](https://github.com/opsmill/infrahub-sync-adapters/blob/002-peeringmanager-destination/dev/specs/002-peeringmanager-destination/quickstart.md)
in `opsmill/infrahub-sync-adapters`). The same record is in that repository's
`dev/specs/002-peeringmanager-destination/quickstart-results.md`.

Result: steps 1 and 2 pass. Step 3 fails because of a bug in the `peeringmanager` adapter, so the
run stopped there, as the rules of the run require. Steps 4 to 9 were not run.

### What the run used

- Peering Manager: the public demo, `https://demo.peering-manager.net`, version 1.11.1. The demo is
  shared with other people. The product owner approved writing to it.
- Sync: branch `036-write-non-infrahub-destinations`, head `db089ba7a`. The development stack
  (`uv run invoke dev.infrahub`) ran with the Compose project `sync-pm-live` and the image
  `infrahub-sync:036-pm-live`, built from this worktree at 2026-12-09T12:57Z. The Sync API reports
  `server_version` 3.0.0a7. The stack's Infrahub reports version 1.11.9 (`/api/info`).
- Adapter: `peeringmanager` 1.2.0, installed from `https://github.com/opsmill/infrahub-sync-adapters`
  at commit `051ae4a9a74a3583d3d6b10778564179fcafa645`, directory `adapters/peeringmanager`, through
  the adapter source `opsmill-adapters` that holds a GitHub token (the repository is private). The
  stored source has the SHA-256 `7902f8c77968bdd42d0f725b8c5a4607eb2e9d6e538ff57ce89463b6b1589a9d`.
  No other adapter was installed. The `runtime-netrc` secret was not used: it holds package index
  passwords, and the adapter source holds the Git token.
- Infrahub schema: every file of `frontend/vendor/infrahub/models/base/`, then
  `frontend/vendor/infrahub/models/examples/extension_peering_manager.yml`. Every field that the
  example maps exists in the loaded schema, except `slug` on `InfraBGPPeerGroup` and `InfraIXP`, which
  the example's transforms fill.
- Infrahub data, created at 2026-12-09T12:59:13Z, every name with the prefix `sync-live-test-`:
  - 45 `InfraAutonomousSystem`, ASNs 65100 to 65144;
  - 4 `InfraBGPCommunity`;
  - 3 `InfraBGPRoutingPolicy`, each with one community;
  - 3 `InfraBGPPeerGroup`, each with import and export policies and one community;
  - 2 `InfraIXP`, each with import and export policies and one community.
- Stored credentials: `peering-manager-demo` (the demo token, created at 2026-12-09T13:00:24Z) and
  `infrahub-token` (created by `dev.infrahub`).

### Demo records before the run

Counted at 2026-12-09T12:54:46Z, over every record of each endpoint. A test record is one whose ASN
is between 65100 and 65149, or whose name or slug starts with `sync-live-test-`.

- `peering/autonomous-systems`: 10 records, 0 test records. The demo's only private-range ASNs are
  64800 and 65404, outside the test range.
- `bgp/communities`: 5 records, 0 test records.
- `bgp/routing-policies`: 3 records, 0 test records.
- `peering/bgp-groups`: 2 records, 0 test records.
- `peering/internet-exchanges`: 1 record, 0 test records.

At 2026-12-09T12:59:35Z, the id, identifier and `last_updated` of each of these 21 records were saved
to compare after the run. Then two test records were created directly on the demo, with a
description that differs from the source, so that the plan would hold updates as well as creates:

- the autonomous system 65100, `sync-live-test-as-65100` (Peering Manager id 11);
- the community with the slug `sync-live-test-comm-1` (Peering Manager id 6).

### Step 1: register the configuration (pass, after a setup change)

- 2026-12-09T13:00:30Z: `infrahub-sync configs register
  examples/infrahub_to_peering-manager/config.yml` with the unmodified example of the adapters
  repository. Result: `400 configs-request`, with `reason: null`. The Sync API log holds no cause.
- `infrahub-sync configs check` on the same file names the cause: `422 configs-validation`, reason
  `v2_configuration`. The example is a v2 `config.yml`, and Sync 3 registers only a configuration
  package.
- 2026-12-09T13:01:40Z, setup change: `infrahub-sync configs convert <example> --output
  <scratch>/package.yml --source-url http://infrahub-server:8000 --yes`. The converter changed three
  things and left `schema_mapping` as it was:
  - it put the configuration in a package (`format_version: 1`, `configuration:`);
  - it set the source `url` to `http://infrahub-server:8000`, the address of Infrahub inside the
    stack, instead of `http://localhost:8000`, which the worker container cannot reach;
  - it added `credential: infrahub-token` to the source block.
- `configs check` on the package: 0 findings.
- 2026-12-09T13:01:49Z: `infrahub-sync configs register <scratch>/package.yml`. Result: configuration
  `20261209T1301-f9909fa5`, version 1, package checksum
  `1c90e058252912390127d0cf265237192cf9bd8d08784c841cb6807848d06d9d`, no finding.
- The `slug` fields were not changed: registration, validation and the source read of step 3 accepted
  them (the source read of step 3 succeeded).

### Step 2: validate with the destination (pass)

- 2026-12-09T13:01:54Z: `infrahub-sync configs validate to-peering-manager 1 --destination`.
- Result after 10 seconds: destination schema fingerprint
  `bfb4fa32ac47097ae29a664f1355ea95036f6cb10bc83c5c9c243af8b8cd245a`, 0 findings.
- The worker loaded `peeringmanager` 1.2.0 with the role `destination` and logged
  `destination check chk-ecd45d720ca044338334beb9b8693db7 done`. `GET
  /api/configs/checks/chk-ecd45d720ca044338334beb9b8693db7` returns `state: done`. Its `version_check`
  holds no `destination_read` field; the fingerprint shows that the destination schema was read.

### Step 3: plan (fail, adapter bug)

- 2026-12-09T13:02:23Z: `infrahub-sync plan --config to-peering-manager --version 1`. Run
  `20261209T1302-17299e20` ends at 13:02:34Z with `phase: plan-failed`, `plan failed: SideLoadError`,
  `failure type: internal_error (destination peeringmanager)`.
- `infrahub-sync runs show`: the source read succeeded (45 autonomous systems, 4 communities, 3
  routing policies, 3 BGP groups, 2 internet exchanges). The destination read failed with
  `ValidationError`.
- The worker log holds the cause:

  ```text
  SideLoadError: An error occurred while loading PeeringManager "PeeringmanagerAdapter":
  1 validation error for InfraBGPPeerGroup
  status
    Input should be a valid string [type=string_type,
    input_value={'value': 'enabled', 'label': 'Enabled'}, input_type=dict]
  ```

- Cause: Peering Manager 1.11.1 returns the `status` of a BGP group and of an internet exchange as an
  object, `{"value": "enabled", "label": "Enabled"}`, checked on the demo for both endpoints. A write
  takes the plain value, `"enabled"`. The adapter puts the object unchanged into the `status` field,
  which is a string, so it cannot read any BGP group of the destination. The fake API of the offline
  tests (`adapters/djangorestapi/infrahub_sync_djangorestapi/testing.py`) returns the body that the
  test wrote, `"status": "enabled"`, so the offline tests do not cover the object form. The
  `type` of communities and routing policies and the `address_family` of routing policies are plain
  values on the demo.
- Code: the destination load stores each mapped value as `get_value(record, field.mapping)` returns
  it (`adapters/genericrestapi/infrahub_sync_genericrestapi/adapter.py`, lines 185 to 188, in the
  adapters repository). The read that `verify` uses, `read_value` in
  `adapters/djangorestapi/infrahub_sync_djangorestapi/adapter.py` (lines 93 to 96), also returns the
  object. The older reference mapping in this repository,
  `examples/infrahub_to_peering-manager/config.yml`, maps the BGP group and internet exchange status
  to `status.value`; the adapters example maps it to `status`. Whether the fix belongs in the adapter
  or in the example mapping is not decided; `status.value` was not tried.
- Sync wrote nothing to the demo. Steps 4 to 8 need a plan and were not run. Step 9 needs only the
  registered configuration version, but was not run either, because the rules of the run require a
  stop at the first failure.

### Other observations

- A v2 `config.yml` sent to `configs register` gets `400 configs-request` with no reason, while
  `configs check` on the same file names `v2_configuration`. A user who registers the example as the
  quickstarts say cannot tell why it is refused. In `infrahub_sync/service/config_routes.py`, line
  355 turns a `ConfigsRequestError` into `ConfigurationAPIError(400, "request")` without its message,
  while the check route tests for a v2 file first (line 584).
- A destination read that fails is reported as `internal_error` with `SideLoadError`. The CLI and
  `runs show` do not include the validation message; only the worker log has it.

### Demo records after the run

Counted at 2026-12-09T13:03Z, with the same rule as before the run:

- `peering/autonomous-systems`: 11 records, 1 test record (the autonomous system 65100 created before
  the plan).
- `bgp/communities`: 6 records, 1 test record (`sync-live-test-comm-1`, created before the plan).
- `bgp/routing-policies`: 3 records, 0 test records.
- `peering/bgp-groups`: 2 records, 0 test records.
- `peering/internet-exchanges`: 1 record, 0 test records.

The 21 records that were on the demo before the run are unchanged: same ids, identifiers and
`last_updated`. The two test records created before the plan stay on the demo; the adapter writes no
deletes, and the run did not remove them.
