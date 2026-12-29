# Contract: the bootstrap command

**Specification**: [spec.md](../spec.md) | **Start sequence**: [start-sequence.md](start-sequence.md)

`python -m infrahub_sync.service.bootstrap` runs the whole setup, whatever the bootstrap record says, and then the
schedule match.

## When an operator runs it

- The Prefect database was lost, or somebody deleted the bucket, the work pool or the Prefect deployment. The record
  still matches, so neither a restart nor `docker compose up -d` creates the missing object again.
- The record names a later Sync version, and the operator goes back to an earlier one.
- The operator changed a credential of the object store and wants the store checked.

Two other callers run it: the bootstrap Job of the Helm chart, until the chart is changed, and `dev.deps` for the
development stack.

On a Compose deployment:

```bash
docker compose run --rm --no-deps sync-api python -m infrahub_sync.service.bootstrap
```

The one-off container publishes no port, so the running Sync API can continue to run. `--no-deps` means that Compose
starts no other service. When the worker is `Created`, the operator then runs `docker compose up -d --wait`.

## Behavior

The command follows [the start sequence](start-sequence.md) from step 2 to step 8, with the same order of the steps, lock,
failure families and log lines. The calls have the same time limits, with the same four exceptions, and the command as a
whole has none. It differs in these points:

1. It makes no comparison in step 4 and in step 6. It always runs the setup, and replaces a record of any version, or
   one that cannot be read.
2. When the wait for the lock ends without the lock, it ends with `setup-lock-not-held`, also when the record now
   matches, because the setup that the operator asked for did not run. This happens when another process holds the lock
   for longer than 35 s. The operator runs the command again.
3. After step 8, it matches the schedules. The match takes no lock and has no time limit of its own. When it fails, the
   command tries it once more, because a match of the Sync API at the same moment can create a schedule first. When
   the second attempt fails too, the command ends with `schedules-not-matched`.

The command does not stop the schedules whose owner is disabled or deleted. Only the Sync API does this, as today.

It validates the CA directory and the settings of the setup. It does not need `INFRAHUB_SYNC_ENCRYPTION_KEY`,
`INFRAHUB_SYNC_WORKER_TOKEN` or the settings of the `admin` account, as today.

## Settings that the command reads

These are the settings of today: `INFRAHUB_SYNC_DATABASE_URL`, the `INFRAHUB_SYNC_S3_*` settings with the credential
chain of boto3, `PREFECT_API_URL` and `PREFECT_API_AUTH_STRING`, `INFRAHUB_SYNC_SERVICE_WORK_POOL`, and the CA
directory. The command takes no argument.

## Exit status

- **0**: the setup and the schedule match completed. The record names this version and work pool.
- **1, with `schedules-not-matched`**: the setup completed and the record is written. Prefect does not hold every
  schedule. The operator runs the command again.
- **1, with another failure family, or with a line that names a file of the CA directory**: the setup did not
  complete, and the record did not change. One exception: when the connection to PostgreSQL is lost while the record
  is written, the command cannot tell whether it was written.

## What does not change

- The module name and the name of the record.
- The text `bootstrap recorded for`, which the tests of the Helm chart read.
- `python -m infrahub_sync.service.deploy`, which applies the deployment only, writes no record and takes no lock.
