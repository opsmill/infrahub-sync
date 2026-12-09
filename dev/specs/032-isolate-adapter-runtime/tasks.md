# Implementation tasks

## Credential release

- [X] T001 Bind a secret to each successful run execution and build job claim, validate the active claim at release, and wire the real worker clients including scheduled and resumed work. Support historical rows with fail-closed migration and preserve authorized retries.
- [X] T002 Turn the two shared-bearer denial cases into passing regressions. Add successful authorized-client, missing-proof, wrong-role, cross-job and expired/ended-claim coverage. Update affected fixtures and contract documentation.

Verified on 3 December 2026 on macOS arm64 with Python 3.11.8. At 15:02 UTC the
two original refusal tests failed with `--runxfail` before the fix. At 15:12 UTC
the following offline command passed all 63 cases. It includes the two original
regressions, `test_cancellation_between_decryption_and_audit_refuses_the_release`,
the scheduled start, SQLite and PostgreSQL emulation.

```bash
uv run pytest -n 4 -q \
  tests/service/test_worker_credentials_route.py \
  tests/service/test_adapter_build_release.py \
  tests/service/test_schedule_admission.py::test_scheduled_admission_binds_the_secret_of_its_worker_invocation \
  tests/product_store/test_contract.py::test_release_verifier_tracks_the_claim_on_each_provider
```

At 15:12 UTC, `test_release_verifier_tracks_the_claim_on_each_provider[postgresql]` also passed against
a disposable PostgreSQL 16 server. At 15:14 UTC, both interrupted-apply and interrupted-sync
parameters of `tests/service/test_resume_run.py::test_the_resume_stage_applies_from_the_runs_position_and_settles_the_run`
passed with the production worker claim path. The build case also passed on PostgreSQL 16,
`tests/product_store/test_adapter_builds.py::test_only_the_active_build_proof_can_authorize_release[postgresql]`
(7.10 seconds). The existing PostgreSQL product-store tier passed all 661 cases in 535.27 seconds.

At 15:19 UTC, `uv run invoke tests.tests-unit --workers=8` finished with 14,863 passed,
6 skipped and 6 expected failures. The new build-store case was added after collection and passed
separately on SQLite and PostgreSQL emulation as well as the real server. Format, lint, CLI help for the
root, `configs` and `runs`, CLI documentation generation, and the Docusaurus build also passed.

Review checks on 3 December 2026 at 15:26 UTC passed all 138 cases in the three modules below.
The build-flow tests exercise duplicate delivery with invalid settings and a late install that
can still complete. The store tests cover expiry at and after the deadline, and timely renewal.
The real PostgreSQL 16 renewal cases also passed (3 cases in 6.74 seconds).
`test_two_workers_without_a_credential_variable_complete_plans` executes the production claim and
checks that the real HTTP client transmitted different proofs for two successful plans.

```bash
uv run pytest -n 4 -q \
  tests/service/test_adapter_build_flow.py \
  tests/product_store/test_adapter_builds.py \
  tests/runtime_schema/test_stored_credential_execution.py
```

## Document the current deployment

- [X] T006 Document the worker privileges shared by registered adapter code, the scope of constructor
  and API credential checks, and the admission switches. Record the operator's decision to keep
  the current topology and retain the four strict expected failures for deployment credentials at import.

On 3 December 2026 the seven cases in the [031 quickstart](../031-registered-adapters/quickstart.md#worker-credential-and-isolation-tests)
reported three passes and four strict expected failures. CLI documentation generation and the
Docusaurus build passed. The built operator page contains the runtime access section, and the
adapter authoring page links to it.

## Deferred adapter execution work

The operator deferred these tasks on 3 December 2026. They are outside the approved scope.

- T003. Move registered source imports, model construction and extraction across a data-only boundary. Preserve the supported Python adapter interface, cursors, load reports and planning results.
- T004. Enforce the runtime boundary in the shipped deployment, with isolated credentials, files, process lifetime and network. Refuse unavailable isolation. Verify clean shutdown, overlap and cancellation.
- T005. Migrate the import assertions to an observable result from inside the isolated runtime, retain constructor coverage and qualify the seven cases plus legitimate runs end to end.
