# Registered adapter isolation

**Approved scope complete.** The operator chose to keep the current deployment topology. The broader runtime isolation proposal remains incomplete.

The implementation is on `032-isolate-adapter-runtime` under `dev/specs/032-isolate-adapter-runtime`. Review began at `a0384e14c` and includes the implementation through `0e59f019f`. The branch also contains the constructor fix from `ff382a7f6`.

## Work completed

| Chunk | Tasks | Result | Commits |
| --- | --- | --- | --- |
| Credential release | T001, T002 | Both completed | `3536cf074`, `0b81baa3d`, `d42f12398`, `fb22f742f` |
| Operator documentation | T006 | Completed | `0e59f019f` |
| Disposable source runner | T003, T004, T005 | Deferred by the operator | — |

The source constructor receives its own resolved settings and the declared destination settings. Run and build releases require the shared worker account and a fresh proof bound to the active claim. An existing claim from before upgrade must finish first or start a fresh stage or build to obtain a credential.

## Deferred runtime tasks

- T003 moves Python imports and model hooks into the disposable source runner.
- T004 enforces the runner lifetime and its filesystem, resource and network limits in the deployment.
- T005 verifies the extraction contract and runs the four environment checks inside that runner.

Spec 031 relied on a process per run and put registered classes inside the engine. Four of the seven original security regressions still have strict expected-failure markers. They cover the product database, object store, Prefect and Sync worker credentials during module import.

## Local verification

The offline suite finished with **14,870 passed, 6 skipped, 6 expected failures**. Format, lint, CLI help for the root, `configs` and `runs`, documentation generation and the Docusaurus build passed. On PostgreSQL 16 the pre-existing product-store tier passed 661 cases. Targeted integration tests passed for the new run and build checks and for early, exact-deadline and late install renewal.

The table reports the focused checks on macOS arm64 with Python 3.11.8. It covers the 46 modified offline cases and five checks with PostgreSQL 16. Set `PRODUCT_STORE_TEST_POSTGRESQL_DSN` to a disposable database for the integration cases. Each command suffix identifies one case. Prefix it with `uv run pytest -v --no-cov` to repeat one case. The offline run used `-n 4` and finished at 2026-12-03T15:25:38+00:00.

| Test ID and command suffix | Type | Passed at (UTC) | Environment | Pytest pass line |
| --- | --- | --- | --- | --- |
| `-m integration tests/product_store/test_adapter_builds.py::test_install_renewal_cannot_reauthorize_an_expired_build[postgresql-60]` | Integration | 2026-12-03T15:27:22+00:00 | macOS, Python 3.11, PostgreSQL 16 | `tests/product_store/test_adapter_builds.py::test_install_renewal_cannot_reauthorize_an_expired_build[postgresql-60] PASSED` |
| `-m integration tests/product_store/test_adapter_builds.py::test_install_renewal_cannot_reauthorize_an_expired_build[postgresql-61]` | Integration | 2026-12-03T15:27:22+00:00 | macOS, Python 3.11, PostgreSQL 16 | `tests/product_store/test_adapter_builds.py::test_install_renewal_cannot_reauthorize_an_expired_build[postgresql-61] PASSED` |
| `-m integration tests/product_store/test_adapter_builds.py::test_only_the_active_build_proof_can_authorize_release[postgresql]` | Integration | 2026-12-03T15:27:22+00:00 | macOS, Python 3.11, PostgreSQL 16 | `tests/product_store/test_adapter_builds.py::test_only_the_active_build_proof_can_authorize_release[postgresql] PASSED` |
| `-m integration tests/product_store/test_adapter_builds.py::test_the_install_step_renews_the_deadline_so_a_slow_install_is_not_lost[postgresql]` | Integration | 2026-12-03T15:27:22+00:00 | macOS, Python 3.11, PostgreSQL 16 | `tests/product_store/test_adapter_builds.py::test_the_install_step_renews_the_deadline_so_a_slow_install_is_not_lost[postgresql] PASSED` |
| `-m integration tests/product_store/test_contract.py::test_release_verifier_tracks_the_claim_on_each_provider[postgresql]` | Integration | 2026-12-03T15:27:22+00:00 | macOS, Python 3.11, PostgreSQL 16 | `tests/product_store/test_contract.py::test_release_verifier_tracks_the_claim_on_each_provider[postgresql] PASSED` |
| `tests/configuration/test_removed_credential_format.py::test_the_worker_route_refuses_a_run_whose_stored_version_is_in_the_removed_format` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/configuration/test_removed_credential_format.py::test_the_worker_route_refuses_a_run_whose_stored_version_is_in_the_removed_format` |
| `tests/product_store/test_adapter_builds.py::test_a_worker_takes_a_waiting_job_and_another_worker_cannot[local]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/product_store/test_adapter_builds.py::test_a_worker_takes_a_waiting_job_and_another_worker_cannot[local]` |
| `tests/product_store/test_adapter_builds.py::test_a_worker_takes_a_waiting_job_and_another_worker_cannot[postgresql-emulated]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/product_store/test_adapter_builds.py::test_a_worker_takes_a_waiting_job_and_another_worker_cannot[postgresql-emulated]` |
| `tests/product_store/test_adapter_builds.py::test_install_renewal_cannot_reauthorize_an_expired_build[local-60]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/product_store/test_adapter_builds.py::test_install_renewal_cannot_reauthorize_an_expired_build[local-60]` |
| `tests/product_store/test_adapter_builds.py::test_install_renewal_cannot_reauthorize_an_expired_build[local-61]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/product_store/test_adapter_builds.py::test_install_renewal_cannot_reauthorize_an_expired_build[local-61]` |
| `tests/product_store/test_adapter_builds.py::test_install_renewal_cannot_reauthorize_an_expired_build[postgresql-emulated-60]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/product_store/test_adapter_builds.py::test_install_renewal_cannot_reauthorize_an_expired_build[postgresql-emulated-60]` |
| `tests/product_store/test_adapter_builds.py::test_install_renewal_cannot_reauthorize_an_expired_build[postgresql-emulated-61]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/product_store/test_adapter_builds.py::test_install_renewal_cannot_reauthorize_an_expired_build[postgresql-emulated-61]` |
| `tests/product_store/test_adapter_builds.py::test_only_the_active_build_proof_can_authorize_release[local]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/product_store/test_adapter_builds.py::test_only_the_active_build_proof_can_authorize_release[local]` |
| `tests/product_store/test_adapter_builds.py::test_only_the_active_build_proof_can_authorize_release[postgresql-emulated]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/product_store/test_adapter_builds.py::test_only_the_active_build_proof_can_authorize_release[postgresql-emulated]` |
| `tests/product_store/test_adapter_builds.py::test_the_install_step_renews_the_deadline_so_a_slow_install_is_not_lost[local]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/product_store/test_adapter_builds.py::test_the_install_step_renews_the_deadline_so_a_slow_install_is_not_lost[local]` |
| `tests/product_store/test_adapter_builds.py::test_the_install_step_renews_the_deadline_so_a_slow_install_is_not_lost[postgresql-emulated]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/product_store/test_adapter_builds.py::test_the_install_step_renews_the_deadline_so_a_slow_install_is_not_lost[postgresql-emulated]` |
| `tests/product_store/test_contract.py::test_release_verifier_tracks_the_claim_on_each_provider[local]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/product_store/test_contract.py::test_release_verifier_tracks_the_claim_on_each_provider[local]` |
| `tests/product_store/test_contract.py::test_release_verifier_tracks_the_claim_on_each_provider[postgresql-emulated]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/product_store/test_contract.py::test_release_verifier_tracks_the_claim_on_each_provider[postgresql-emulated]` |
| `tests/runtime_schema/test_stored_credential_execution.py::test_two_workers_without_a_credential_variable_complete_plans` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw3] PASSED tests/runtime_schema/test_stored_credential_execution.py::test_two_workers_without_a_credential_variable_complete_plans` |
| `tests/service/test_adapter_build_flow.py::test_unconfigured_duplicate_cannot_end_another_invocations_build` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/service/test_adapter_build_flow.py::test_unconfigured_duplicate_cannot_end_another_invocations_build` |
| `tests/service/test_adapter_build_release.py::test_a_build_job_that_gets_no_access_fails_with_its_cause[other-worker-adapter-build-failed]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw0] PASSED tests/service/test_adapter_build_release.py::test_a_build_job_that_gets_no_access_fails_with_its_cause[other-worker-adapter-build-failed]` |
| `tests/service/test_adapter_build_release.py::test_a_build_job_that_gets_no_access_fails_with_its_cause[undecryptable-adapter-git-unavailable]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw0] PASSED tests/service/test_adapter_build_release.py::test_a_build_job_that_gets_no_access_fails_with_its_cause[undecryptable-adapter-git-unavailable]` |
| `tests/service/test_adapter_build_release.py::test_a_refusal_reaches_the_worker_with_its_code_and_no_value` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw0] PASSED tests/service/test_adapter_build_release.py::test_a_refusal_reaches_the_worker_with_its_code_and_no_value` |
| `tests/service/test_adapter_build_release.py::test_a_released_address_that_is_not_the_one_of_the_job_gives_no_token` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw0] PASSED tests/service/test_adapter_build_release.py::test_a_released_address_that_is_not_the_one_of_the_job_gives_no_token` |
| `tests/service/test_adapter_build_release.py::test_a_second_take_cannot_replace_the_proof_of_a_build` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw0] PASSED tests/service/test_adapter_build_release.py::test_a_second_take_cannot_replace_the_proof_of_a_build` |
| `tests/service/test_adapter_build_release.py::test_an_expired_build_deadline_refuses_the_correct_proof` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw0] PASSED tests/service/test_adapter_build_release.py::test_an_expired_build_deadline_refuses_the_correct_proof` |
| `tests/service/test_adapter_build_release.py::test_another_builds_proof_cannot_release_the_source_token` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw0] PASSED tests/service/test_adapter_build_release.py::test_another_builds_proof_cannot_release_the_source_token` |
| `tests/service/test_adapter_build_release.py::test_build_credential_release_requires_job_bound_authority` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw0] PASSED tests/service/test_adapter_build_release.py::test_build_credential_release_requires_job_bound_authority` |
| `tests/service/test_adapter_build_release.py::test_only_the_worker_account_receives_the_values[admin]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw0] PASSED tests/service/test_adapter_build_release.py::test_only_the_worker_account_receives_the_values[admin]` |
| `tests/service/test_adapter_build_release.py::test_only_the_worker_account_receives_the_values[alice]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw0] PASSED tests/service/test_adapter_build_release.py::test_only_the_worker_account_receives_the_values[alice]` |
| `tests/service/test_adapter_build_release.py::test_only_the_worker_account_receives_the_values[root]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw0] PASSED tests/service/test_adapter_build_release.py::test_only_the_worker_account_receives_the_values[root]` |
| `tests/service/test_adapter_build_release.py::test_the_build_job_takes_the_token_from_the_released_values` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw0] PASSED tests/service/test_adapter_build_release.py::test_the_build_job_takes_the_token_from_the_released_values` |
| `tests/service/test_adapter_build_release.py::test_the_worker_registers_the_token_before_it_reads_the_answer` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw0] PASSED tests/service/test_adapter_build_release.py::test_the_worker_registers_the_token_before_it_reads_the_answer` |
| `tests/service/test_adapter_source_builds_setting.py::test_the_release_route_answers_when_source_builds_are_on` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw3] PASSED tests/service/test_adapter_source_builds_setting.py::test_the_release_route_answers_when_source_builds_are_on` |
| `tests/service/test_adapter_source_builds_setting.py::test_the_release_route_refuses_every_job[adapter-source]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw3] PASSED tests/service/test_adapter_source_builds_setting.py::test_the_release_route_refuses_every_job[adapter-source]` |
| `tests/service/test_adapter_source_builds_setting.py::test_the_release_route_refuses_every_job[archive]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw3] PASSED tests/service/test_adapter_source_builds_setting.py::test_the_release_route_refuses_every_job[archive]` |
| `tests/service/test_adapter_source_builds_setting.py::test_the_release_route_refuses_every_job[check]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw3] PASSED tests/service/test_adapter_source_builds_setting.py::test_the_release_route_refuses_every_job[check]` |
| `tests/service/test_resume_run.py::test_the_resume_stage_applies_from_the_runs_position_and_settles_the_run[interrupted-apply]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/service/test_resume_run.py::test_the_resume_stage_applies_from_the_runs_position_and_settles_the_run[interrupted-apply]` |
| `tests/service/test_resume_run.py::test_the_resume_stage_applies_from_the_runs_position_and_settles_the_run[interrupted-sync]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/service/test_resume_run.py::test_the_resume_stage_applies_from_the_runs_position_and_settles_the_run[interrupted-sync]` |
| `tests/service/test_schedule_admission.py::test_scheduled_admission_binds_the_secret_of_its_worker_invocation` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw2] PASSED tests/service/test_schedule_admission.py::test_scheduled_admission_binds_the_secret_of_its_worker_invocation` |
| `tests/service/test_worker_credentials_route.py::test_a_claim_from_before_the_upgrade_cannot_release_credentials` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw1] PASSED tests/service/test_worker_credentials_route.py::test_a_claim_from_before_the_upgrade_cannot_release_credentials` |
| `tests/service/test_worker_credentials_route.py::test_a_claimed_execution_receives_the_values_of_both_blocks` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw1] PASSED tests/service/test_worker_credentials_route.py::test_a_claimed_execution_receives_the_values_of_both_blocks` |
| `tests/service/test_worker_credentials_route.py::test_another_execution_proof_cannot_release_run_credentials` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw1] PASSED tests/service/test_worker_credentials_route.py::test_another_execution_proof_cannot_release_run_credentials` |
| `tests/service/test_worker_credentials_route.py::test_cancellation_between_decryption_and_audit_refuses_the_release` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw1] PASSED tests/service/test_worker_credentials_route.py::test_cancellation_between_decryption_and_audit_refuses_the_release` |
| `tests/service/test_worker_credentials_route.py::test_every_account_but_the_worker_is_forbidden[account-session]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw1] PASSED tests/service/test_worker_credentials_route.py::test_every_account_but_the_worker_is_forbidden[account-session]` |
| `tests/service/test_worker_credentials_route.py::test_every_account_but_the_worker_is_forbidden[account-token]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw1] PASSED tests/service/test_worker_credentials_route.py::test_every_account_but_the_worker_is_forbidden[account-token]` |
| `tests/service/test_worker_credentials_route.py::test_every_account_but_the_worker_is_forbidden[admin-token]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw1] PASSED tests/service/test_worker_credentials_route.py::test_every_account_but_the_worker_is_forbidden[admin-token]` |
| `tests/service/test_worker_credentials_route.py::test_every_account_but_the_worker_is_forbidden[administrator-session]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw1] PASSED tests/service/test_worker_credentials_route.py::test_every_account_but_the_worker_is_forbidden[administrator-session]` |
| `tests/service/test_worker_credentials_route.py::test_every_account_but_the_worker_is_forbidden[administrator-token]` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw1] PASSED tests/service/test_worker_credentials_route.py::test_every_account_but_the_worker_is_forbidden[administrator-token]` |
| `tests/service/test_worker_credentials_route.py::test_run_and_build_proofs_cannot_be_exchanged` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw1] PASSED tests/service/test_worker_credentials_route.py::test_run_and_build_proofs_cannot_be_exchanged` |
| `tests/service/test_worker_credentials_route.py::test_run_credential_release_requires_execution_bound_authority` | Unit | 2026-12-03T15:25:38+00:00 | macOS, Python 3.11 | `[gw1] PASSED tests/service/test_worker_credentials_route.py::test_run_credential_release_requires_execution_bound_authority` |

## Independent review

Review mode: fallback (built-in reviewer, reduced depth — install the pr-review-toolkit plugin for a full pass).

The reviewer inspected the release transactions, worker call sites and positive tests in a separate context. The harness offered the built-in reviewer. The full toolkit is available in Claude Code with `/plugin install pr-review-toolkit@claude-plugins-official`.

| Severity | Location | Finding and disposition |
| --- | --- | --- |
| Medium | `service/adapter_build_flow.py` | Fixed a duplicate delivery with invalid settings ending the rightful claimant's build. Every repeated take verifies the original proof. |
| Medium | `product_store/adapter_builds.py` | Fixed expired proofs gaining authority when installation renews the build deadline. A late install permanently loses credential access while retaining its normal install window. |
| Coverage | `tests/runtime_schema/test_stored_credential_execution.py` | Verified two completed plans through the production claim function, the official client and the actual HTTP release route. |

The independent reviewer also checked the public runtime description against the stage loader, Compose settings and API routes. Both installation controls allow existing active versions to continue running.

## Deployment decision

The constructor fix remains on the existing adapter branch. This descendant branch holds the claim changes and the Spec Kit design. The design preserves the registered Python classes. A data-only boundary between worker and runner is internal to Sync.

The operator chose to keep the existing deployment and document the limit. The current worker imports registered adapter code and its dependencies with the access of the stage process. The operator guide records the trust required to install and activate an adapter. Four strict expected failures retain the requirements for a future change in isolation.
