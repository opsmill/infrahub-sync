# Contract: what a destination adapter outside Sync implements

This is the contract between Sync and a destination adapter that lives in `opsmill/infrahub-sync-adapters` (design,
"The contract between Sync and a destination adapter"). The Peering Manager adapter of the adapters specification
implements it.

## Declaration (`infrahub-sync-adapter.json`)

```json
{
  "roles": ["source", "destination"],
  "destination_write_operations": ["create", "update"],
  "destination_schema_read": true
}
```

The other fields are unchanged. See [declaration.md](./declaration.md) for the install checks.

## Adapter class

| Member | Kind | Signature | Called by |
| --- | --- | --- | --- |
| `read_destination_schema` | class method | `(package: ConfigurationPackage, branch: str \| None) -> Mapping[str, Any]` | a plan or sync run, the scheduled-start check, the destination check job |
| `new_peer_resolver` | method | `() -> PeerResolver` | apply and resume, once per apply |
| `apply_planned_operation` | method | `(*, operation: PlannedOperation, peers: PeerResolver) -> str` | apply and resume, once per operation; returns the node id |
| `DestinationNodeReader` methods | methods | as in `infrahub_sync/plan/destination_check.py:77` | `verify` and resume |
| `destination_binding` | attribute | `DestinationBindingRecord` (`url`, and `branch=None` without branches) | the plan, which records it and covers it with the plan checksum (`infrahub_sync/potenda/__init__.py:1027`) |

Rules:

- `read_destination_schema` returns the snapshot shape documented at
  `infrahub_sync/configuration/capabilities.py:35-44`, and raises `DestinationSchemaReadError` and nothing else for a
  read that fails. It reads the token from `destination_token`. It performs I/O only when called.
- Each attribute of the snapshot has a kind of `ATTRIBUTE_TYPE_DOMAIN` (`infrahub_sync/runtime_schema/models.py`).
  The kind `Float` holds a decimal value. Infrahub has no such kind, so only a destination outside Sync declares it.
  Sync stores a `Float` value as a finite Python `float`, refuses NaN, the infinities and booleans, and refuses a
  `Float` attribute as an identifier of a kind. `verify` matches a planned `Float` value with the same number read as an
  `int`, a `float`, a `Decimal` or a decimal string.
- `branch` is `None` for a destination without branches. Only Infrahub has branches.
- `PeerResolver` is the Protocol of `infrahub_sync/plan/peer_resolver.py`.
- Sync refuses a run whose destination gives no `destination_binding`, before the plan is saved.
- A failed HTTP write raises a `requests.HTTPError`, `requests.ConnectionError`, `requests.Timeout`,
  `httpx.HTTPStatusError`, `httpx.NetworkError` or `httpx.TimeoutException` (an `HTTPError` or `HTTPStatusError`
  carries its response), or a subclass of `PlanArtifactError` whose cause chain holds one. Sync records these as a
  failed operation (`OPERATIONAL_APPLY_FAILURES` and `EXTERNAL_DESTINATION_HTTP_FAILURES`) and classifies them
  ([failure-types.md](./failure-types.md)). Any other exception propagates as a defect.
- The peer resolver raises `PeerNotFoundError` or `PeerAmbiguousError` from `infrahub_sync/plan/errors.py` for a peer
  that cannot be resolved.

## What Sync guarantees

- Sync imports the adapter only in a run, the scheduled-start check and the destination check job, through the loader
  of `infrahub_sync/adapter_files/loading.py` (spec 031 T281 for a destination).
- Sync never calls `read_destination_schema` for an adapter whose declaration does not state
  `destination_schema_read: true`.
- Sync refuses a run whose destination class has no `read_destination_schema`, before any read.
