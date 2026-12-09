# Implementation plan

On 3 December 2026 the operator retained the current deployment topology and accepted the runtime
access documented in the [operator guide](../../../docs/docs/adapters/managing-adapters.mdx#adapter-runtime-access).

## Approved work

1. Give the registered source constructor its own resolved settings and the declared destination
   settings. Pass the released destination credential to the destination constructor.
2. At the durable claim, bind a fresh secret to the run execution or build job. Verify it along with
   worker authentication and the active claim on release. Keep only a verifier in private storage.
   Reject historical claims without a verifier. Exercise the official client, both stores and deployment startup paths.
3. Document the worker permissions shared with registered adapters, the scope of the credential
   checks and the effect of disabling new installs. Retain four strict expected failures that
   record the environment visible at import.

## Deferred work

The earlier [runner design](./contracts/source-stage.md), enforcement in the shipped deployment,
and qualification of an isolated runtime are outside this implementation. The existing worker
continues to load adapter and model classes in its own stage interpreter. See
[T003 through T005](./tasks.md#deferred-adapter-execution-work).
