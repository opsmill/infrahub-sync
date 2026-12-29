# Data model: The Sync API sets up its own deployment, without the `sync-bootstrap` container

**Specification**: [spec.md](spec.md) | **Research**: [research.md](research.md)

## Bootstrap record

The table `bootstrap_record` and the model `BootstrapRecord` do not change.

| Column | Type | Meaning |
|---|---|---|
| `record_id` | `INTEGER PRIMARY KEY CHECK (record_id = 1)` | One row at most |
| `sync_version` | `TEXT NOT NULL` | The Sync version that completed the last setup |
| `work_pool` | `TEXT NOT NULL` | The work pool of the last setup |
| `completed_at` | `TEXT NOT NULL` | When a setup first completed for this version and work pool |

A write for the same version and work pool leaves the row as it is, as today.

## Setup hash

A new table in the schema text of `infrahub_sync/product_store/store.py`, directly after
`bootstrap_record`:

```sql
CREATE TABLE IF NOT EXISTS setup_hash (
    record_id INTEGER PRIMARY KEY CHECK (record_id = 1), inputs_sha256 TEXT NOT NULL
);
```

`inputs_sha256` holds 64 lower-case hexadecimal characters. A write replaces the row.

The hash is the SHA-256 of the canonical JSON (`canonical_json_bytes`) of this object:

| Field | Value | Source |
|---|---|---|
| `s3_endpoint` | The endpoint, or null | `INFRAHUB_SYNC_S3_ENDPOINT_URL` |
| `s3_bucket` | The bucket | `INFRAHUB_SYNC_S3_BUCKET` |
| `s3_prefix` | The key prefix, without its outer slashes; `infrahub-sync` when it is not set | `INFRAHUB_SYNC_S3_PREFIX` |
| `s3_region` | The region, or null | `INFRAHUB_SYNC_S3_REGION` |
| `s3_addressing_style` | `path`, `virtual`, or `auto` when neither the style nor an endpoint is set | `INFRAHUB_SYNC_S3_ADDRESSING_STYLE` |
| `prefect_api_url` | The Prefect API URL, without a user name or a password | The Prefect setting `api.url` |
| `work_pool` | The work pool | `INFRAHUB_SYNC_SERVICE_WORK_POOL` |
| `deployment` | `flow_name`, `pull_steps`, and the keys of `SERVICE_DEFINITION.to_deployment_input()`: today `name`, `tags` and `entrypoint` | `service/orchestration.py`, `service/deploy.py` |

No access key, secret key, database password, API token, encryption key or Prefect sign-in is a field.
[Research R9](research.md#r9-the-setup-hash) gives the effect of an upgrade.

## Functions of the product store

Module functions in `infrahub_sync/product_store/store.py`, next to `read_bootstrap_record`. Each takes
a connection that the caller owns.

- `read_bootstrap_record(connection)`: no change. The worker and `check_bootstrap_record` use it.
- `read_setup_hash(connection) -> str | None`: returns `None` when the table or the row does not exist.
- `write_bootstrap_record(connection, record, setup_hash, *, placeholder="%s") -> None`: writes both rows
  and commits once (FR-012). `placeholder` is `"?"` for the SQLite tests.
- `refuse_unusable_database(cursor, dialect) -> None`: the two read-only checks that `_initialize` runs
  first today. It raises `EarlierProductDatabaseError` or `DuplicateConfigurationNamesError`, and changes
  nothing.

`ProductProjection.write_bootstrap_record`, and the method of the same name on the run store and on its
protocol, are removed. Their only caller in the product is the setup.

## How a start compares the record with itself

The installed version is `installed_server_version()`. Versions are ordered with
`packaging.version.Version`.

| Stored record | Stored hash | The Sync API | The bootstrap command |
|---|---|---|---|
| None | Any | Runs the setup | Runs the setup |
| Later version | Any | Refuses to start, changes nothing | Runs the setup, replaces the record |
| Same version, same work pool | Same | Skips the setup | Runs the setup |
| Same version, same work pool | None, or different | Runs the setup | Runs the setup |
| Same version, another work pool | Any | Runs the setup | Runs the setup |
| Earlier version | Any | Runs the setup | Runs the setup |
| Cannot be read as a record, or not a PEP 440 version | Any | Refuses to start with `bootstrap-record-failed` | Runs the setup, replaces the record |

"Same version" compares the text of the two versions, as the start check of the worker does. A version
that has another text and is not later runs the setup.

The Sync API makes this comparison twice: on its first read, and again after it got the lock. When the wait for the
lock ended without the lock, only "Skips the setup" lets the start continue. The bootstrap command always runs the
setup, and does not make this comparison.
