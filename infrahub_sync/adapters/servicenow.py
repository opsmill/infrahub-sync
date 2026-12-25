"""ServiceNow source adapter: reads any table of the Table API that the schema mapping names."""

from __future__ import annotations

import ipaddress
import re
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, NoReturn

import structlog
from diffsync import Adapter, DiffSyncModel
from jinja2 import TemplateSyntaxError, meta, nodes
from jinja2.nativetypes import NativeEnvironment
from pydantic import ValidationError

from infrahub_sync import FILTERS_OPERATIONS, DiffSyncMixin, DiffSyncModelMixin
from infrahub_sync.adapters.servicenow_client import (
    ServicenowClient,
    ServicenowError,
    ServicenowLink,
    ServicenowResource,
    TableRead,
    is_field_name,
    table_name,
)
from infrahub_sync.adapters.utils import get_value

if TYPE_CHECKING:
    import builtins
    from collections.abc import Iterable, Iterator

    from infrahub_sync import SchemaMappingModel, SyncAdapter, SyncConfig

logger = structlog.get_logger(__name__)

DISPLAY_SUFFIX = ".display_value"
SHOWN_PROBLEMS = 20
# Key of a record that holds the fields ServiceNow left out, because the account cannot read them.
UNREADABLE = "__unreadable"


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


def _template_paths(expression: str, environment: NativeEnvironment) -> set[str]:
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
    """A record read from ServiceNow. The adapter is a source only, so every write is refused."""

    @classmethod
    def _add_custom_filters(cls, native_env: Any, item: dict[str, Any]) -> None:  # noqa: ARG003  # pylint: disable=unused-argument
        native_env.filters["ip_interface"] = ip_interface
        native_env.filters["ip_network"] = ip_network
        native_env.filters["utc_datetime"] = utc_datetime

    @classmethod
    def create(cls, adapter: Adapter, ids: dict[Any, Any], attrs: dict[Any, Any]) -> NoReturn:  # noqa: ARG003
        """Refuse to create a record."""
        cls._refuse_write()

    def update(self, attrs: dict[Any, Any]) -> NoReturn:  # noqa: ARG002
        """Refuse to update a record."""
        self._refuse_write()

    def delete(self) -> NoReturn:
        """Refuse to delete a record."""
        self._refuse_write()

    @staticmethod
    def _refuse_write() -> NoReturn:
        msg = "ServiceNow: this adapter can only be used as a source"
        raise NotImplementedError(msg)


class ServicenowAdapter(DiffSyncMixin, Adapter):
    """Load the tables of the schema mapping from one ServiceNow instance."""

    type = "Servicenow"

    def __init__(self, target: str, adapter: SyncAdapter, config: SyncConfig, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if target != "source":
            msg = "ServiceNow: this adapter can only be used as a source"
            raise ValueError(msg)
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
        # The kinds that dropped a reference to a sys_id, to tell when the record is loaded later.
        self._dropped: dict[str, list[str]] = defaultdict(list)
        self._check_order()
        environment = NativeEnvironment()
        ServicenowModel._add_custom_filters(environment, {})
        for element in config.schema_mapping:
            self._plan_reads(element, environment)
        self._check_references()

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
