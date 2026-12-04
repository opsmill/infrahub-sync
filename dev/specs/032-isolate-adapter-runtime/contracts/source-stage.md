# Proposed source stage boundary

The operator deferred this design on 3 December 2026. The [accepted scope](../spec.md) keeps the
registered adapter and Sync engine in the same worker stage interpreter.

The trusted worker resolves the configuration, verifies the adapter archive against the registered checksum, and records the version used by the run. Trust in that checksum establishes which bytes to execute. The worker must keep the archive off its Python import path.

## Inputs to the runner

- The verified adapter archive, declaration and expected checksum for this stage.
- Source settings and its released credential, the configured mapping, the target branch when the source needs it, and the schema fields used by the mapping. The trusted worker resolves the destination schema before sending this projection.
- For a warm read, only this configuration's prior source rows, completeness information and cursors. The runner must never receive product-store access or a filesystem path into the worker's cache.

Credentials travel over the authenticated stage connection. Keep them out of command lines, flow parameters, log messages and reusable work directories. The runner must be ready and bound to this stage before it receives a credential.

## Results accepted by the worker

The worker receives typed records, source identities, load-report entries, safe cursors and completeness by resource. It checks kinds and fields against the trusted mapping and enforces limits before allocating unbounded memory or writing any artifact. It determines the snapshot paths, compares records to the destination and constructs the plan itself. A source must never supply a module name for the worker to import, a class to instantiate, a filesystem output path, a destination operation or a serialized Python object.

An incomplete result fails the source read. The trusted worker retains the previous successful snapshot and cursors, and handles the failure through the existing stage failure path. The observation attached to a failed stage must contain a bounded failure category. Treat adapter stdout and stderr as untrusted input.

## Compatibility checks

Exercise a cold plan, an incremental NetBox or Nautobot read, a source with a custom model loader, a source using a native library and a stage that is cancelled while reading. Compare source identities, counts, load reports, cursor advancement, plan operations and checksums with fixtures on the adapter branch. An apply, verify or resume must still work when the source runner is down.

## Deployment qualification

Check that the adapter cannot read the worker's environment or files, connect to the control-plane stores, retain a writable cache across stages, or receive another stage after cancellation or time-out. Test two concurrent requests and a connection lost partway through a response. The deployment must destroy the execution environment, including descendants, before reusing its capacity.
