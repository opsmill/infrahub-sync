# Registered source adapters and worker credentials

On 3 December 2026 the operator chose to keep the current deployment topology and document its
isolation limit. The earlier proposal for a disposable source runner is deferred. Registered
adapters retain the Python adapter and model interface from spec 031.

## Accepted requirements

- FR-004. Bind credential release to proof held by the claimant of the specific run execution or
  build. Check the claim is still active, and reject a shared worker bearer alone before releasing
  a value or recording a successful release. Do not store plaintext proof in ordinary run records
  or logs. Scheduled runs and resumes acquire proof for their own executions.
- FR-005. Preserve source extraction, incremental cursors, load reports, mapping, references, plan
  checksums and existing adapter author interfaces. Apply, verify and resume use only the destination.
  The registered source constructor receives its own resolved settings and the declared destination
  settings. The destination constructor receives the released destination value.

A plan or sync imports the registered source and model into the same interpreter as the worker
stage. The operator must trust the adapter and its locked dependencies with the stage's
environment, filesystem permissions and network access. The constructor and release checks
do not provide operating-system isolation.
[Operator guide](../../../docs/docs/adapters/managing-adapters.mdx#adapter-runtime-access)

## Acceptance and regression coverage

A registered source constructor omits the released destination credential while the destination can
use it. Run and build credential tests accept the correct live claim, refuse missing, expired,
wrong-role and cross-job proof, and audit successful releases. These meet the constructor portion
of original success criterion 1 and the release checks of criterion 2.

Of the seven original regression cases, the constructor and both claim-bound release cases pass.
The four strict expected failures cover the deployment environment visible at adapter import for
PostgreSQL, S3, Prefect and the Sync worker token.
[Regression cases](../031-registered-adapters/quickstart.md#worker-credential-and-isolation-tests)

## Deferred runner proposal

The following original requirements are outside the approved scope.

- FR-001. Move every registered adapter hook, including module import, model construction and native
  extensions, across a validated data-only interface.
- FR-002. Restrict the runner to its declared source, credential, verified code and extraction
  inputs. Isolate it from destination credentials, other jobs and control-plane services.
- FR-003. Enforce separate processes, files and network privileges in the deployment. Bound runner
  lifetime and resources, including cancellation and overlapping runs. Fail closed if unavailable.

The remaining original success criteria depend on this runner. They require credentials to be absent
throughout adapter execution (criterion 1), independent processes and writable files for concurrent
runs (criterion 3), and seven passing regressions observed through the isolated runtime (criterion 4).
The [proposed contract](./contracts/source-stage.md) records the design for future consideration.
