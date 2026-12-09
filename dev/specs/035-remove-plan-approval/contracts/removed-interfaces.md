# Interfaces removed with plan approval

## CLI

| Before | After |
| --- | --- |
| `infrahub-sync approve RUN_ID --expected-checksum …` | Unknown command; Typer's "No such command" error, exit code 2. |
| `infrahub-sync whoami` prints `approval_required` | No approval line. |
| `infrahub-sync runs show` prints the approval | No approval line. |
| `apply`, `sync`, `runs resume` and `schedules` help and refusals mention approval | No mention. |

## HTTP API

| Before | After |
| --- | --- |
| `POST /runs/{run_id}/approve` | 404, like any unknown route. Not in the OpenAPI document. |
| `GET /me` field `approval_required` | Absent. |
| Run resource field `approval` | Absent. |
| Refusals `approval-required`, `approval-checksum-mismatch`, `approval-required-for-sync`, `approval-required-for-schedule`, `already-approved` | Never returned. |
| Schedule state reason `approval-required`, start outcome `skipped-approval-required`, automatic resume reason `approval-missing` | Never returned. |

## Environment

| Before | After |
| --- | --- |
| `INFRAHUB_SYNC_REQUIRE_APPROVAL` read and validated at start-up | Not read. No warning, whatever its value. |

## Unchanged

- `verify`, `apply --expected-checksum`, `runs resume`, `--confirm-left-out`,
  `--write-to-default-branch`, branch-review schedules.
- `accounts decide-role-request` with its `approve` / `decline` decision.
