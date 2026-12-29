---
title: "Schema mapping"
---

## Schema mapping

> Part of: Develop > Knowledge | Related: [Adapter anatomy](adapter-anatomy.md), [Adding an adapter](../guides/adding-an-adapter.md)

The `schema_mapping` block in `config.yml` is the declarative contract between a source
system and a destination schema. It says which source resources become which destination
models, which fields carry over, how objects are uniquely identified, and which records to
skip or rewrite. The generator turns each entry into a DiffSync model class, and adapters
read the same entries at load time. The pydantic models behind it live in
`infrahub_sync/__init__.py`.

### A mapping entry

Each list item is a `SchemaMappingModel`:

```yaml
schema_mapping:
  - name: InfraDevice          # destination model / kind
    mapping: dcim.devices      # source resource path
    identifiers: ["name"]      # natural key
    filters:                   # optional: which records to keep
      - field: status.value
        operation: "=="
        value: active
    transforms:                # optional: rewrite fields
      - field: name
        expression: "{{ name | lower }}"
    fields:                    # field-by-field mapping
      - name: name
        mapping: name
```

- `name` — the destination model/kind. Must match a node in the destination schema.
- `mapping` — the source resource. Its meaning is adapter-specific: a pynetbox endpoint
  path like `dcim.devices`, a REST collection, a key in a JSON document.
- `identifiers` — the fields that uniquely identify the object. This is the DiffSync natural
  key; it must be stable across runs and present on both sides.
- `filters` — records must match **all** filters to be loaded (see below).
- `transforms` — applied after filtering, in order.
- `fields` — the field mappings (see below).

### Fields

Each field is a `SchemaMappingField` with four levers, checked in this order:

- `static` — assign a literal value, ignoring the source object entirely.
- `mapping` (without `reference`) — read a value from the source record by dot-notation
  path (`get_value` walks dicts and objects; for example, `status.value`).
- `mapping` + `reference` — treat the value as a foreign key into another mapped model.
  The adapter resolves it to that peer's `unique_id`. If the destination field is a list,
  every referenced id is resolved and collected.
- `name` — always the destination field name.

References are how relationships are rebuilt on the destination. Because a reference points
at another model by its identifiers, the referenced model must also appear in
`schema_mapping`, and it must be written first — which is what `order` controls.

A `static` value with a `reference` names a peer that exists only in the destination, such as
Infrahub's built-in `default` IP namespace. The source holds no such record, so the planner
records the peer by its name (`infrahub_sync/plan/destination_only_peer.py`). This works only
when the peer kind appears in `schema_mapping`, every entry for that kind identifies it by the
same single field, and that field is the destination's human-friendly ID for the kind. An entry
with no `mapping` meets the first condition and loads nothing from the source: the NetBox, ACI
and generic REST adapters, for example, return no records for it. The plan then finds the
destination node only in Infrahub and records a delete of it, which apply never executes. This
is what `configs convert --live-schema` writes for an unmapped IP namespace:

```yaml
schema_mapping:
  - name: IpamNamespace
    identifiers: ["name"]
    fields:
      - name: name
  - name: IpamPrefix
    mapping: ipam.prefixes
    identifiers: ["prefix", "ip_namespace"]
    fields:
      - name: prefix
        mapping: prefix
      - name: ip_namespace
        static: default
        reference: IpamNamespace
```

### Identifiers, references, and write order

`order` is the list of models in the sequence they are written to the destination. It is
**auto-computed** from the `reference` edges in `schema_mapping` (a model is written after
everything it references), so you normally omit it. Override it only when the computed order
is wrong — for example to break a cycle. The `local_id` carried on each loaded record is the
source primary key that reference resolution matches against.

<!-- Extracted from dev/specs/archive/001-plan-artifact-saved-apply on 2026-07-28 -->

#### `identifiers` is not the write key

`identifiers` is the **DiffSync natural key**: it decides which source object is "the same object" as
which destination object during the comparison. It is not what keys a write. An **update** is
keyed by the destination object's `id`, recorded at plan time. A **create** has no id, and the server
checks its uniqueness on the **destination kind's `human_friendly_id`** components present in the payload, read
from the destination schema — no `hfid` key is rendered on the wire (ADR 0013).

The two answer different questions and routinely give different answers, so read keying behaviour off
the destination schema and never off `config.yml`. On `examples/netbox_to_infrahub/config.yml`, ten
mapping entries carry a `reference` inside their `identifiers`, while the number of destination kinds
whose *write key* crosses a relationship is five. Taking the configuration-side figure for the
keying figure overstated a keying risk by a factor of two, and the error survived several rounds of
review because both numbers are real counts of something.

What that means for a mapping depends on the action, because the two are keyed differently
([ADR 0013](https://github.com/opsmill/infrahub-sync/blob/feature/v3-develop/dev/adr/0013-writes-are-keyed-by-recorded-id-and-complete-hfid.md)).

**Updates are unaffected by the mismatch.** An update is keyed by the destination `id` recorded for it
at plan time, so a mapping whose `identifiers` do not cover the destination HFID still updates the
object it means — and so does a rename that changes the destination's human-friendly ID, which
`identifiers` alone would have turned into a delete plus a create. Kinds that declare no HFID are
supported for updates for the same reason.

**Creates are where the mapping has to line up.** A create carries no id, so the server matches it on
the HFID components in its payload — and a payload missing one component does not match: it creates a
second object and reports success. Planning therefore refuses a create it cannot prove:

- every HFID component of the destination kind must be named by the operation's `identity`, which
  comes from `identifiers`, so in practice `identifiers` must cover the destination HFID **for kinds
  the sync creates**;
- each of those components must carry a *usable* value: absent, empty and whitespace-only all key
  nothing. `0` and `False` are fine — the destination matches on them;
- a component that crosses a relationship must be resolvable from the referenced peer's own
  identifiers, since that is where the plan holds its value;
- a kind declaring no HFID can be created only where a declared uniqueness constraint is covered by
  its identifiers; the destination refuses the duplicate in that case.

A kind whose HFID crosses a relationship is **supported** — the server matches on the components in
the payload, so no client-side `hfid` is needed and none is rendered.

Infrahub's uniqueness constraint for `IpamPrefix` and `IpamIPAddress` includes `ip_namespace`,
so a mapping of these kinds must map the namespace and name it in `identifiers`.
`examples/netbox_to_infrahub/config.yml` identifies them by `[prefix, ip_namespace]` and
`[address, ip_namespace]` and maps each NetBox VRF to its own namespace. A v2 configuration
that identified them by `vrf` instead is refused at `plan` with
`UnwritableConvergenceIdentityError`; `configs convert --live-schema` maps its namespace to
`default`, where v2 wrote it (see "Fields" above).

Refusals happen at `plan` time, and the write surface repeats the same check; see
[Planned writes and apply](planned-write-and-apply.md).

### Filters

Filters drop records before they enter the store. A record is kept only if it passes every
filter. Each `SchemaMappingFilter` has a `field` (dot-notation path), an `operation`, and a
`value`. The supported operations are:

| Category | Operations |
|----------|------------|
| Equality | `==`, `!=` |
| Ordering (numeric) | `>`, `<`, `>=`, `<=` |
| Membership | `in`, `not in`, `contains`, `not contains` |
| Presence | `is_empty`, `is_not_empty` |
| Pattern | `regex` |
| Network | `is_ip_within` |

`is_empty` / `is_not_empty` ignore `value`; the ordering operations coerce both sides to
`int`. The full operator table is `FILTERS_OPERATIONS` in `infrahub_sync/__init__.py`.

### Transforms

Transforms rewrite a field with a Jinja2 expression after filtering. Each
`SchemaMappingTransform` names a `field` and an `expression`. Expressions run in
`SandboxedNativeEnvironment` (`infrahub_sync/__init__.py`): a Jinja2
`ImmutableSandboxedEnvironment` with native rendering, so the result keeps its native Python
type (`list`, `dict`, `bool`, `int`, `str`) instead of being stringified, and
`StrictUndefined` makes a missing key fail rather than silently producing an empty string.
The whole record is available as template context:

```yaml
transforms:
  - field: name
    expression: "{{ name | upper }}"
  - field: tags
    expression: "{{ tags + ['synced'] }}"
```

Expressions come from registered sync configurations and render inside the Sync worker,
so the sandbox is the control that keeps them from running arbitrary code there. It refuses
private and underscore-prefixed attributes, unsafe callables, and methods that change a
value in place, such as `list.append` or `dict.update`; build a new value instead, as the
`tags` example does. A refused access raises `SecurityError`, which `apply_transform`
reports as `ValueError("Failed to transform ...")`, the same failure a missing key produces.
Admission parses each expression for syntax only; filter names are bound at render time.
Filters an adapter registers through `_add_custom_filters` are ordinary Python and are not
sandboxed, so keep them free of side effects.

Each process compiles an expression once and renders the compiled template for each record. A model
that defines `_add_custom_filters` is the exception: the hook receives the record, so its expressions
are compiled again for each record.

### See also

- [Adapter anatomy](adapter-anatomy.md) — how an adapter reads these entries at load time.
- [Adding an adapter](../guides/adding-an-adapter.md) — writing a mapping for a new system.
- [Planned writes and apply](planned-write-and-apply.md) — how identities and references are
  resolved when a saved plan is applied.
- User-facing configuration reference under `docs/docs/`.
