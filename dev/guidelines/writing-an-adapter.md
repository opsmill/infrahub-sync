---
title: "Writing an adapter"
---

## Writing an adapter

> Part of: Develop > Guidelines | Related: [Adapter anatomy](../knowledge/adapter-anatomy.md), [Adding an adapter](../guides/adding-an-adapter.md)

Rules for writing an adapter connector. They assume you understand the
[adapter anatomy](../knowledge/adapter-anatomy.md); this document is about *how* to write the
code, not what the pieces are. The repository-wide standards in `AGENTS.md` still apply —
this narrows them to adapters.

### Inherit the mixins, in order

**Always declare the mixin before the DiffSync base:**

```python
# ✅ Good — mixin first, so its methods win
class MyAdapter(DiffSyncMixin, Adapter): ...
class MyModel(DiffSyncModelMixin, DiffSyncModel): ...

# ❌ Bad — DiffSync base shadows the mixin contract
class MyAdapter(Adapter, DiffSyncMixin): ...
```

Set a `type` class attribute (for example `type = "NetBox"`); it is used in log lines and to
decide whether the adapter is acting as the source.

### Reuse the read loop

**Always implement `list_records` and `record_to_data`, and keep the base-class `model_loader`:**

```python
# ✅ Good — the base-class read loop filters, transforms and admits each record
def list_records(self, model_name, element):
    return self.client.get(element.mapping)

# ❌ Bad — re-implements filtering, diverges from every other adapter
def list_records(self, model_name, element):
    return [r for r in self.client.get(element.mapping) if r["status"] == "active"]
```

On a source read, the base-class `model_loader` applies each mapping entry's filters of
`config.yml`, and `load_record` applies its transforms and records each source record it cannot
build in `load_report`. A destination read applies neither. Filtering,
transforming or catching errors in an adapter means filters and transforms behave differently
per system, and the plan does not list the records the adapter skipped. For a
REST source, subclass `GenericrestapiAdapter` of the generic REST API adapter project
(`infrahub_sync_genericrestapi.adapter` in `opsmill/infrahub-sync-adapters`) instead of writing HTTP
handling from scratch, and override only the settings defaults you need (see
`adapters/peeringmanager/infrahub_sync_peeringmanager/adapter.py` in that repository).

### Type and document the public surface

**Always type new code and give public classes and methods a concise docstring:**

The codebase is clean under `ty` with no `[[tool.ty.overrides]]` blocks. Do not add overrides
to mask errors — fix the type, or use a targeted `# ty: ignore[<rule>]` with a short reason at
the call site. New code must be Ruff-clean and pass `uv run invoke lint`.

### Raise specific exceptions

**Always raise a specific exception with a clear message; never swallow errors broadly:**

```python
# ✅ Good
if not schema_element:
    msg = f"Schema mapping for model '{reference}' not found."
    raise ValueError(msg)

# ❌ Bad
try:
    ...
except Exception:
    pass
```

Handle the failure modes that matter for a connector explicitly: authentication (401 / 403),
timeouts, empty pages, and pagination. Let unexpected errors surface rather than hiding them.

### Log with structlog, never secrets

**Always use `structlog`; never `print`, and never log credentials:**

```python
import structlog

logger = structlog.get_logger(__name__)

logger.info("devices read", endpoint="dcim/devices", count=len(devices))
```

Create the logger with `structlog.get_logger(__name__)`, not `logging.getLogger`. The event
reaches the standard `logging` handlers with the key-value pairs in the message text, here
`devices read endpoint=dcim/devices count=3`. A `"%s"`-style message with positional
arguments is also accepted.

Include useful context — endpoint, model name, object counts — but never tokens, passwords,
or full auth headers. The same rule applies to exception messages and tracebacks.

> Some example adapters under `examples/` use `print` for illustration. The adapters under
> `adapters/` and the Infrahub adapter in `infrahub_sync/adapters/` use structured logging.

### Handle the vendor client and credentials

**Always make the vendor client a dependency of the project, and read each credential through
`select_runtime_credential`:**

```python
import pynetbox

from infrahub_sync.configuration.credentials import select_runtime_credential

url = select_runtime_credential(settings, "url", ("NETBOX_ADDRESS", "NETBOX_URL"))
token = select_runtime_credential(settings, "token", ("NETBOX_TOKEN",))
```

- The vendor client (`pynetbox`, `pynautobot`, …) is a dependency in the `pyproject.toml` of the
  adapter project, not of the Sync package. Import it at the top of the module. Each sync worker installs
  it from the lock of the project, unless Sync provides it.
- Read each credential setting through `select_runtime_credential` in
  `infrahub_sync/configuration/credentials.py`, as the `aci`, `genericrestapi`, `nautobot`,
  `netbox` and `prometheus` adapters and the Infrahub adapter do. For a registered sync configuration it
  returns the setting only: the worker filled it with the value that the Sync API released for the
  run, and no environment variable is read. Outside a registered sync configuration, which is the direct
  Prefect flow and direct adapter use, it reads the environment variables that the adapter names
  first and falls back to `settings`. Never hardcode, print, commit, or log a secret. Keep example
  configs sanitized.
- A registered sync configuration names a stored credential in the block (`credential: <name>`) and holds
  no credential setting ([ADR 0057](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0057-the-sync-api-stores-credentials-and-releases-them-to-the-worker-account.md)). An adapter that gains a credential setting changes these places
  in one commit:
    - `credential_setting_paths` in `infrahub-sync-adapter.json` of the project, so that a value in
      `settings` is refused;
    - `credential_fields` in the same declaration: `fixed` for an adapter that always needs the same
      fields, or `by_setting` for an adapter whose fields depend on a setting such as
      `auth_method`. A stored credential holds only `token`, `username` and `password`, so the map
      says which of them fills the setting. Without a map, a credential that a block names reads
      as not used;
    - the adapter's documentation page, with the fields that its block needs.

  No Compose file changes: no service receives a source or destination credential as a
  variable, and `test_no_service_is_given_a_credential_variable` in
  `tests/compose/test_compose_contract.py` fails when one does.

<!-- Extracted from dev/specs/archive/001-plan-artifact-saved-apply on 2026-07-28 -->

### Implement the planned-write surface as a whole, or not at all

Applies to the Infrahub destination only. The declaration of an installed adapter states the role `source` only, so the
Infrahub adapter of the Sync package is the only destination. Both members are typed with Infrahub's concrete
`PeerResolver`, so another destination cannot conform statically without importing the Infrahub
adapter. An adapter-neutral resolver type is a tracked follow-up — raise it rather than working
around the import.

**Always provide both members if a destination adapter supports applying a saved plan:**

```python
# ✅ Good — both members, so the pre-write gate passes and `ty` checks the call sites
class MyAdapter(DiffSyncMixin, Adapter):
    def new_peer_resolver(self) -> PeerResolver: ...
    def apply_planned_operation(
        self, *, operation: PlannedOperation, peers: PeerResolver
    ) -> str: ...
```

`PlannedWriteDestination` is a `runtime_checkable` Protocol, so the engine's gate checks **member
presence only, never signatures**. An adapter with only one member fails the gate before writing.
If your adapter is not a planned-write destination, implement neither member and let the
gate refuse it by name. See
[Planned writes and apply](../knowledge/planned-write-and-apply.md).

Within `apply_planned_operation`:

- **Refuse; never silently drop.** An unresolvable or ambiguous peer raises and fails the run, naming the
  peer, the referring operation and the operator's next action. A dropped relationship makes the applied
  set differ from the reviewed set exactly as a dropped operation does.
- **Do not re-render a whole node to write part of it.** Rendering a node the SDK considers existing
  nulls unmapped optional cardinality-one relationships. Write only the fields you mean to change.
- **Do not read the comparison store.** A saved-plan apply has no comparison; resolve through the
  per-apply resolver, which the destination itself builds.
- **Never split a DiffSync `unique_id` to recover identifiers.** Split a schema path if you must; never a
  data value. Plan operations carry peer identities as nested `{peer_kind, identity}` pairs precisely so
  you do not have to.

### Keep model writes inherited

Models inherit `create`, `update` and `delete` from DiffSync. V3 does not call those methods.
The service composes `sync` from plan, verify and apply. During apply, the engine calls the
destination adapter's `apply_planned_operation`, with a resolver from `new_peer_resolver`.
If a destination does not implement both methods, the pre-write gate refuses `sync` and `apply`.

### Anti-patterns

| Anti-pattern | Do instead |
|--------------|------------|
| Implementing one of the two planned-write members | Implement both, or neither |
| Whole-node re-render to change one relationship | Write `id` plus only the fields being replaced |
| Splitting a `unique_id` on `__` to get identifiers | Read the nested `{peer_kind, identity}` pair |
| Silently dropping an unresolvable peer on the apply path | Raise, naming the peer and the next action |
| Implementing model `create` / `update` / `delete` for V3 writes | Implement the planned-write surface on the adapter |
| Inline filtering / transforming in the adapter, or an adapter-own `model_loader` | `list_records` and `record_to_data`, with the base-class read loop |
| Hand-rolled HTTP for a REST source | Subclass `GenericrestapiAdapter` of the generic REST API adapter project |
| `except Exception: pass` | Catch the specific error; surface the rest |
| `print()` for diagnostics | `structlog` with context |
| Hardcoded URL or token | `select_runtime_credential` with the setting and the adapter's environment variables |
| A vendor client added to the root `pyproject.toml` | A dependency of the adapter project |
| Declaring `cursor_tier_for` without `list_changed_since` | Implement both, or leave the tier `NONE` |

### See also

- [Adapter anatomy](../knowledge/adapter-anatomy.md) — the contract these rules apply to.
- [Testing adapters](testing-adapters.md) — what to test once it is written.
- [Adding an adapter](../guides/adding-an-adapter.md) — the end-to-end procedure.
- [Planned writes and apply](../knowledge/planned-write-and-apply.md) — the write surface these
  planned-write rules apply to.
