# Contract: the bootstrap command

**Specification**: [spec.md](../spec.md) | **Start sequence**: [start-sequence.md](start-sequence.md)

`python -m infrahub_sync.service.bootstrap` runs the whole setup, whatever the bootstrap record says.

## When an operator runs it

- Somebody deleted the bucket, the work pool or the Prefect deployment, and the record still matches.
- The record names a later Sync version, and the operator goes back to an earlier one.
- The operator changed a credential of the object store and wants the store checked.
- The bootstrap Job of the Helm chart runs it, until the chart is changed.
- `dev.deps` runs it for the development stack.

On a Compose deployment:

```bash
docker compose run --rm --no-deps sync-api python -m infrahub_sync.service.bootstrap
```

The one-off container publishes no port, so the running Sync API can continue to run. `--no-deps` means that
Compose starts no other service.

## Behavior

The command follows [the start sequence](start-sequence.md) from step 2 to step 10, with the same waits, time
limits, lock, failure families and log lines. It differs in two points:

1. It does not compare the record with itself, in step 4 and in step 8. It always runs the setup, and
   replaces a record of any version, or one that cannot be read.
2. When the wait for the lock ends without the lock, it ends with `setup-lock-not-held`, also when the record
   now matches, because the setup that the operator asked for did not run.

It validates the CA directory and the settings of the setup. It does not need
`INFRAHUB_SYNC_ENCRYPTION_KEY`, `INFRAHUB_SYNC_WORKER_TOKEN` or the settings of the `admin` account, as today.

## Settings that the command reads

These are the settings of today: `INFRAHUB_SYNC_DATABASE_URL`, the `INFRAHUB_SYNC_S3_*` settings with the
credential chain of boto3, `PREFECT_API_URL` and `PREFECT_API_AUTH_STRING`,
`INFRAHUB_SYNC_SERVICE_WORK_POOL`, and the CA directory. The command takes no argument.

## Exit status

| Status | Meaning |
|---|---|
| 0 | The setup completed, and the record names this version and work pool |
| 1 | The setup did not complete. The last line is `refused: <failure family>`, or names a file of the CA directory |

## What does not change

- The module name and the name of the record.
- The text `bootstrap recorded for`, which the tests of the Helm chart read.
- `python -m infrahub_sync.service.deploy`, which applies the deployment only and writes no record.
