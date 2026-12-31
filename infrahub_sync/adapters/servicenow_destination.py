"""The destination side of the ServiceNow adapter: what to compare, what to write, and in which order.

ServiceNow stores every value as text. So the nodes of the source are turned into the fields that
ServiceNow would store, and those are compared with the rows of the table. Nothing is compared after
a conversion back to an Infrahub value, which can lose a part of it, such as a prefix length.
"""

from __future__ import annotations

import ipaddress
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, NoReturn

import structlog
from jinja2 import Environment, StrictUndefined, TemplateError

from infrahub_sync.adapters.servicenow_client import (
    UNREADABLE,
    ServicenowClient,
    ServicenowError,
    ServicenowLink,
    ServicenowResource,
    TableRead,
    is_column,
    stored_text,
)
from infrahub_sync.adapters.servicenow_writer import (
    CLASS_FIELD,
    CREATED,
    UPDATED,
    RecordWrite,
    RowRequest,
    ServicenowWriter,
    chunks,
    same_text,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

    from diffsync import Adapter, DiffSyncModel
    from jinja2 import Template

    from infrahub_sync import SchemaMappingModel

logger = structlog.get_logger(__name__)

SHOWN_PROBLEMS = 20
RELATIONS = "cmdb_rel_ci"
MOVED_ROWS = 100  # the CIs in one query for their former owners, so the address of the request stays short enough
INFRAHUB_ID = "infrahub:"  # what every value of `id_field` starts with


def _local_id(node: DiffSyncModel) -> str:
    return str(getattr(node, "local_id", None) or "")


def infrahub_id(kind: str, node_id: str) -> str:
    """Return what `id_field` holds.

    The prefix tells it from the value of another integration in the same field, and the kind from
    the records of other kinds in the same table.
    """
    return f"{INFRAHUB_ID}{kind}:{node_id}"


class ServicenowWriteError(ServicenowError):
    """Some records could not be written. The others were."""


@dataclass(frozen=True)
class PeerRef:
    """A peer of a node, by its kind and its DiffSync unique id."""

    kind: str
    unique_id: str


Cell = str | list[PeerRef]  # a text, or the peers whose sys_ids the field holds


@dataclass(frozen=True)
class Column:
    """A field of the ServiceNow table, and how to compute it from a node."""

    name: str
    attributes: tuple[str, ...]  # the attributes and relationships of the kind that it depends on
    shown_as: str  # the attribute that a diff names, or the field itself
    reference: str | None = None
    values: dict[str, str] = field(default_factory=dict)
    template: Template | None = None


@dataclass(frozen=True)
class LinkColumn:
    """A relationship whose peers are rows of a link table."""

    name: str
    reference: str
    option: ServicenowLink


@dataclass(eq=False)
class KindPlan:
    """How one kind is stored in ServiceNow."""

    kind: str
    table: str
    options: ServicenowResource
    columns: list[Column]
    links: list[LinkColumn]
    identity: list[Column]
    ire: bool = False
    rows: dict[str, dict[str, Any]] = field(default_factory=dict)
    # For each link, the sys_id of the link row by the record and the peer that it links.
    # For each link: the record, its peers, and the rows of the link table that link them.
    link_rows: dict[str, dict[str, dict[str, list[str]]]] = field(default_factory=dict)


@dataclass(eq=False)
class Change:
    """What a sync writes for one node."""

    plan: KindPlan
    ref: PeerRef
    native_id: str
    cells: dict[str, Cell]
    owner: PeerRef | None
    links: dict[str, list[PeerRef]]
    numeric: frozenset[str]
    partial: frozenset[str] = frozenset()  # the fields and links that miss a peer
    sys_id: str | None = None
    changed: dict[str, str] = field(default_factory=dict)  # the fields to update, with their stored text
    changed_links: set[str] = field(default_factory=set)
    old_owner: str | None = None  # the sys_id of the owner that ServiceNow has, when it is another one
    error: str = ""


def ip_address(value: Any) -> str:
    """Return an address without its prefix length: `{{ address | ip }}`."""
    return str(ipaddress.ip_interface(str(value)).ip) if value else ""


def netmask(value: Any) -> str:
    """Return the netmask of an address or a prefix: `{{ address | netmask }}`."""
    return str(ipaddress.ip_interface(str(value)).netmask) if value else ""


def prefix_length(value: Any) -> str:
    """Return the prefix length of an address or a prefix: `{{ address | prefix_length }}`."""
    return str(ipaddress.ip_interface(str(value)).network.prefixlen) if value else ""


def servicenow_datetime(value: Any) -> str:
    """Return a date and time in the form that ServiceNow stores, which is in UTC."""
    if not value:
        return ""
    when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    when = when.astimezone(timezone.utc) if when.tzinfo else when
    return when.strftime("%Y-%m-%d %H:%M:%S")


def column_environment() -> Environment:
    """Return the Jinja environment of the `columns` expressions, whose results are texts."""
    environment = Environment(
        undefined=StrictUndefined, finalize=stored_text, autoescape=False
    )  # the results are no HTML
    environment.filters.update(
        ip=ip_address, netmask=netmask, prefix_length=prefix_length, servicenow_datetime=servicenow_datetime
    )
    return environment


def plan_kind(
    element: SchemaMappingModel,
    options: ServicenowResource,
    environment: Environment,
    template_paths: Callable[[str, Any], set[str]],
) -> KindPlan:
    """Check the schema mapping of one kind, and return how to write it."""

    def refuse(problem: str) -> NoReturn:
        msg = f"ServiceNow: {element.name}: {problem}"
        raise ServicenowError(msg)

    fields = {item.name: item for item in element.fields}
    if not element.identifiers:
        refuse("`identifiers` must name the fields that find the record of a node")
    unknown = sorted((options.values.keys() | set(element.identifiers)) - fields.keys())
    if unknown:
        refuse(f"`values` or `identifiers` names {', '.join(unknown)}, which is not in `fields`")

    columns: dict[str, Column] = {}
    links: list[LinkColumn] = []
    used: set[str] = set()
    mapped = {item.mapping: item.name for item in element.fields if item.mapping}
    for name, expression in options.columns.items():
        try:
            read = {path.split(".")[0] for path in template_paths(expression, environment)}
            template = environment.from_string(expression)
        except TemplateError as exc:
            refuse(f"the expression of the column '{name}' is not valid: {exc}")
        if missing := sorted(read - fields.keys()):
            refuse(f"the expression of the column '{name}' reads {', '.join(missing)}, not a field of the mapping")
        used |= read
        columns[name] = Column(name, tuple(sorted(read)), mapped.get(name, name), template=template)
    for item in element.fields:
        if item.static is not None:
            refuse(f"{item.name}: `static` cannot be written. Set the value under `columns`")
        if item.name in options.values and (item.reference or item.mapping in options.columns):
            refuse(f"{item.name}: `values` applies to a plain field, not to a reference or an expression")
        if not item.mapping:
            if item.name not in used:
                refuse(f"{item.name} has no `mapping`, and no expression under `columns` reads it")
        elif item.mapping in options.links:
            if not item.reference:
                refuse(f"{item.name}: the link '{item.mapping}' needs a `reference`")
            link = options.links[item.mapping]
            if not (is_column(link.match) and is_column(link.value)):
                refuse(f"{item.name}: `match` and `value` of the link must be fields of {link.table}")
            links.append(LinkColumn(item.name, item.reference, link))
        elif item.mapping == "sys_id" or item.mapping in options.columns:
            continue
        elif not is_column(item.mapping):
            refuse(
                f"{item.name}: '{item.mapping}' cannot be written. Map the field of the table itself; to write a"
                " label, map the field and give its stored values under `values`"
            )
        elif item.mapping in columns:
            refuse(f"two fields write to '{item.mapping}'. Compute it under `columns`")
        else:
            columns[item.mapping] = Column(
                item.mapping, (item.name,), item.name, item.reference, options.values.get(item.name, {})
            )
    identity = []
    for name in element.identifiers:
        mapping = fields[name].mapping
        if mapping == "sys_id":
            identity.append(Column("sys_id", (name,), name))
        elif mapping in columns:
            identity.append(columns[mapping])
        else:
            refuse(f"the identifier '{name}' must be mapped to a field of the table")
    if options.id_field in columns:
        refuse(f"id_field: the mapping already writes to '{options.id_field}'")
    if options.owner:
        relationship = fields.get(options.owner.field.split(".")[0])
        if relationship is None or not relationship.reference:
            refuse(f"owner: '{options.owner.field}' must start with a field that has a `reference`")
    if not element.mapping:
        refuse("`mapping` must name a table")
    return KindPlan(element.name, element.mapping, options, list(columns.values()), links, identity)


class ServicenowDestination:
    """Compares the nodes of a source with the rows of ServiceNow, and writes the differences."""

    def __init__(self, client: ServicenowClient, plans: dict[str, KindPlan]) -> None:
        self.client = client
        self.plans = plans
        self.writer = ServicenowWriter(client)
        self.unresolved = client.options.unresolved_references
        # The sys_id of each node that has a record, and the reverse.
        self.sys_ids: dict[PeerRef, str] = {}
        self.refs: dict[str, PeerRef] = {}
        self._nodes: dict[str, dict[str, DiffSyncModel]] = {}
        # The nodes that `unresolved_references: skip` leaves out, and those that miss a peer.
        self._skipped: set[PeerRef] = set()
        self._incomplete: dict[str, set[str]] = defaultdict(set)
        self.changes: dict[PeerRef, Change] = {}
        self.gone: dict[str, list[str]] = {}  # for each kind, the records whose node is gone
        self.partial_source = False  # the source can have left nodes out
        self._queue: list[Change] = []
        self._removals: list[tuple[str, str]] = []  # the kind and the sys_id
        self.failures: list[str] = []
        self.counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    # --- Compare ---

    def prepare(self, source: Adapter, kinds: Iterable[str]) -> None:
        """Match the nodes of `kinds` with rows, and compute what to write.

        Raise one error that lists every node that cannot be written, before any write.
        """
        for kind in self.plans:
            if kind not in self._nodes:
                self._nodes[kind] = {node.get_unique_id(): node for node in source.get_all(kind)}
        self.partial_source = bool(getattr(source, "continue_on_error", False))
        problems: list[str] = []
        for kind in kinds:
            plan = self.plans.get(kind)
            if plan is None:
                continue
            changes = self._plan_nodes(plan, problems)
            self._match(plan, changes, problems)
            for change in changes:
                self.changes[change.ref] = change
                if change.sys_id:
                    self._compare(change, problems)
            self._find_gone(plan, problems)
            hidden = self.client.hidden_rows.get(plan.table)
            if hidden and not plan.ire and any(change.sys_id is None for change in changes):
                problems.append(
                    f"{plan.kind}: {plan.table} holds {hidden} rows that the account cannot read, so the sync cannot tell"
                    " which records exist. Give the account a role that can read them"
                )
        self._find_twins(problems)
        self._find_shared_serials(problems)
        if problems:
            self._raise(ServicenowError, f"{len(problems)} problems, and nothing was written", problems)

    @staticmethod
    def _raise(kind: type[ServicenowError], summary: str, problems: list[str]) -> None:
        for problem in problems[SHOWN_PROBLEMS:]:
            logger.debug("ServiceNow problem", problem=problem)
        lines = "\n".join(f"  {problem}" for problem in problems[:SHOWN_PROBLEMS])
        more = f"\n  and {len(problems) - SHOWN_PROBLEMS} more" if len(problems) > SHOWN_PROBLEMS else ""
        msg = f"ServiceNow: {summary}:\n{lines}{more}"
        raise kind(msg)

    def _plan_nodes(self, plan: KindPlan, problems: list[str]) -> list[Change]:
        """Plan every node of a kind, also after a node that the plan refers to was left out."""
        while True:
            skipped = len(self._skipped)
            found: list[str] = []
            changes = list(self._planned(plan, found))
            if len(self._skipped) == skipped:
                break
        problems.extend(found)
        incomplete = self._incomplete[plan.kind]
        if incomplete:
            logger.warning(
                "Infrahub nodes refer to nodes that are not part of this sync",
                model=plan.kind,
                nodes=len(incomplete),
                action=plan.options.unresolved_references or self.unresolved,
            )
        return changes

    def _planned(self, plan: KindPlan, problems: list[str]) -> Iterator[Change]:
        """Compute the ServiceNow fields of every node of a kind."""
        unresolved = plan.options.unresolved_references or self.unresolved
        for unique_id, node in self._nodes[plan.kind].items():
            missing: list[str] = []
            partial: set[str] = set()
            cells: dict[str, Cell] = {}
            try:
                for column in plan.columns:
                    lost = len(missing)
                    cell = self._cell(column, node, missing)
                    if len(missing) > lost:
                        partial.add(column.name)
                        if not cell:
                            continue
                    cells[column.name] = cell
                links = {}
                for link in plan.links:
                    lost = len(missing)
                    links[link.name] = self._peers(getattr(node, link.name), link.reference, missing)
                    if len(missing) > lost:
                        partial.add(link.name)
                owner = self._owner(plan, node, missing)
            except (ValueError, TemplateError) as exc:
                problems.append(f"{plan.kind} {unique_id}: {exc}")
                continue
            if missing:
                self._incomplete[plan.kind].add(unique_id)
                if unresolved == "fail":
                    problems.append(
                        f"{plan.kind} {unique_id}: refers to {', '.join(missing[:3])}, not part of this sync"
                    )
                    continue
                needed = {column.name for column in plan.identity}
                if unresolved == "skip" or needed & partial or (plan.ire and plan.options.owner and owner is None):
                    self._skipped.add(PeerRef(plan.kind, unique_id))
                    continue
            native_id = _local_id(node)
            if plan.options.id_field:
                if not native_id:
                    problems.append(
                        f"{plan.kind} {unique_id}: the node has no id for the field {plan.options.id_field}"
                    )
                    continue
                cells[plan.options.id_field] = infrahub_id(plan.kind, native_id)
            if not cells.get(CLASS_FIELD, "-"):
                del cells[CLASS_FIELD]  # a record always has a class, so no value means any class
            numeric = frozenset(
                column.name
                for column in plan.columns
                if column.template is None
                and isinstance(getattr(node, column.attributes[0], None), (int, float))
                and not column.values
            )
            ref = PeerRef(plan.kind, unique_id)
            yield Change(plan, ref, native_id, cells, owner, links, numeric, frozenset(partial))

    def _cell(self, column: Column, node: DiffSyncModel, missing: list[str]) -> Cell:
        if column.template is not None:
            try:
                return column.template.render({name: getattr(node, name) for name in column.attributes}).strip()
            except (ValueError, TypeError, TemplateError) as exc:
                msg = f"the expression of the column '{column.name}' failed: {exc}"
                raise ValueError(msg) from None
        value = getattr(node, column.attributes[0])
        if column.reference:
            return self._peers(value, column.reference, missing)
        if isinstance(value, (list, tuple, set)):
            return ",".join(sorted(stored_text(item) for item in value))
        text = stored_text(value)
        if column.values and text:
            if text not in column.values:
                msg = f"{column.shown_as}: `values` has no ServiceNow value for '{text}'"
                raise ValueError(msg)
            return column.values[text]
        return text

    def _peers(self, value: Any, reference: str, missing: list[str]) -> list[PeerRef]:
        """Return the peers that a relationship names. A reference without a schema mapping is a generic."""
        if value is None or not str(value):
            return []
        kinds = [reference] if reference in self.plans else list(self.plans)
        peers = []
        for unique_id in value if isinstance(value, (list, tuple, set)) else [value]:
            found = [kind for kind in kinds if unique_id in self._nodes[kind]]
            if len(found) > 1:
                msg = (
                    f"the peer '{unique_id}' can be a node of {' or '.join(found)}, because both have these identifiers"
                )
                raise ValueError(msg)
            if found and PeerRef(found[0], unique_id) not in self._skipped:
                peers.append(PeerRef(found[0], unique_id))
            else:
                missing.append(f"{reference} '{unique_id}'")
        return peers

    def _owner(self, plan: KindPlan, node: DiffSyncModel, missing: list[str]) -> PeerRef | None:
        """Follow the path of `owner` through the nodes of the source."""
        if plan.options.owner is None:
            return None
        current, current_plan, ref = node, plan, None
        for name in plan.options.owner.field.split("."):
            reference = next(
                (item.reference for item in (*current_plan.columns, *current_plan.links) if _shows(item) == name), None
            )
            if reference is None:
                msg = f"owner: {current_plan.kind} has no relationship '{name}' in the schema mapping"
                raise ValueError(msg)
            before = len(missing)
            peers = self._peers(getattr(current, name), reference, missing)
            if len(peers) != 1:
                if len(missing) == before and plan.ire:
                    msg = f"owner: '{plan.options.owner.field}' must lead to one node, and leads to {len(peers)}"
                    raise ValueError(msg)
                return None
            ref = peers[0]
            current, current_plan = self._nodes[ref.kind][ref.unique_id], self.plans[ref.kind]
        return ref

    def _text(self, cell: Cell) -> str | None:
        """Return the text to store, or None while a peer has no record yet."""
        if isinstance(cell, str):
            return cell
        found = [self.sys_ids.get(ref) for ref in cell]
        return None if None in found else ",".join(sorted(str(sys_id) for sys_id in found))

    @staticmethod
    def _stored(row: dict[str, Any], cell: Cell, name: str) -> str:
        stored = str(row.get(name) or "")
        return ",".join(sorted(stored.split(","))) if isinstance(cell, list) and "," in stored else stored

    def _match(self, plan: KindPlan, changes: list[Change], problems: list[str]) -> None:
        """Find the row of each node: by the Infrahub id that it holds, then by the identifiers."""
        id_field = plan.options.id_field

        def take(change: Change, sys_id: str) -> None:
            other = self.refs.setdefault(sys_id, change.ref)
            if other != change.ref:
                problems.append(
                    f"{plan.kind} {change.ref.unique_id} and {other.kind} {other.unique_id} are both the record {sys_id}. Add an"
                    " identifier that tells them apart"
                )
                return
            change.sys_id = sys_id
            self.sys_ids[change.ref] = sys_id
            self.writer.claimed[sys_id] = f"{plan.kind} {change.ref.unique_id}"

        by_id: dict[str, list[str]] = defaultdict(list)
        if id_field:
            for sys_id, row in plan.rows.items():
                by_id[str(row.get(id_field) or "")].append(sys_id)
        own, live = (
            infrahub_id(plan.kind, ""),
            {str(change.cells[id_field]) for change in changes} if id_field else set(),
        )

        def held_by_another(row: dict[str, Any]) -> bool:
            """Return whether a row holds the id of another node, so it is not a record without a node."""
            holds = str(row.get(id_field) or "") if id_field else ""
            return holds in live or (holds.startswith(INFRAHUB_ID) and not holds.startswith(own))

        waiting: list[Change] = []
        for change in changes:
            held = by_id.get(str(change.cells[id_field]), []) if id_field else []
            if len(held) > 1:
                problems.append(
                    f"{plan.kind} {change.ref.unique_id}: the records {', '.join(held[:5])} all hold its id"
                )
            elif held:
                take(change, held[0])
            else:
                waiting.append(change)

        names = [column.name for column in plan.identity]
        index: dict[tuple[str, ...], list[str]] = defaultdict(list)
        for sys_id, row in plan.rows.items():
            if sys_id in self.refs or held_by_another(row):
                continue
            key = tuple(sys_id if name == "sys_id" else str(row.get(name) or "") for name in names)
            index[key].append(sys_id)
        # An identifier can be a peer of the same kind, whose row must be found first.
        while waiting:
            later: list[Change] = []
            for change in waiting:
                if not self._has_identity(self._nodes[plan.kind][change.ref.unique_id]):
                    problems.append(f"{plan.kind}: a node has no value for its identifiers")
                    continue
                key = self._identity(change)
                if key is None:
                    later.append(change)
                    continue
                found = index.get(key, [])
                if len(found) > 1:
                    problems.append(
                        f"{plan.kind} {change.ref.unique_id}: ServiceNow has {len(found)} records with these identifiers"
                        f" ({', '.join(found[:5])}). Remove the duplicates, or leave them out with `query`"
                    )
                elif found:
                    holds = str(plan.rows[found[0]].get(id_field) or "") if id_field else ""
                    if holds and not holds.startswith(INFRAHUB_ID):
                        problems.append(
                            f"{plan.kind} {change.ref.unique_id}: {id_field} of the record {found[0]} holds an ID of another"
                            " system. Choose another field for `id_field`"
                        )
                        continue
                    take(change, found[0])
                elif any(column.name == "sys_id" for column in plan.identity):
                    problems.append(
                        f"{plan.kind} {change.ref.unique_id}: ServiceNow has no record with this sys_id. The adapter"
                        " cannot create one, because ServiceNow gives the sys_id"
                    )
            if len(later) == len(waiting):
                break  # a peer that has no record yet: the record of this node does not exist either
            waiting = later

    def _find_twins(self, problems: list[str]) -> None:
        """Find nodes that the next sync could not tell apart, because their records look the same.

        They can be of several kinds that share a table, such as a country and a city, or of one
        kind, when an expression leaves out what tells them apart. `id_field` tells them apart.
        """
        shared: dict[tuple[str, str], list[Change]] = defaultdict(list)
        for change in self.changes.values():
            if not change.plan.options.id_field:
                shared[change.plan.table, change.plan.options.query].append(change)
        for changes in shared.values():
            for plan in {id(change.plan): change.plan for change in changes}.values():
                names = [column.name for column in plan.identity]
                if "sys_id" in names:
                    continue
                seen: dict[tuple[Any, ...], Change] = {}
                twins: list[tuple[Change, Change]] = []
                for change in changes:
                    cells = [change.cells.get(name, "") for name in names]
                    key = tuple(tuple(cell) if isinstance(cell, list) else cell for cell in cells)
                    other = seen.setdefault(key, change)
                    if other is not change and plan in {other.plan, change.plan}:
                        twins.append((other, change))
                problems.extend(
                    f"{one.ref.kind} {one.ref.unique_id} and {two.ref.kind} {two.ref.unique_id} would have the same"
                    f" {', '.join(names)} in {plan.table}, so the next sync could not tell them apart. Set `id_field`, add"
                    " an identifier, or set a different `query` for each kind"
                    for one, two in twins
                )

    def _find_shared_serials(self, problems: list[str]) -> None:
        """Find new CIs with the serial number of another node, which ServiceNow would make one record."""
        seen: dict[str, Change] = {}
        for change in self.changes.values():
            serial = change.cells.get("serial_number") if change.plan.ire else None
            if not isinstance(serial, str) or not serial:
                continue
            other = seen.setdefault(serial, change)
            if other is not change and not (other.sys_id and change.sys_id):
                problems.append(
                    f"{other.ref.kind} {other.ref.unique_id} and {change.ref.kind} {change.ref.unique_id} have the same"
                    " serial number, so ServiceNow would take them for one record"
                )

    def _identity(self, change: Change) -> tuple[str, ...] | None:
        parts: list[str] = []
        for column in change.plan.identity:
            if column.name == "sys_id":
                parts.append(
                    stored_text(getattr(self._nodes[change.ref.kind][change.ref.unique_id], column.attributes[0]))
                )
                continue
            text = self._text(change.cells.get(column.name, ""))
            if text is None:
                return None
            parts.append(text)
        return tuple(parts)

    @staticmethod
    def _has_identity(node: DiffSyncModel) -> bool:
        return any(stored_text(value) for value in node.get_identifiers().values())

    def _compare(self, change: Change, problems: list[str]) -> None:
        """Compare a node with its row, in the form that ServiceNow stores."""
        plan, sys_id = change.plan, str(change.sys_id)
        row = plan.rows[sys_id]
        for name, cell in change.cells.items():
            if name in row.get(UNREADABLE, ()):
                problems.append(f"{plan.kind} {change.ref.unique_id}: the account cannot read {name} of its record")
                continue
            stored = self._stored(row, cell, name)
            text = self._text(cell)
            if text is not None and name in change.partial and stored:
                # A peer is not part of this sync, so keep the peers that the record has.
                text = ",".join(sorted({*text.split(","), *stored.split(",")}))
            if text is None or not same_text(text, stored, numeric=name in change.numeric):
                change.changed[name] = stored
        if change.owner and plan.ire:
            old_owner = self._stored_owner(plan, row)
            if old_owner and old_owner != self.sys_ids.get(change.owner):
                change.old_owner = old_owner
        for link in plan.links:
            stored_peers = plan.link_rows.get(link.name, {}).get(sys_id, {})
            planned = {self.sys_ids.get(ref) for ref in change.links[link.name]}
            remove = link.option.remove and link.name not in change.partial
            if planned - stored_peers.keys() or (remove and stored_peers.keys() - planned):
                change.changed_links.add(link.name)

    def _stored_owner(self, plan: KindPlan, row: dict[str, Any]) -> str | None:
        """Follow the path of `owner` through the rows of ServiceNow, and return the sys_id of the owner."""
        current: KindPlan | None = plan
        sys_id = ""
        for name in plan.options.owner.field.split(".") if plan.options.owner else ():
            column = next((item for item in current.columns if item.shown_as == name), None) if current else None
            if column is None:
                return None
            sys_id = str(row.get(column.name) or "")
            current = next((item for item in self.plans.values() if sys_id in item.rows), None)
            row = current.rows[sys_id] if current else {}
        return sys_id or None

    def differences(self, change: Change) -> dict[str, tuple[Any, Any]]:
        """Return what a diff shows: the attribute or the field, its value in ServiceNow and the new one."""
        plan = change.plan
        node = self._nodes[plan.kind][change.ref.unique_id]
        columns = {column.name: column for column in plan.columns}
        shown: dict[str, tuple[Any, Any]] = {}
        for name, stored in change.changed.items():
            column = columns.get(name)
            cell = change.cells[name]
            if column is None or column.template is not None:
                shown[name] = (stored, cell)
                continue
            old: Any = stored
            if column.reference:
                old = [self._shown(sys_id) for sys_id in stored.split(",") if sys_id]
                old = old if isinstance(getattr(node, column.shown_as), list) else ",".join(old)
            elif column.values:
                old = next((key for key, value in column.values.items() if value == stored), stored)
            shown[column.shown_as] = (old, getattr(node, column.shown_as))
        owner = plan.options.owner
        if change.old_owner and change.owner and owner and owner.field.split(".")[0] not in shown:
            shown[owner.field] = (self._shown(change.old_owner), change.owner.unique_id)
        for link in plan.links:
            if link.name in change.changed_links:
                stored_peers = plan.link_rows.get(link.name, {}).get(str(change.sys_id), {})
                shown[link.name] = (
                    sorted(self._shown(sys_id) for sys_id in stored_peers),
                    sorted(ref.unique_id for ref in change.links[link.name]),
                )
        return shown

    def _shown(self, sys_id: str) -> str:
        ref = self.refs.get(sys_id)
        return ref.unique_id if ref else sys_id

    def _find_gone(self, plan: KindPlan, problems: list[str]) -> None:
        """Find the records that an earlier sync wrote and whose node is gone."""
        options = plan.options.unmatched
        self.gone[plan.kind] = []
        if options.action == "keep" or not plan.options.id_field:
            return
        if self.partial_source:
            problems.append(
                f"{plan.kind}: `unmatched` cannot be used with --continue-on-error, because a node that the source"
                " leaves out would count as deleted"
            )
            return
        # A node can be in Infrahub and have no planned record: `unresolved_references: skip` leaves it out.
        present = {infrahub_id(plan.kind, _local_id(node)) for node in self._nodes[plan.kind].values()}
        gone = [
            sys_id
            for sys_id, row in plan.rows.items()
            if sys_id not in self.refs
            and row.get(plan.options.id_field) not in present
            and str(row.get(plan.options.id_field) or "").startswith(infrahub_id(plan.kind, ""))
            and not (options.set and all(str(row.get(name) or "") == value for name, value in options.set.items()))
        ]
        if len(gone) > options.limit:
            problems.append(
                f"{plan.kind}: the sync would {options.action} {len(gone)} records, more than unmatched.limit, which is"
                f" {options.limit}"
            )
            return
        self.gone[plan.kind] = gone

    # --- Write ---

    def queue(self, kind: str, unique_id: str) -> None:
        """Plan the write of one node. The nodes of one kind are written together."""
        change = self.changes[PeerRef(kind, unique_id)]
        if self._queue and self._queue[0].plan is not change.plan:
            self.flush()
        self._queue.append(change)

    def queue_removal(self, kind: str, sys_id: str) -> None:
        """Plan the change or the deletion of a record whose node is gone. It is done after every other write."""
        self._removals.append((kind, sys_id))

    def flush(self) -> None:
        """Write the nodes in the queue, and every peer before the nodes that refer to it."""
        queue, self._queue = self._queue, []
        if not queue:
            return
        plan = queue[0].plan
        created = {id(change) for change in queue if change.sys_id is None}
        waiting = queue
        postponed: list[tuple[Change, list[str]]] = []
        while waiting:
            pending = {change.ref for change in waiting}
            ready: list[tuple[Change, list[str]]] = []
            later: list[Change] = []
            for change in waiting:
                lost = self._without_record(change)
                if not lost:
                    ready.append((change, self._names(change)))
                elif lost <= pending:
                    later.append(change)
                else:
                    peer = min(lost - pending, key=lambda ref: ref.unique_id)
                    self._fail(change, f"not written, because {peer.kind} {peer.unique_id} has no record in ServiceNow")
            if not ready and later:
                # Nodes that refer to each other: write them without these peers, then add the peers.
                for change in later:
                    split = self._split_loop(change)
                    if split:
                        ready.append((change, split[0]))
                        postponed.append((change, split[1]))
                later = []
            self._write(plan, ready)
            waiting = later
        self._write(plan, [(change, names) for change, names in postponed if change.sys_id])
        self._write_links(plan, [change for change in queue if change.sys_id])
        counts = self.counts[plan.kind]
        for change in queue:
            counts["failed" if change.error else CREATED if id(change) in created else UPDATED] += 1
        logger.info("ServiceNow records written", model=plan.kind, table=plan.table, **counts)

    def _fail(self, change: Change, error: str) -> None:
        change.error = change.error or error
        self.failures.append(f"{change.plan.kind} {change.ref.unique_id}: {error}")

    @staticmethod
    def _names(change: Change) -> list[str]:
        return (
            list(change.cells) if change.sys_id is None else [name for name in change.cells if name in change.changed]
        )

    def _without_record(self, change: Change) -> set[PeerRef]:
        cells = [change.cells[name] for name in self._names(change)]
        refs = {ref for cell in cells if isinstance(cell, list) for ref in cell}
        if change.owner and (change.sys_id is None or change.old_owner) and change.plan.ire:
            refs.add(change.owner)
        return {ref for ref in refs if ref not in self.sys_ids}

    def _split_loop(self, change: Change) -> tuple[list[str], list[str]] | None:
        """Return the fields to write now, and those to write once every node of a loop has a record."""
        names = self._names(change)
        after = [name for name in names if self._text(change.cells[name]) is None]
        identity = {column.name for column in change.plan.identity}
        if identity & set(after) or (change.owner and change.owner not in self.sys_ids):
            self._fail(
                change, "not written, because its identifiers or its owner refer to a node that refers back to it"
            )
            return None
        return [name for name in names if name not in after], after

    def _write(self, plan: KindPlan, items: list[tuple[Change, list[str]]]) -> None:
        records = []
        for change, names in items:
            record = RecordWrite(
                label=f"{plan.kind} {change.ref.unique_id}",
                table=plan.table,
                values={name: self._new_text(change, name) for name in names},
                sys_id=change.sys_id,
                ire=plan.ire,
                native_key=change.native_id or None,
                feed=plan.kind,
                numeric=change.numeric,
                query=plan.options.query,
            )
            owner = plan.options.owner
            if owner and change.owner and (change.sys_id is None or change.old_owner):
                record.owner_id = self.sys_ids.get(change.owner)
                record.owner_table = self.plans[change.owner.kind].table
                record.owner_relation = owner.relation
                record.owner_is_parent = owner.side == "parent"
            records.append(record)
        self.writer.write(records)
        for (change, _), record in zip(items, records, strict=True):
            if record.outcome and record.sys_id:
                change.sys_id = record.sys_id
                self.sys_ids[change.ref] = record.sys_id
                self.refs[record.sys_id] = change.ref
            if record.error:
                self._fail(change, record.error)
        self._warn(records)
        self._leave_owners(plan, [change for change, _ in items if change.old_owner and not change.error])

    def _leave_owners(self, plan: KindPlan, changes: list[Change]) -> None:
        """Remove the CI relationship to the former owner, or a moved interface would belong to two devices."""
        owner = plan.options.owner
        for part in chunks(changes, MOVED_ROWS) if owner else ():
            moved = {(str(change.old_owner), str(change.sys_id)): change for change in part}
            sides = ("parent", "child") if owner and owner.side == "parent" else ("child", "parent")
            query = "^".join(
                [
                    f"{sides[0]}IN{','.join(sorted({old for old, _ in moved}))}",
                    f"{sides[1]}IN{','.join(sorted({sys_id for _, sys_id in moved}))}",
                    f"type.name={owner.relation if owner else ''}",
                ]
            )
            rows = self.client.read(TableRead(table=RELATIONS, query=query, required={"parent", "child"}))
            former = {str(row["sys_id"]): moved.get((str(row[sides[0]]), str(row[sides[1]]))) for row in rows}
            requests = self.writer.delete((RELATIONS, row, row) for row, change in former.items() if change)
            for request in requests:
                change = former[request.sys_id]
                if request.error and change:
                    self._fail(change, f"the relationship to the former owner is not removed: {request.error}")
            for change in part:
                change.old_owner = None

    def _new_text(self, change: Change, name: str) -> str:
        text = self._text(change.cells[name]) or ""
        if name in change.partial and change.changed.get(name):
            return ",".join(sorted({*text.split(","), *change.changed[name].split(",")}))
        return text

    @staticmethod
    def _warn(records: Iterable[RecordWrite]) -> None:
        for record in records:
            if record.warning and not record.error:
                logger.warning("ServiceNow stores another value", record=record.label, problem=record.warning)

    def _write_links(self, plan: KindPlan, changes: list[Change]) -> None:
        """Add the missing rows of the link tables, and remove the others where the config says so."""
        for link in plan.links:
            table, stored = link.option.table, plan.link_rows.get(link.name, {})
            added: list[tuple[Change, RecordWrite]] = []
            removed: list[tuple[str, str, str]] = []
            by_label: dict[str, Change] = {}
            for change in changes:
                sys_id = str(change.sys_id)
                rows = stored.get(sys_id, {})
                planned = set()
                for ref in change.links[link.name]:
                    peer = self.sys_ids.get(ref)
                    if peer is None:
                        self._fail(change, f"{link.name}: {ref.kind} {ref.unique_id} has no record in ServiceNow")
                        continue
                    planned.add(peer)
                    if peer not in rows:
                        values = {link.option.match: sys_id, link.option.value: peer}
                        values |= link.option.set
                        record = RecordWrite(f"{link.name} {ref.unique_id}", table, values, query=link.option.query)
                        added.append((change, record))
                if link.option.remove and link.name not in change.partial:
                    label = f"{plan.kind} {change.ref.unique_id}"
                    by_label[label] = change
                    removed.extend((table, row, label) for peer in rows.keys() - planned for row in rows[peer])
            self.writer.write([record for _, record in added])
            self._warn([record for _, record in added])
            for change, record in added:
                if record.error:
                    self._fail(change, f"{record.label}: {record.error}")
            for request in self.writer.delete(removed):
                if request.error:
                    self._fail(by_label[request.label], f"{link.name}: {request.error}")

    @property
    def unfinished(self) -> bool:
        """Return whether `finish` has something to do."""
        return bool(self._queue or self._removals or self.failures)

    def finish(self) -> None:
        """Write what is left, then raise one error that lists the records that were not written."""
        self.flush()
        order = {kind: position for position, kind in enumerate(self.plans)}
        for kind in sorted({kind for kind, _ in self._removals}, key=lambda name: order[name], reverse=True):
            sys_ids = [sys_id for name, sys_id in self._removals if name == kind and sys_id not in self.refs]
            self._remove(self.plans[kind], sys_ids)
        self._removals = []
        if self.failures:
            failures, self.failures = self.failures, []
            self._raise(
                ServicenowWriteError, f"{len(failures)} problems while writing; the other records are written", failures
            )

    def _remove(self, plan: KindPlan, sys_ids: list[str]) -> None:
        options = plan.options.unmatched
        requests: list[RecordWrite] | list[RowRequest]
        if options.action == "delete":
            requests = self.writer.delete((plan.table, sys_id, f"{plan.kind} {sys_id}") for sys_id in sys_ids)
        else:
            requests = [
                RecordWrite(f"{plan.kind} {sys_id}", plan.table, dict(options.set), sys_id, ire=plan.ire)
                for sys_id in sys_ids
            ]
            self.writer.write(requests)
            self._warn(requests)
        failed = [f"{request.label}: {request.error}" for request in requests if request.error]
        self.failures.extend(failed)
        logger.info(
            "ServiceNow records without an Infrahub node",
            model=plan.kind,
            action=options.action,
            records=len(sys_ids) - len(failed),
            failed=len(failed),
        )


def _shows(column: Column | LinkColumn) -> str:
    return column.shown_as if isinstance(column, Column) else column.name
