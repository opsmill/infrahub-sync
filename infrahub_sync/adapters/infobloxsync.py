"""Read IPv4 IPAM collections from Infoblox without source-side writes."""

from __future__ import annotations

import copy
import ipaddress
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import structlog
from diffsync import Adapter, DiffSyncModel
from jinja2 import TemplateSyntaxError, meta, nodes
from jinja2.nativetypes import NativeEnvironment

from infrahub_sync import (
    DiffSyncMixin,
    DiffSyncModelMixin,
    SchemaMappingField,
    SchemaMappingModel,
    SyncAdapter,
    SyncConfig,
)
from infrahub_sync.adapters.infobloxsync_client import (
    RESOURCES,
    InfobloxClient,
    InfobloxError,
    InfobloxResource,
    settings_from,
)
from infrahub_sync.adapters.utils import get_value

if TYPE_CHECKING:
    import builtins

logger = structlog.get_logger(__name__)
BASE_FIELDS = {
    "networkview": {"name"},
    "network": {"network", "network_view"},
    "networkcontainer": {"network", "network_view"},
    "range": {"start_addr", "end_addr", "network_view"},
    "fixedaddress": {"ipv4addr", "network_view"},
    "extensibleattributedef": {"name", "type"},
}
PEER_TYPES = {"network_view": "networkview", "network_container": "networkcontainer", "network": "network"}


@dataclass
class _Entry:
    key: str
    mapping: SchemaMappingModel
    resource: str
    options: InfobloxResource
    fields: set[str]
    identifiers: list[str]


@dataclass
class _Row:
    entry: _Entry
    raw: dict[str, Any]
    data: dict[str, Any]
    model: DiffSyncModel | None = None


def _selection(mapping: SchemaMappingModel, resource: str, options: InfobloxResource) -> set[str]:
    fields = set(BASE_FIELDS[resource]) | set(options.extra_fields)
    derived: set[str] = set()
    transforms = mapping.transforms or []
    outputs = {transform.field for transform in transforms}
    for field in mapping.fields:
        if field.static is None and field.mapping and field.mapping.split(".", 1)[0] not in outputs:
            fields.add(field.mapping.split(".", 1)[0])
    fields.update(item.field.split(".", 1)[0] for item in mapping.filters or [])
    for transform in transforms:
        try:
            tree = NativeEnvironment().parse(transform.expression)
        except TemplateSyntaxError:
            msg = "Infoblox: invalid transform syntax"
            raise InfobloxError(msg) from None
        if not options.extra_fields and any(
            not isinstance(node.arg, nodes.Const) for node in tree.find_all(nodes.Getitem)
        ):
            msg = "Infoblox: dynamic transform requires explicit extra_fields"
            raise InfobloxError(msg)
        fields.update(meta.find_undeclared_variables(tree) - derived)
        derived.add(transform.field)
    fields.discard("_ref")
    if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name) for name in fields):
        msg = "Infoblox: selection must name raw properties"
        raise InfobloxError(msg)
    if resource == "extensibleattributedef" and "extattrs" in fields:
        msg = "Infoblox: extensibleattributedef has no extattrs field"
        raise InfobloxError(msg)
    return fields


def _cidr(value: object) -> str:
    try:
        return str(ipaddress.IPv4Network(str(value), strict=False))
    except (ValueError, TypeError):
        msg = "Infoblox: invalid IPv4 network relationship"
        raise InfobloxError(msg) from None


class InfobloxsyncAdapter(DiffSyncMixin, Adapter):
    """Load every configured IPv4 IPAM entry, staging models per kind."""

    type = "Infobloxsync"

    def __init__(self, target: str, adapter: SyncAdapter, config: SyncConfig, *args: Any, **kwargs: Any) -> None:
        if target != "source":
            msg = "Infoblox: this adapter can only be used as a source"
            raise InfobloxError(msg)
        super().__init__(*args, **kwargs)
        self.target = target
        self.config = config
        self.options = settings_from(adapter.settings or {})
        self._entries: dict[str, list[_Entry]] = defaultdict(list)
        self._cache: dict[tuple[str, tuple[tuple[str, str], ...]], list[dict[str, Any]]] = {}
        self._loaded: dict[str, list[_Row]] = {}
        self._unique_ids: dict[str, set[str]] = {}
        self._index: dict[tuple[str, str, str, str], list[_Row]] = defaultdict(list)
        self._validate()
        self.client = InfobloxClient(self.options)

    def _entry_keys(self) -> tuple[list[str], Counter[str]]:
        mappings = self.config.schema_mapping
        names = Counter(item.name for item in mappings)
        pairs = Counter((item.name, item.mapping) for item in mappings)
        occurrences: Counter[tuple[str, str | None]] = Counter()
        keys: list[str] = []
        for item in mappings:
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", item.name) or (
                item.mapping is not None and item.mapping not in RESOURCES
            ):
                msg = "Infoblox: invalid kind or unsupported resource"
                raise InfobloxError(msg)
            occurrences[item.name, item.mapping] += 1
            key = item.name if names[item.name] == 1 else f"{item.name}/{item.mapping}"
            if pairs[item.name, item.mapping] > 1:
                key += f"/{occurrences[item.name, item.mapping]}"
            keys.append(key)
        destination_only = {item.name for item in mappings if item.mapping is None}
        if any(names[name] != 1 for name in destination_only):
            msg = "Infoblox: destination-only kinds must have exactly one schema_mapping entry"
            raise InfobloxError(msg)
        readable_keys = {key for key, item in zip(keys, mappings, strict=True) if item.mapping is not None}
        unknown = self.options.resources.keys() - readable_keys
        if unknown:
            msg = f"Infoblox: invalid/ambiguous resource keys; valid keys: {', '.join(sorted(readable_keys))}"
            raise InfobloxError(msg)
        return keys, names

    def _validate(self) -> None:
        keys, names = self._entry_keys()
        mappings = self.config.schema_mapping
        identities: dict[str, tuple[str, list[str]]] = {}
        roles: dict[tuple[str, str], str | None] = {}
        for key, mapping in zip(keys, mappings, strict=True):
            if mapping.mapping is None:
                if not mapping.identifiers or not set(mapping.identifiers) <= {field.name for field in mapping.fields}:
                    msg = f"Infoblox: {key}: destination-only kind requires identifiers and their fields"
                    raise InfobloxError(msg)
                continue
            resource = str(mapping.mapping)
            options = self.options.resources.get(key, InfobloxResource())
            allowed = RESOURCES[resource]
            if len(options.params) > 1 or any(
                name not in allowed and not (resource == "network" and re.fullmatch(r"\*[^=~:!<>*\r\n]+", name))
                for name in options.params
            ):
                msg = f"Infoblox: {key}: unsupported server filter or combined filters"
                raise InfobloxError(msg)
            model = getattr(self, mapping.name, None)
            identifiers: list[str] = list(mapping.identifiers or getattr(model, "_identifiers", ()))
            if names[mapping.name] > 1 and not mapping.identifiers:
                msg = f"Infoblox: {key}: repeated kind requires explicit identifiers"
                raise InfobloxError(msg)
            if mapping.name in identities and identities[mapping.name][1] != identifiers:
                msg = f"Infoblox: {identities[mapping.name][0]} and {key}: identifiers differ"
                raise InfobloxError(msg)
            identities[mapping.name] = key, identifiers
            field_names = {field.name for field in mapping.fields}
            if not identifiers or not set(identifiers) <= field_names:
                msg = f"Infoblox: {key}: every identifier must have a field mapping"
                raise InfobloxError(msg)
            required = {
                name
                for name, info in getattr(model, "model_fields", {}).items()
                if info.is_required() and name != "local_id"
            }
            if required - field_names:
                msg = (
                    f"Infoblox: {key}: required model fields are unmapped: {', '.join(sorted(required - field_names))}"
                )
                raise InfobloxError(msg)
            self._validate_fields(key, mapping, identifiers, roles)
            entry = _Entry(key, mapping, resource, options, _selection(mapping, resource, options), identifiers)
            self._entries[mapping.name].append(entry)
        self._validate_order(set(names))

    def _validate_order(self, names: set[str]) -> None:
        try:
            order = self.config.compute_order()
        except ValueError:
            msg = "Infoblox: invalid kind dependency order"
            raise InfobloxError(msg) from None
        if len(order) != len(names) or set(order) != set(names):
            msg = "Infoblox: order must contain each kind exactly once"
            raise InfobloxError(msg)
        for kind, entries in self._entries.items():
            for entry in entries:
                for field in entry.mapping.fields:
                    if (
                        field.reference
                        and field.reference != kind
                        and order.index(field.reference) >= order.index(kind)
                    ):
                        msg = f"Infoblox: {entry.key}: referenced kind must load first"
                        raise InfobloxError(msg)
        setattr(self, "top_level", order)  # DiffSync declares ClassVar; order is instance-specific.

    def _validate_fields(
        self, key: str, mapping: SchemaMappingModel, identifiers: list[str], roles: dict[tuple[str, str], str | None]
    ) -> None:
        mappings = self.config.schema_mapping
        names = {item.name for item in mappings}
        resource = mapping.mapping
        identifier_inputs = {field.mapping for field in mapping.fields if field.name in identifiers}
        if resource in {"network", "networkcontainer", "range", "fixedaddress"} and not (
            "_ref" in identifier_inputs or "network_view" in identifier_inputs
        ):
            msg = f"Infoblox: {key}: identifiers must include the network view or an opaque _ref"
            raise InfobloxError(msg)
        for field in mapping.fields:
            role = mapping.name, field.name
            if role in roles and roles[role] != field.reference:
                msg = f"Infoblox: {key}: inconsistent field reference roles"
                raise InfobloxError(msg)
            roles[role] = field.reference
            if field.reference:
                peer_type = self._peer_type(mapping, field)
                if field.reference not in names:
                    msg = f"Infoblox: {key}: invalid reference kind or input field"
                    raise InfobloxError(msg)
                if resource == "networkcontainer" and peer_type == "networkcontainer":
                    msg = f"Infoblox: {key}: container parent tree is outside v1"
                    raise InfobloxError(msg)
                if field.reference == mapping.name and field.name in identifiers:
                    msg = f"Infoblox: {key}: self-kind identity reference is cyclic"
                    raise InfobloxError(msg)
                if peer_type and not any(
                    item.name == field.reference and item.mapping == peer_type for item in mappings
                ):
                    msg = f"Infoblox: {key}: reference kind lacks required WAPI type"
                    raise InfobloxError(msg)

    def _records(self, entry: _Entry) -> list[dict[str, Any]]:
        key = entry.resource, tuple(sorted(entry.options.params.items()))
        if key not in self._cache:
            fields = set(entry.fields)
            for entries in self._entries.values():
                for other in entries:
                    if (other.resource, tuple(sorted(other.options.params.items()))) == key:
                        fields.update(other.fields)
            self._cache[key] = self.client.read(entry.resource, fields, entry.options.params, entry.key)
        return self._cache[key]

    @staticmethod
    def _peer_type(mapping: SchemaMappingModel, field: SchemaMappingField) -> str | None:
        if any(transform.field == field.mapping for transform in mapping.transforms or []):
            return None
        return PEER_TYPES.get(field.mapping or "")

    def _reference(self, row: _Row, field: SchemaMappingField) -> str | None:
        peer_type = self._peer_type(row.entry.mapping, field)
        value = get_value(row.raw, str(field.mapping)) if peer_type else row.data.get(field.name)
        if peer_type == "networkcontainer" and value == "/":
            return None
        if value is None or (isinstance(value, str) and not value):
            model = getattr(self, row.entry.mapping.name)
            info = model.model_fields[field.name]
            if field.name not in row.entry.identifiers and not info.is_required():
                return None
            msg = f"Infoblox: {row.entry.key}: missing reference input {field.name}"
            raise InfobloxError(msg)
        if peer_type is None:
            if not isinstance(value, str):
                msg = f"Infoblox: {row.entry.key}: peer unique ID must be a string for {field.name}"
                raise InfobloxError(msg)
            # No source mapping declares a destination-only kind; never infer that from an empty read.
            if not self._entries.get(str(field.reference)):
                return value
            if value not in self._unique_ids.get(str(field.reference), set()):
                msg = f"Infoblox: {row.entry.key}: missing peer for {field.name}"
                raise InfobloxError(msg)
            return value
        if peer_type == "networkview":
            index = str(field.reference), peer_type, str(value), ""
        else:
            view = row.raw.get("network_view")
            if not isinstance(view, str) or not view:
                msg = f"Infoblox: {row.entry.key}: missing network view"
                raise InfobloxError(msg)
            index = str(field.reference), peer_type, view, _cidr(value)
        peers = self._index.get(index, [])
        if len(peers) != 1 or peers[0].model is None:
            reason = "missing" if not peers else "ambiguous"
            msg = f"Infoblox: {row.entry.key}: {reason} peer for {field.name}"
            raise InfobloxError(msg)
        return peers[0].model.get_unique_id()

    def _stage(self, entry: _Entry, model: builtins.type[InfobloxsyncModel]) -> list[_Row]:
        rows = copy.deepcopy(self._records(entry))
        try:
            rows = model.filter_records(records=rows, schema_mapping=entry.mapping)
            transformed = model.transform_records(records=copy.deepcopy(rows), schema_mapping=entry.mapping)
        except (ValueError, TypeError, KeyError, AttributeError):
            msg = f"Infoblox: {entry.key}: filter/transform failed; check mapping dependencies"
            raise InfobloxError(msg) from None
        if not transformed and not entry.options.allow_empty:
            msg = f"Infoblox: {entry.key}: empty entry; set allow_empty true if intentional"
            raise InfobloxError(msg)
        staged: list[_Row] = []
        for raw, obj in zip(rows, transformed, strict=True):
            data: dict[str, Any] = {"local_id": raw["_ref"]}
            for field in entry.mapping.fields:
                if field.static is not None:
                    data[field.name] = field.static
                else:
                    data[field.name] = get_value(obj, field.mapping) if field.mapping else None
            row = _Row(entry, raw, data)
            for field in entry.mapping.fields:
                if field.reference and field.name in entry.identifiers:
                    row.data[field.name] = self._reference(row, field)
            if any(
                row.data.get(name) is None or (isinstance(row.data.get(name), str) and not row.data[name])
                for name in entry.identifiers
            ):
                msg = f"Infoblox: {entry.key}: missing identifier value"
                raise InfobloxError(msg)
            staged.append(row)
        return staged

    @staticmethod
    def _model(model: builtins.type[InfobloxsyncModel], row: _Row) -> DiffSyncModel:
        try:
            return model(**row.data)
        except (ValueError, TypeError):
            msg = f"Infoblox: {row.entry.key}: mapped model validation failed"
            raise InfobloxError(msg) from None

    def _index_rows(self, kind: str, rows: list[_Row]) -> None:
        for row in rows:
            if row.entry.resource == "networkview":
                key = kind, row.entry.resource, str(row.raw["name"]), ""
            elif row.entry.resource in {"network", "networkcontainer"}:
                key = kind, row.entry.resource, str(row.raw["network_view"]), _cidr(row.raw["network"])
            else:
                continue
            self._index[key].append(row)

    def _identify_rows(self, model: builtins.type[InfobloxsyncModel], rows: list[_Row]) -> set[str]:
        identifiers: dict[str, str] = {}
        refs: dict[str, str] = {}
        for row in rows:
            # Validate identifier types before indexing; scalar nonidentity peers resolve later.
            provisional = dict(row.data)
            for field in row.entry.mapping.fields:
                if field.reference and field.name not in row.entry.identifiers:
                    provisional[field.name] = ""
            row.model = self._model(model, _Row(row.entry, row.raw, provisional))
            uid = row.model.get_unique_id()
            ref = str(row.data["local_id"])
            prior = identifiers.get(uid) or refs.get(ref)
            if prior:
                msg = f"Infoblox: duplicate identity from {prior} and {row.entry.key}"
                raise InfobloxError(msg)
            identifiers[uid], refs[ref] = row.entry.key, row.entry.key
        return set(identifiers)

    def model_loader(self, model_name: str, model: builtins.type[InfobloxsyncModel]) -> None:
        """Stage all entries, reject collisions and resolve typed kind-wide peers."""
        if model_name in self._loaded:
            return
        rows: list[_Row] = []
        for entry in self._entries[model_name]:
            rows.extend(self._stage(entry, model))
        identifiers = self._identify_rows(model, rows)
        self._index_rows(model_name, rows)
        self._unique_ids[model_name] = identifiers
        try:
            for row in rows:
                for field in row.entry.mapping.fields:
                    if field.reference and field.name not in row.entry.identifiers:
                        row.data[field.name] = self._reference(row, field)
                row.model = self._model(model, row)
        except InfobloxError:
            self._unique_ids.pop(model_name, None)
            for key in list(self._index):
                if key[0] == model_name:
                    del self._index[key]
            raise
        if all(entry.resource in {"network", "networkcontainer"} for entry in self._entries[model_name]):
            # Publish broader prefixes first; concurrent Infrahub write requests can still create narrower ones first.
            rows.sort(key=lambda row: ipaddress.IPv4Network(_cidr(row.raw["network"])).prefixlen)
        for row in rows:
            if row.model is not None:
                self.add(row.model)
        self._loaded[model_name] = rows
        logger.info("Infoblox kind loaded", kind=model_name, rows=len(rows))


class InfobloxsyncModel(DiffSyncModelMixin, DiffSyncModel):
    """Source-only model; every mutation refuses to report success."""

    @classmethod
    def create(cls, adapter: Adapter, ids: dict[Any, Any], attrs: dict[Any, Any]) -> Any:
        msg = "Infoblox models cannot create records"
        raise NotImplementedError(msg)

    def update(self, attrs: dict[Any, Any]) -> Any:
        msg = "Infoblox models cannot update records"
        raise NotImplementedError(msg)

    def delete(self) -> Any:
        msg = "Infoblox models cannot delete records"
        raise NotImplementedError(msg)
