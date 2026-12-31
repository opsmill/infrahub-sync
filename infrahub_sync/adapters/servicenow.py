"""ServiceNow adapter: reads and writes any table that the schema mapping names."""

from __future__ import annotations

import ipaddress
import re
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

import structlog
from diffsync import Adapter, DiffSyncModel
from diffsync.enum import DiffSyncFlags
from jinja2 import Environment, TemplateSyntaxError, meta, nodes
from jinja2.nativetypes import NativeEnvironment
from pydantic import ValidationError

from infrahub_sync import FILTERS_OPERATIONS, DiffSyncMixin, DiffSyncModelMixin
from infrahub_sync.adapters.servicenow_client import (
    DESTINATION_OPTIONS,
    UNREADABLE,
    ServicenowClient,
    ServicenowError,
    ServicenowLink,
    ServicenowResource,
    TableRead,
    is_field_name,
    table_name,
)
from infrahub_sync.adapters.servicenow_destination import (
    KindPlan,
    PeerRef,
    ServicenowDestination,
    column_environment,
    infrahub_id,
    plan_kind,
)
from infrahub_sync.adapters.servicenow_writer import RELATIONS
from infrahub_sync.adapters.utils import get_value

if TYPE_CHECKING:
    import builtins
    from collections.abc import Callable, Iterable, Iterator

    from diffsync.diff import Diff
    from typing_extensions import Self

    from infrahub_sync import SchemaMappingModel, SyncAdapter, SyncConfig

logger = structlog.get_logger(__name__)

DISPLAY_SUFFIX = ".display_value"
SHOWN_PROBLEMS = 20


class FieldValue(str):  # noqa: FURB189, SLOT000  # filters and Jinja need a real string that carries attributes
    """A ServiceNow value that has more to it: the fields of the record it refers to, or its label.

    The value itself is a string, the `sys_id` for a reference, so filters and transforms compare
    it as one. The dotted fields that the mapping reads are its attributes: `location.name`.
    """


class _RecordProblemError(ValueError):
    """A record that cannot become a model."""


class _UnresolvedReferenceError(_RecordProblemError):
    """A record that refers to a record the sync did not load."""

    def __init__(self, message: str, values: list[str]) -> None:
        super().__init__(message)
        self.values = values


def ip_interface(value: Any, netmask: Any = None) -> str:
    """Return an IP address with its prefix length: `{{ ip_address | ip_interface(netmask) }}`."""
    return _with_prefix(value, netmask, network=False)


def ip_network(value: Any, netmask: Any = None) -> str:
    """Return an IP network with its prefix length: `{{ subnet | ip_network(netmask) }}`."""
    return _with_prefix(value, netmask, network=True)


def _with_prefix(value: Any, netmask: Any, *, network: bool) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    mask = str(netmask or "").strip().lstrip("/")
    if ":" in mask:
        bits = f"{int(ipaddress.IPv6Address(mask)):0128b}"
        if "01" in bits:
            msg = f"'{mask}' is not a netmask"
            raise ValueError(msg)
        mask = str(bits.count("1"))
    if mask and "/" not in text:
        text = f"{text}/{mask}"
    return str(ipaddress.ip_network(text, strict=False) if network else ipaddress.ip_interface(text))


def utc_datetime(value: Any) -> str:
    """Return a ServiceNow date and time, which is in UTC, in the form that Infrahub stores."""
    text = str(value or "").strip()
    if not text:
        return ""
    when = datetime.fromisoformat(re.sub(r"Z$", "+00:00", text))
    when = when.astimezone(timezone.utc) if when.tzinfo else when
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def _split_display(path: str) -> tuple[str, bool]:
    """Return the field that a mapping names, and whether it asks for the label of the value."""
    if path.endswith(DISPLAY_SUFFIX):
        return path[: -len(DISPLAY_SUFFIX)], True
    return path, False


def _constant_key(node: nodes.Getitem) -> str | None:
    """Return the name in `contact["email"]`, which Jinja reads like `contact.email`."""
    return node.arg.value if isinstance(node.arg, nodes.Const) and isinstance(node.arg.value, str) else None


def _template_paths(expression: str, environment: Environment) -> set[str]:
    """Return the fields that a transform reads, dotted ones included."""
    tree = environment.parse(expression)
    names = meta.find_undeclared_variables(tree)
    called = {id(call.node) for call in tree.find_all(nodes.Call)}
    inner: set[int] = set()
    paths: set[str] = set()
    # `find_all` returns a node before the nodes inside it, so the longest path comes first.
    for node in tree.find_all((nodes.Getattr, nodes.Getitem, nodes.Name)):
        if id(node) in inner:
            continue
        parts: list[str] = []
        current: nodes.Node = node
        while isinstance(current, (nodes.Getattr, nodes.Getitem)):
            attribute = current.attr if isinstance(current, nodes.Getattr) else _constant_key(current)
            if attribute is None:  # `name[0]` reads a part of the value, not a field
                break
            if id(current) not in called:  # `name.split(".")` calls a method of the field `name`
                parts.append(attribute)
            inner.add(id(current.node))
            current = current.node
        if isinstance(current, nodes.Name) and current.name in names:
            paths.add(".".join([current.name, *reversed(parts)]))
    return paths


class ServicenowModel(DiffSyncModelMixin, DiffSyncModel):
    """A record of ServiceNow. A write is queued in the adapter, which sends many records at once."""

    @classmethod
    def _add_custom_filters(cls, native_env: Any, item: dict[str, Any]) -> None:  # noqa: ARG003  # pylint: disable=unused-argument
        native_env.filters["ip_interface"] = ip_interface
        native_env.filters["ip_network"] = ip_network
        native_env.filters["utc_datetime"] = utc_datetime

    @classmethod
    def create(cls, adapter: Adapter, ids: dict[Any, Any], attrs: dict[Any, Any]) -> Self | None:
        """Queue the creation of a record."""
        _destination(adapter).queue(cls.get_type(), cls.create_unique_id(**ids))
        # A diff can also name fields of the table, which are no attributes of the kind.
        return super().create(adapter=adapter, ids=ids, attrs=attrs)

    def update(self, attrs: dict[Any, Any]) -> Self | None:
        """Queue the update of a record."""
        _destination(self.adapter).queue(self.get_type(), self.get_unique_id())
        return super().update({name: value for name, value in attrs.items() if name in self._attributes})

    def delete(self) -> Self | None:
        """Queue what the config says to do with a record whose node is gone."""
        _destination(self.adapter).queue_removal(self.get_type(), str(self.local_id))
        return super().delete()


def _destination(adapter: Adapter | None) -> ServicenowDestination:
    destination = getattr(adapter, "destination", None)
    if destination is None:
        msg = "ServiceNow: the adapter is the source of this sync, so it does not write"
        raise NotImplementedError(msg)
    return destination


class ServicenowAdapter(DiffSyncMixin, Adapter):
    """Read the tables of the schema mapping from one ServiceNow instance, and write to them as a destination."""

    type = "Servicenow"

    def __init__(self, target: str, adapter: SyncAdapter, config: SyncConfig, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.target = target
        self.config = config
        self.client = ServicenowClient(adapter.settings or {})
        self.kinds = {element.name for element in config.schema_mapping}
        unknown = sorted(self.client.options.resources.keys() - self.kinds)
        if unknown:
            msg = f"ServiceNow: settings.resources names no schema mapping: {', '.join(unknown)}"
            raise ValueError(msg)
        self._reads: dict[tuple[str, str], TableRead] = {}
        self._rows: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self._link_values: dict[tuple[str, str, str, str], dict[str, list[str]]] = {}
        # For each loaded kind, the DiffSync unique id of each record by its sys_id.
        self._loaded: dict[str, dict[str, str]] = {}
        # For each schema mapping, the fields that it cannot do without.
        self._needed: dict[int, set[str]] = {}
        # For each kind of a destination, the unique ids that a diff can name.
        self._known: dict[str, set[str]] = {}
        # The kinds of a destination whose rows are read, and those that a diff compared.
        self._rows_read: set[str] = set()
        self._compared: set[str] | None = None
        # The kinds that dropped a reference to a sys_id, to tell when the record is loaded later.
        self._dropped: dict[str, list[str]] = defaultdict(list)
        self._check_order()
        self.destination: ServicenowDestination | None = None
        if target == "destination":
            self._plan_writes()
            return
        self._refuse_destination_options()
        environment = NativeEnvironment()
        ServicenowModel._add_custom_filters(environment, {})
        for element in config.schema_mapping:
            self._plan_reads(element, environment)
        self._check_references()

    def _refuse_destination_options(self) -> None:
        for name, options in self.client.options.resources.items():
            used = sorted(DESTINATION_OPTIONS & options.model_fields_set)
            used += [f"links.{link}" for link, option in options.links.items() if option.remove or option.set]
            if used:
                msg = f"ServiceNow: {name}: {', '.join(used)} can only be used when ServiceNow is the destination"
                raise ValueError(msg)

    def _plan_writes(self) -> None:
        """Check the schema mappings of a destination, and collect the fields to read."""
        environment = column_environment()
        plans = {}
        for element in self.config.schema_mapping:
            if element.name in plans:
                msg = f"ServiceNow: {element.name} has two schema mappings, and a destination can only use one"
                raise ValueError(msg)
            if element.filters and self._options(element.name).unmatched.action != "keep":
                msg = (
                    f"ServiceNow: {element.name}: `unmatched` cannot be used with `filters`, because a node that a"
                    " filter leaves out would count as deleted"
                )
                raise ValueError(msg)
            plan = plans[element.name] = plan_kind(element, self._options(element.name), environment, _template_paths)
            read = self._read_for(plan.table, plan.options.query)
            read.required.update(column.name for column in plan.columns)
            read.required.update(plan.options.unmatched.set)
            if plan.options.id_field:
                read.required.add(plan.options.id_field)
            for link in plan.links:
                self._read_for(link.option.table, link.option.query).required.update(
                    (link.option.match, link.option.value, *link.option.set)
                )
        self._check_references()
        order = self.config.compute_order()
        self.destination = ServicenowDestination(self.client, {kind: plans[kind] for kind in order if kind in plans})

    def _load_destination(self, destination: ServicenowDestination, model_name: str) -> None:
        """Read the rows of one kind. `diff_from` matches them with the nodes of the source."""
        plan = destination.plans.get(model_name)
        if plan is None:
            msg = f"ServiceNow: {model_name}: no schema mapping loads this kind"
            raise ValueError(msg)
        api = plan.options.api
        plan.ire = api == "ire" or (api == "auto" and self.client.is_cmdb_table(plan.table))
        if plan.ire and not self.client.options.discovery_source:
            msg = (
                f"ServiceNow: {model_name}: set `discovery_source` in the destination settings to a value of the choice"
                " list cmdb_ci.discovery_source, or `api: table` for this schema mapping"
            )
            raise ValueError(msg)
        plan.rows = {row["sys_id"]: row for row in self._records(plan.table, plan.options.query)}
        names = {column.name for column in plan.identity} | {plan.options.id_field}
        self._refuse_unreadable(plan.table, plan.rows.values(), names)
        self._rows_read.add(model_name)
        for link in plan.links:
            rows: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
            linked = self._records(link.option.table, link.option.query)
            self._refuse_unreadable(link.option.table, linked, {link.option.match, link.option.value, *link.option.set})
            for row in linked:
                if any(str(row[name]) != value for name, value in link.option.set.items()):
                    continue  # another kind of link between the same records
                rows[row[link.option.match]][row[link.option.value]].append(row["sys_id"])
            plan.link_rows[link.name] = rows
        self._load_owners(destination, plan)
        self._load_outside(plan)

    def _load_owners(self, destination: ServicenowDestination, plan: KindPlan) -> None:
        """Read the CI relationships that give the CIs of a kind their owner."""
        owner = plan.options.owner
        if owner is None or not plan.ire:
            return
        owned = "child" if owner.side == "parent" else "parent"
        if plan.options.query:
            # The class can hold many more CIs than the query selects.
            rows = destination.writer.relations_of(plan.rows, owned, owner.relation)
        else:
            query = f"type.name={owner.relation}^{owned}.sys_class_nameINSTANCEOF{plan.table}"
            rows = self.client.read(TableRead(table=RELATIONS, query=query, required={"parent", "child"}))
        owners: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
        for row in rows:
            owners[str(row.get(owned) or "")][str(row.get(owner.side) or "")].append(row["sys_id"])
        plan.owner_rows = owners

    def _load_outside(self, plan: KindPlan) -> None:
        """Find the records of this sync that `query` leaves out by now, so the sync does not create them again."""
        id_field = plan.options.id_field
        if not id_field or not plan.options.query:
            return
        prefix = infrahub_id(plan.kind, "", self.client.options.infrahub_name)
        read = TableRead(table=plan.table, query=f"{id_field}STARTSWITH{prefix}", required={id_field})
        plan.outside = {
            str(row.get(id_field)): row["sys_id"] for row in self.client.read(read) if row["sys_id"] not in plan.rows
        }

    @staticmethod
    def _refuse_unreadable(table: str, rows: Iterable[dict[str, Any]], names: set[str | None]) -> None:
        """Raise when the account cannot read a field that finds records, or the sync would create them again."""
        for row in rows:
            if hidden := row.get(UNREADABLE, set()) & names:
                msg = (
                    f"ServiceNow: {table}: the account cannot read {', '.join(sorted(hidden))} of the record"
                    f" {row['sys_id']}, so the sync cannot tell which records exist"
                )
                raise ServicenowError(msg)

    def diff_from(
        self,
        source: Adapter,
        diff_class: builtins.type[Diff] | None = None,
        flags: DiffSyncFlags = DiffSyncFlags.NONE,
        callback: Callable[[str, int, int], None] | None = None,
    ) -> Diff:
        """Compare the source with ServiceNow, in the form that ServiceNow stores."""
        arguments: dict[str, Any] = {"flags": flags, "callback": callback}
        if diff_class is not None:
            arguments["diff_class"] = diff_class
        destination = self.destination
        if destination is None:
            return super().diff_from(source, **arguments)
        kinds = [kind for kind in destination.plans if kind in self.top_level]
        if self._compared is None or self._compared.intersection(kinds):
            # `--parallel` compares and writes some kinds at a time. Prepare all of them at the first
            # diff, so a problem in the last kind is found before the first write.
            destination.prepare(source, [kind for kind in destination.plans if kind in self._rows_read])
            self._compared = set()
        self._compared.update(kinds)
        for kind in kinds:
            self._show_matched(destination, source, kind)
        if any(destination.gone[kind] for kind in kinds):
            # `unmatched` in the config asks for these records, which the default flag leaves out.
            arguments["flags"] = flags & ~DiffSyncFlags.SKIP_UNMATCHED_DST
        diff = super().diff_from(source, **arguments)
        for kind in kinds:
            elements = diff.children.get(kind, {})
            for name in [name for name in elements if name not in self._known[kind]]:
                del elements[name]  # a node that `unresolved_references: skip` leaves out
            for name, element in elements.items():
                change = destination.changes.get(PeerRef(kind, name))
                if (
                    change is None
                    or change.sys_id is None
                    or element.source_attrs is None
                    or element.dest_attrs is None
                ):
                    continue
                for attribute, (old, new) in destination.differences(change).items():
                    element.dest_attrs[attribute] = old
                    element.source_attrs[attribute] = new if new != old else f"{new} (another form of the same value)"
        if destination.unfinished and not diff.has_diffs():
            self._finish(destination)  # nothing calls `sync_from` for the last kinds when they have no difference
        return diff

    def _show_matched(self, destination: ServicenowDestination, source: Adapter, kind: str) -> None:
        """Fill the store with the records that the diff compares: one for each node that has a record."""
        for item in list(self.get_all(kind)):
            self.remove(item)
        model = getattr(self, kind)
        known = self._known[kind] = set()
        for node in source.get_all(kind):
            change = destination.changes.get(PeerRef(kind, node.get_unique_id()))
            if change is None:
                continue
            known.add(node.get_unique_id())
            if change.sys_id:
                # `diff_from` adds the differences to the diff, so the record starts as equal.
                self.add(model.model_construct(**node.get_identifiers(), **node.get_attrs(), local_id=change.sys_id))
        for sys_id in destination.gone[kind]:
            row = destination.plans[kind].rows[sys_id]
            identity = destination.plans[kind].identity
            names = dict.fromkeys(model._identifiers, "")
            names.update({column.attributes[0]: str(row.get(column.name) or "") for column in identity})
            names[model._identifiers[0]] += f" ({sys_id})"
            item = model.model_construct(**names, local_id=sys_id)
            known.add(item.get_unique_id())
            self.add(item)

    def sync_from(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        source: Adapter,
        diff_class: builtins.type[Diff] | None = None,
        flags: DiffSyncFlags = DiffSyncFlags.NONE,
        callback: Callable[[str, int, int], None] | None = None,
        diff: Diff | None = None,
    ) -> Diff:
        """Write the differences. The error at the end lists the records that ServiceNow did not store."""
        diff = diff or self.diff_from(source, diff_class=diff_class, flags=flags, callback=callback)
        diff = super().sync_from(source, flags=flags, callback=callback, diff=diff)
        if self.destination is not None:
            self.destination.flush()
            self._finish(self.destination)
        return diff

    def _finish(self, destination: ServicenowDestination) -> None:
        """Remove records and report the failures, after the last of the kinds that `--parallel` writes in turn."""
        if self._compared is not None and self._compared >= self._rows_read:
            destination.finish()

    def _options(self, name: str) -> ServicenowResource:
        options = self.client.options.resources.get(name) or ServicenowResource()
        if options.unresolved_references is None:
            options = options.model_copy(update={"unresolved_references": self.client.options.unresolved_references})
        return options

    def _check_order(self) -> None:
        """Raise when `order` leaves a mapped kind out, because the run would not load it."""
        order = self.config.order
        if not order:
            return
        problems = {
            "does not name": sorted(self.kinds - set(order)),
            "names a kind that no schema mapping loads:": sorted(set(order) - self.kinds),
            "names more than once": sorted({kind for kind in order if order.count(kind) > 1}),
        }
        for problem, kinds in problems.items():
            if kinds:
                msg = f"ServiceNow: `order` {problem} {', '.join(kinds)}"
                raise ValueError(msg)

    def _check_references(self) -> None:
        """Raise when the peers of a reference cannot be loaded before the records that use them."""
        references = [
            (element.name, field.name, field.reference)
            for element in self.config.schema_mapping
            for field in element.fields
            if field.reference and field.reference != element.name
        ]
        for kind, name, reference in references:
            if reference not in self.kinds and not self.config.order:
                msg = (
                    f"ServiceNow: {kind}.{name} refers to {reference}, which no schema mapping loads. When it is a"
                    " generic, set `order` in the config, with the kinds that implement the generic first"
                )
                raise ValueError(msg)
        order = self.config.compute_order()
        for kind, name, reference in references:
            if reference in self.kinds and order.index(reference) > order.index(kind):
                msg = (
                    f"ServiceNow: {kind}.{name} refers to {reference}, which loads later. Move {reference} before"
                    f" {kind} in `order`. When the two kinds refer to each other, leave one of the references out"
                )
                raise ValueError(msg)

    def _plan_reads(self, element: SchemaMappingModel, environment: NativeEnvironment) -> None:
        """Collect the fields to select, so a table and query that several mappings use is read once."""
        if not element.mapping:
            msg = f"ServiceNow: {element.name}: `mapping` must name a table"
            raise ValueError(msg)
        options = self._options(element.name)
        read = self._read_for(element.mapping, options.query)
        for link in options.links.values():
            self._read_for(link.table, link.query).required.update((link.match, link.value))

        required: list[str] = []
        for item in element.filters or []:
            if item.operation not in FILTERS_OPERATIONS:
                msg = f"ServiceNow: {element.name}: '{item.operation}' is not a filter operation"
                raise ValueError(msg)
            required.append(item.field)
        produced: set[str] = set()
        for transform in element.transforms or []:
            if transform.field == "sys_id" or "." in transform.field:
                msg = (
                    f"ServiceNow: {element.name}: a transform cannot set '{transform.field}'. Set a new name, and use"
                    " it as the `mapping` of the field"
                )
                raise ValueError(msg)
            try:
                paths = _template_paths(transform.expression, environment)
            except TemplateSyntaxError as exc:
                msg = f"ServiceNow: {element.name}: the transform of '{transform.field}' is not valid: {exc}"
                raise ValueError(msg) from None
            required.extend(path for path in paths if path.split(".")[0] not in produced)
            produced.add(transform.field)
        required.extend(
            field.mapping
            for field in element.fields
            if field.static is None and field.mapping and field.mapping.split(".")[0] not in produced
        )
        read.optional.update(name for name in produced - options.links.keys() if is_field_name(name))
        needed = self._needed[id(element)] = set()
        for path in required:
            name, display = _split_display(path)
            if name in options.links:
                continue
            if not is_field_name(name):
                msg = f"ServiceNow: {element.name}: '{path}' is not a ServiceNow field name"
                raise ValueError(msg)
            needed.add(name)
            read.required.add(name)
            read.display_values |= display

    def _read_for(self, table: str, query: str) -> TableRead:
        return self._reads.setdefault((table, query), TableRead(table=table_name(table), query=query))

    def _records(self, table: str, query: str) -> list[dict[str, Any]]:
        """Return the rows of a table for one query. The first call reads them."""
        key = (table, query)
        if key not in self._rows:
            request = self._reads[key]
            selected = request.selected()
            self._rows[key] = [self._record(row, request, selected) for row in self.client.read(request)]
        return self._rows[key]

    @staticmethod
    def _record(row: dict[str, Any], request: TableRead, selected: list[str]) -> dict[str, Any]:
        """Turn a row into a record whose dotted fields are attributes of the reference they start from."""
        values: dict[str, str] = {}
        labels: dict[str, str] = {}
        unreadable: set[str] = set()
        parents = {name.rsplit(".", 1)[0] for name in selected if "." in name}
        for name in selected:
            if name not in row:
                if name in request.optional and name not in request.required | parents:
                    continue  # the target of a transform, which is not a field of the table
                unreadable.add(name)
            raw = row.get(name)
            if isinstance(raw, dict):
                values[name] = str(raw.get("value") or "")
                labels[name] = str(raw.get("display_value") or "")
            else:
                values[name] = "" if raw is None else str(raw)
        record: dict[str, Any] = {}
        built: dict[str, FieldValue] = {}
        # A name sorts after the reference it starts from, so the parent of a dotted name exists.
        for name in sorted(values, key=lambda item: item.count(".")):
            value: str = values[name]
            if name in parents or name in labels:
                value = built[name] = FieldValue(value)
                if name in labels:
                    vars(value)["display_value"] = labels[name]
            if "." in name:
                parent, attribute = name.rsplit(".", 1)
                vars(built[parent])[attribute] = value
            else:
                record[name] = value
        if unreadable:
            record[UNREADABLE] = unreadable
        return record

    def _linked(self, link: ServicenowLink) -> dict[str, list[str]]:
        """Return the values of a link table, grouped by the record that they belong to."""
        key = (link.table, link.query, link.match, link.value)
        if key not in self._link_values:
            groups: dict[str, dict[str, None]] = defaultdict(dict)
            for row in self._records(link.table, link.query):
                if hidden := row.get(UNREADABLE, set()) & {link.match, link.value}:
                    msg = f"ServiceNow: {link.table}: the account cannot read {', '.join(sorted(hidden))} of a row"
                    raise ServicenowError(msg)
                match, value = get_value(row, link.match), get_value(row, link.value)
                if match and value:
                    groups[match][value] = None
            self._link_values[key] = {match: list(values) for match, values in groups.items()}
        return self._link_values[key]

    def model_loader(self, model_name: str, model: builtins.type[ServicenowModel]) -> None:
        """Load every schema mapping of one kind."""
        if self.destination is not None:
            self._load_destination(self.destination, model_name)
            return
        elements = [element for element in self.config.schema_mapping if element.name == model_name]
        if not elements:
            msg = f"ServiceNow: {model_name}: no schema mapping loads this kind"
            raise ValueError(msg)
        self._loaded.setdefault(model_name, {})
        for element in elements:
            self._load_element(element, model)

    def _load_element(self, element: SchemaMappingModel, model: builtins.type[ServicenowModel]) -> None:
        options = self._options(element.name)
        rows = self._records(str(element.mapping), options.query)
        # Copies, because a transform changes the record and another mapping can use the same rows.
        records = [dict(row) for row in rows]
        for name, link in options.links.items():
            linked = self._linked(link)
            for record in records:
                record[name] = list(linked.get(record["sys_id"], ()))

        problems: list[str] = []
        unresolved = 0
        loaded = self._loaded[element.name]
        unique_ids = {unique_id: sys_id for sys_id, unique_id in loaded.items()}
        ready = list(self._transformed(records, element, model, problems))
        for record in self._parents_first(ready, element):
            sys_id = str(record["sys_id"])
            try:
                data, missing = self._model_data(record, element, model, options)
                unresolved += missing
                item = self._build(data, model)
                unique_id = item.get_unique_id()
                self._check_unique(sys_id, unique_id, loaded, unique_ids)
            except _UnresolvedReferenceError as exc:
                if options.unresolved_references == "skip":
                    unresolved += 1
                    self._remember_dropped(element.name, exc.values)
                    logger.debug("ServiceNow record skipped", model=element.name, sys_id=sys_id, reason=str(exc))
                else:
                    problems.append(f"{sys_id}: {exc}")
                continue
            except _RecordProblemError as exc:
                problems.append(f"{sys_id}: {exc}")
                continue
            self.add(item)
            loaded[sys_id] = unique_id
            unique_ids[unique_id] = sys_id
        if unresolved:
            logger.warning(
                "ServiceNow records refer to records that the sync did not load",
                model=element.name,
                references=unresolved,
                action=options.unresolved_references,
            )
        self._report_loaded_later(element.name)
        self._report(element, options, problems)
        logger.info("ServiceNow records loaded", model=element.name, table=element.mapping, read=len(rows))

    def _remember_dropped(self, kind: str, values: Iterable[str]) -> None:
        for value in values:
            self._dropped[value].append(kind)

    def _report_loaded_later(self, kind: str) -> None:
        """Warn when a record that a reference needed is loaded after the record that refers to it."""
        counts: dict[str, int] = defaultdict(int)
        for sys_id in self._loaded[kind].keys() & self._dropped.keys():
            for referrer in self._dropped.pop(sys_id):
                counts[referrer] += 1
        for referrer, count in counts.items():
            logger.warning(
                "ServiceNow references are lost, because the record they refer to is loaded later."
                " Records of one kind that refer to each other in a loop cannot all be linked",
                model=referrer,
                refers_to=kind,
                references=count,
                solution=f"put {kind} before {referrer} in `order`" if kind != referrer else "break the loop",
            )

    @staticmethod
    def _check_unique(sys_id: str, unique_id: str, loaded: dict[str, str], unique_ids: dict[str, str]) -> None:
        if sys_id in loaded:
            msg = "another schema mapping of this kind already loaded this record"
            raise _RecordProblemError(msg)
        if unique_id in unique_ids:
            msg = f"the identifiers '{unique_id}' are also those of the record {unique_ids[unique_id]}"
            raise _RecordProblemError(msg)

    def _transformed(
        self,
        records: list[dict[str, Any]],
        element: SchemaMappingModel,
        model: builtins.type[ServicenowModel],
        problems: list[str],
    ) -> Iterator[dict[str, Any]]:
        """Filter and transform each record on its own, so one bad value does not hide the others."""
        for record in records:
            sys_id = record["sys_id"]
            if hidden := record.pop(UNREADABLE, set()) & self._needed[id(element)]:
                problems.append(f"{sys_id}: the account cannot read {', '.join(sorted(hidden))} of this record")
                continue
            try:
                if not model.filter_records(records=[record], schema_mapping=element):
                    continue
                model.transform_records(records=[record], schema_mapping=element)
            except ValueError as exc:
                problems.append(f"{sys_id}: {exc}")
                continue
            record["sys_id"] = sys_id
            yield record

    def _parents_first(self, records: list[dict[str, Any]], element: SchemaMappingModel) -> list[dict[str, Any]]:
        """Order the records of a kind that refers to itself, such as a location and its parent.

        Infrahub creates the nodes in the order in which the adapter loads them, and a node can only
        refer to a node that exists. A generic can stand for the kind itself, so its references
        count too. In a loop, one record comes before a record that it refers to.
        """
        paths = [
            field.mapping
            for field in element.fields
            if field.mapping
            and field.reference
            and (field.reference == element.name or field.reference not in self.kinds)
        ]
        if not paths:
            return records
        by_id = {record["sys_id"]: record for record in records}
        children: dict[str, list[str]] = defaultdict(list)
        waiting: dict[str, set[str]] = {}
        for sys_id, record in by_id.items():
            parents = {value for path in paths for value in _reference_values(get_value(record, path))}
            waiting[sys_id] = (parents & by_id.keys()) - {sys_id}
            for parent in waiting[sys_id]:
                children[parent].append(sys_id)
        queue = deque(sys_id for sys_id, parents in waiting.items() if not parents)
        ordered: list[dict[str, Any]] = []
        while waiting:
            if not queue:
                # Every record left waits for another one: walk up to a record of the loop.
                current = next(iter(waiting))
                walked: set[str] = set()
                while current not in walked:
                    walked.add(current)
                    current = min(waiting[current])
                queue.append(current)
            sys_id = queue.popleft()
            del waiting[sys_id]
            ordered.append(by_id[sys_id])
            for child in children[sys_id]:
                if child in waiting:
                    waiting[child].discard(sys_id)
                    if not waiting[child]:
                        queue.append(child)
        return ordered

    def _model_data(
        self,
        record: dict[str, Any],
        element: SchemaMappingModel,
        model: builtins.type[ServicenowModel],
        options: ServicenowResource,
    ) -> tuple[dict[str, Any], int]:
        """Return the fields of a model, and how many references were dropped."""
        data: dict[str, Any] = {"local_id": str(record["sys_id"])}
        dropped = 0
        for field in element.fields:
            if field.static is not None:
                data[field.name] = field.static
                continue
            if not field.mapping:
                continue
            value = get_value(record, field.mapping)
            many = model.is_list(name=field.name)
            if field.reference:
                peers, missing = self._peers(_reference_values(value), field.reference)
                if missing and options.unresolved_references != "drop":
                    msg = f"{field.name}: {field.reference} {', '.join(missing[:3])} is not loaded"
                    raise _UnresolvedReferenceError(msg, missing)
                self._remember_dropped(element.name, missing)
                dropped += len(missing)
                if many:
                    data[field.name] = sorted(set(peers))
                elif len(peers) > 1:
                    msg = f"{field.name}: {len(peers)} values for a relationship that holds one"
                    raise _RecordProblemError(msg)
                elif peers:
                    data[field.name] = peers[0]
            elif many:
                data[field.name] = _reference_values(value)
            elif not _is_blank(value):
                data[field.name] = str(value) if isinstance(value, FieldValue) else value
        return data, dropped

    def _peers(self, values: list[str], reference: str) -> tuple[list[str], list[str]]:
        """Return the unique ids of the records that `values` names, and the values with no record.

        A reference that names no schema mapping is a generic: the record is searched in every kind.
        """
        kinds = [reference] if reference in self.kinds else list(self._loaded)
        peers: list[str] = []
        missing: list[str] = []
        for value in values:
            found = {self._loaded[kind][value] for kind in kinds if value in self._loaded.get(kind, ())}
            if len(found) > 1:
                msg = f"{reference} {value} is loaded by several kinds with different identifiers"
                raise _RecordProblemError(msg)
            if found:
                peers.extend(found)
            else:
                missing.append(value)
        return peers, missing

    @staticmethod
    def _build(data: dict[str, Any], model: builtins.type[ServicenowModel]) -> ServicenowModel:
        for name in model._identifiers:
            if _is_blank(data.get(name)):
                msg = f"the identifier '{name}' has no value"
                raise _RecordProblemError(msg)
        try:
            return model(**data)
        except ValidationError as exc:
            msg = "; ".join(
                f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                for error in exc.errors(include_url=False)
            )
            raise _RecordProblemError(msg) from None

    @staticmethod
    def _report(element: SchemaMappingModel, options: ServicenowResource, problems: list[str]) -> None:
        """Raise one error that lists the records that cannot be loaded, or log it when they are skipped."""
        if not problems:
            return
        shown = "\n".join(f"  {problem}" for problem in problems[:SHOWN_PROBLEMS])
        more = f"\n  and {len(problems) - SHOWN_PROBLEMS} more" if len(problems) > SHOWN_PROBLEMS else ""
        summary = f"ServiceNow: {element.name}: {len(problems)} records of {element.mapping} cannot be loaded"
        if options.skip_invalid_records:
            for problem in problems:
                logger.debug("ServiceNow record skipped", model=element.name, reason=problem)
            logger.warning(
                "ServiceNow records cannot be loaded and are skipped",
                model=element.name,
                table=element.mapping,
                skipped=len(problems),
                problems=problems[:SHOWN_PROBLEMS],
            )
            return
        msg = (
            f"{summary}:\n{shown}{more}\nCorrect the records in ServiceNow, leave them out with `query` or `filters`,"
            f" or set unresolved_references or skip_invalid_records under settings.resources.{element.name}"
        )
        raise ServicenowError(msg)


def _is_blank(value: Any) -> bool:
    """Return whether a value is empty in ServiceNow. 0 and False, which a transform can return, are not."""
    return value is None or (isinstance(value, str) and not value.strip())


def _reference_values(value: Any) -> list[str]:
    """Return the sys_ids of a reference, of a list field ("id1,id2") or of a link."""
    if value is None:
        return []
    items: Iterable[Any] = value if isinstance(value, (list, tuple, set)) else str(value).split(",")
    return [text for item in items if (text := str(item).strip())]
