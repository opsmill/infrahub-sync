"""Writes records to ServiceNow and reads them back. This module knows nothing of DiffSync or Infrahub."""

from __future__ import annotations

import base64
import json
import threading
import time
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, TypeVar

import structlog

from infrahub_sync.adapters.servicenow_client import (
    BATCH_API,
    IRE_API,
    MAX_RETRIES,
    RETRY_STATUSES,
    TABLE_API,
    ServicenowClient,
    ServicenowError,
    TableRead,
    backoff,
    table_name,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

logger = structlog.get_logger(__name__)

T = TypeVar("T")

CLASS_FIELD = "sys_class_name"
RELATIONS = "cmdb_rel_ci"
# An item with an error does not stop the others, ServiceNow keeps no incomplete item to use it
# later, and two items that are the same CI are an error instead of one CI.
IRE_OPTIONS = "partial_payloads:false,partial_commits:true,deduplicate_payloads:false,generate_summary:false"
IRE_TRY_AGAIN = frozenset({"LOCK_TIMEOUT"})
IRE_HINTS = {
    "IDENTIFICATION_RULE_MISSING": "set `api: table` for this schema mapping",
    "MISSING_DEPENDENCY": "set `owner` for this schema mapping, or `api: table`",
    "MISSING_MATCHING_ATTRIBUTES": "map the fields that the identification rule of the class needs, or set `api: table`",
}
READ_BACK_ROWS = 100
RELATION_ROWS = 100  # the CIs in one query for relationships, so the address of the request stays short enough
CREATED = "created"
UPDATED = "updated"
UNCHANGED = "unchanged"


@dataclass(eq=False)
class RecordWrite:
    """One record to create or to update, and what became of it."""

    label: str  # names the record in messages
    table: str
    values: dict[str, str]
    sys_id: str | None = None  # None: create the record
    ire: bool = False
    native_key: str | None = None  # the id of the record in the system that it comes from
    feed: str = ""
    owner_id: str | None = None
    owner_table: str = ""
    owner_relation: str = ""
    owner_is_parent: bool = True
    query: str = ""  # what the next sync reads, which must hold the record
    numeric: frozenset[str] = frozenset()  # the fields that hold a number, so 1 and 1.0 are the same
    found_by: frozenset[str] = frozenset()  # the fields by which the next sync finds the record
    outcome: str = ""
    error: str = ""
    warning: str = ""


@dataclass(eq=False)
class RowRequest:
    """One request on a row of a table, sent with others in one batch."""

    method: str
    table: str
    sys_id: str
    label: str
    values: dict[str, str] | None = None
    status: int = 0
    error: str = ""


def same_text(planned: str, stored: str, *, numeric: bool) -> bool:
    """Return whether ServiceNow stores the value that was planned."""
    if planned == stored:
        return True
    if not numeric:
        return False
    try:
        return Decimal(planned) == Decimal(stored)
    except InvalidOperation:
        return False


def lookup_text(text: str, *, numeric: bool) -> str:
    """Return one form for every text of the same number, to look a record up by it."""
    if not numeric:
        return text
    try:
        return format(Decimal(text).normalize(), "f")
    except InvalidOperation:
        return text


def chunks(items: Sequence[T], size: int) -> list[Sequence[T]]:
    """Split a sequence into parts of `size` items at most."""
    return [items[start : start + size] for start in range(0, len(items), size)]


class ServicenowWriter:
    """Create, update and delete records in batches, several at a time.

    A record that ServiceNow refuses gets an `error`, and the others are still written. A failure
    that concerns every request, such as a refused password, raises `ServicenowError`.
    """

    def __init__(self, client: ServicenowClient) -> None:
        self.client = client
        self.options = client.options
        # The record that each sys_id belongs to, so two records never write to the same one.
        self.claimed: dict[str, str] = {}
        self._lock = threading.Lock()

    # --- Records ---

    def write(self, records: Sequence[RecordWrite]) -> None:
        """Write the records, then read them back. Every record gets an `outcome` or an `error`."""
        creates = [record for record in records if record.ire and record.sys_id is None]
        updates = [record for record in records if record.ire and record.sys_id is not None]
        rows = [record for record in records if not record.ire]
        self._run(self._create_cis, self._lanes(creates))
        self._run(self._update_cis, [[chunk] for chunk in chunks(updates, self.options.write_batch_size)])
        self._write_rows(rows)
        self._read_back([record for record in records if record.sys_id and record.outcome])

    def _run(self, work: Callable[[Any], None], lanes: Sequence[Sequence[Any]]) -> None:
        """Run the parts of each lane in order, and the lanes at the same time."""
        stop = threading.Event()

        def run(lane: Sequence[Any]) -> None:
            for part in lane:
                if stop.is_set():
                    return
                try:
                    work(part)
                except BaseException:
                    stop.set()
                    raise

        if not lanes:
            return
        with ThreadPoolExecutor(self.options.write_concurrency, thread_name_prefix="servicenow-write") as pool:
            futures = [pool.submit(run, lane) for lane in lanes]
        for future in futures:
            future.result()

    def _lanes(self, creates: Sequence[RecordWrite]) -> list[list[Sequence[RecordWrite]]]:
        """Group new CIs so that those of one owner are never created by two requests at a time."""
        size = self.options.write_batch_size
        by_owner: dict[str, list[RecordWrite]] = defaultdict(list)
        lanes: list[list[Sequence[RecordWrite]]] = []
        alone: list[RecordWrite] = []
        for record in creates:
            if record.owner_id:
                by_owner[record.owner_id].append(record)
            else:
                alone.append(record)
        lanes.extend([chunk] for chunk in chunks(alone, size))
        current: list[RecordWrite] = []
        for group in by_owner.values():
            if len(group) > size:
                lanes.append(list(chunks(group, size)))
                continue
            if len(current) + len(group) > size:
                lanes.append([current])
                current = []
            current.extend(group)
        if current:
            lanes.append([current])
        return lanes

    def _create_cis(self, records: Sequence[RecordWrite]) -> None:
        """Create CIs, after a dry run that shows which existing CI ServiceNow would change instead."""
        found = self._ire(records, dry_run=True)
        ready: list[RecordWrite] = []
        for record in records:
            sys_id = found.get(id(record))
            if sys_id is not None:
                record.error = (
                    f"not written, because the identification rules of ServiceNow match it with"
                    f" {self.claimed.get(sys_id) or 'a record that the diff did not match'}, {sys_id}. To write to that"
                    " record, use `identifiers` that both have, such as the serial number. To create another one,"
                    " correct the values that are the same. When the node was moved or renamed in Infrahub, only"
                    " `id_field` finds its record, and it must be set before the move"
                )
            if not record.error:
                ready.append(record)
        written = self._ire(ready, dry_run=False)
        for record in ready:
            sys_id = written.get(id(record))
            if record.error or sys_id is None:
                continue
            if self._claim(sys_id, record):
                record.sys_id = sys_id

    def _claim(self, sys_id: str, record: RecordWrite) -> bool:
        with self._lock:
            owner = self.claimed.setdefault(sys_id, record.label)
        if owner == record.label:
            return True
        record.error = (
            f"the identification rules of ServiceNow match it with {sys_id}, the record of {owner}, and changed that"
            " record. Correct the values that are the same, and run the sync again"
        )
        return False

    def _update_cis(self, records: Sequence[RecordWrite]) -> None:
        written = self._ire(records, dry_run=False)
        for record in records:
            sys_id = written.get(id(record))
            if not record.error and sys_id != record.sys_id:
                record.error = f"ServiceNow changed the record {sys_id} instead of {record.sys_id}"

    def _ire(self, records: Sequence[RecordWrite], *, dry_run: bool) -> dict[int, str | None]:
        """Send records to the identification API. Return the sys_id of each, or None for a new CI."""
        found: dict[int, str | None] = {}
        waiting = list(records)
        attempt = 0
        while waiting:
            again = self._ire_once(waiting, found, dry_run=dry_run, last=attempt >= MAX_RETRIES)
            if again:
                time.sleep(backoff(attempt))
            waiting = again
            attempt += 1
        return found

    def _ire_once(
        self, records: list[RecordWrite], found: dict[int, str | None], *, dry_run: bool, last: bool
    ) -> list[RecordWrite]:
        body, positions = self._ire_body(records)
        source = self.options.discovery_source or ""
        status, answer = self.client.call(
            f"{IRE_API}/{'queryEnhanced' if dry_run else 'enhanced'}",
            body,
            "CMDB identification",
            {"sysparm_data_source": source, "options": IRE_OPTIONS},
        )
        result = answer.get("result") if status == 200 and isinstance(answer, dict) else None
        items = result.get("items") if isinstance(result, dict) else None
        if not isinstance(items, list):
            if len(records) > 1:  # one record can make the whole request fail, so find it
                return self._ire_halves(records, found, dry_run=dry_run, last=last)
            records[0].error = str(answer) if status != 200 else "ServiceNow returned no result for this record"
            return []
        answers = {index: item for item in items for index in item.get("inputIndices") or []}
        links = result.get("relations") if isinstance(result, dict) else None
        refused = [error for link in links or [] for error in link.get("errors") or []]
        if refused and len(records) > 1:  # the answer does not say whose relationship it is
            return self._ire_halves(records, found, dry_run=dry_run, last=last)
        again: list[RecordWrite] = []
        for record, index in zip(records, positions, strict=True):
            item = answers.get(index, {})
            errors = [*(item.get("errors") or []), *refused]
            operation = str(item.get("operation") or "")
            sys_id = item.get("sysId")
            sys_id = sys_id if sys_id and sys_id != "Unknown" else None
            failed = errors or not operation or operation.startswith("INSERT_AS") or not (sys_id or dry_run)
            if failed and not last and any(error.get("error") in IRE_TRY_AGAIN for error in errors):
                again.append(record)
            elif failed:
                record.error = self._ire_error(errors)
            else:
                found[id(record)] = sys_id
                if not dry_run:
                    record.outcome = {"INSERT": CREATED, "NO_CHANGE": UNCHANGED}.get(operation, UPDATED)
        return again

    def _ire_halves(
        self, records: list[RecordWrite], found: dict[int, str | None], *, dry_run: bool, last: bool
    ) -> list[RecordWrite]:
        """Send the records again in two requests, to find the one that ServiceNow refuses."""
        middle = len(records) // 2
        return [
            record
            for half in (records[:middle], records[middle:])
            for record in self._ire_once(half, found, dry_run=dry_run, last=last)
        ]

    def _ire_error(self, errors: list[dict[str, Any]]) -> str:
        if not errors:
            return "ServiceNow did not write this record and gave no reason"
        code = str(errors[0].get("error"))
        hint = f" ({IRE_HINTS[code]})" if code in IRE_HINTS else ""
        return f"{code}: {self.client.safe_text(errors[0].get('message'))}{hint}"

    def _ire_body(self, records: Sequence[RecordWrite]) -> tuple[dict[str, Any], list[int]]:
        """Return the request for some records, and the position of each in it."""
        items: list[dict[str, Any]] = []
        relations: list[dict[str, Any]] = []
        owners: dict[str, int] = {}
        positions: list[int] = []
        for record in records:
            values = {name: value for name, value in record.values.items() if name != CLASS_FIELD}
            if record.sys_id:
                values["sys_id"] = record.sys_id
            item: dict[str, Any] = {
                "className": record.table if record.sys_id else record.values.get(CLASS_FIELD) or record.table,
                "values": values,
            }
            if record.native_key:
                item["sys_object_source_info"] = {
                    "source_name": self.options.discovery_source,
                    "source_native_key": record.native_key,
                    "source_feed": record.feed,
                }
            positions.append(len(items))
            items.append(item)
            if not record.owner_id:
                continue
            if record.owner_id not in owners:
                owners[record.owner_id] = len(items)
                items.append({"className": record.owner_table, "values": {"sys_id": record.owner_id}})
            pair = (owners[record.owner_id], positions[-1])
            parent, child = pair if record.owner_is_parent else pair[::-1]
            relations.append({"parent": parent, "child": child, "type": record.owner_relation})
        return {"items": items, "relations": relations}, positions

    # --- Rows of any table ---

    def _write_rows(self, records: Sequence[RecordWrite]) -> None:
        self._adopt_relations([record for record in records if record.table == RELATIONS and record.sys_id is None])
        requests = []
        for record in records:
            if record.sys_id is None:
                # The adapter chooses the sys_id, so a request that runs twice creates one row.
                sys_id = uuid.uuid4().hex
                table = record.values.get(CLASS_FIELD) or record.table
                values = {name: value for name, value in record.values.items() if name != CLASS_FIELD}
                requests.append(RowRequest("POST", table, sys_id, record.label, {**values, "sys_id": sys_id}))
            else:
                requests.append(RowRequest("PATCH", record.table, record.sys_id, record.label, record.values))
        self.send_rows(requests)
        for record, request in zip(records, requests, strict=True):
            record.error = request.error
            if request.method == "POST":
                # A refused row can exist all the same, when the answer to the first try was lost.
                record.outcome = CREATED if not request.error or request.status == 403 else ""
                record.sys_id = request.sys_id if record.outcome else None
            else:
                record.outcome = "" if request.error else UPDATED

    def _adopt_relations(self, records: Sequence[RecordWrite]) -> None:
        """Use a relationship that exists by now, such as one that the identification API created with a CI."""

        def adopt(part: Sequence[RecordWrite]) -> None:
            pairs = [(record.values.get("parent", ""), record.values.get("child", "")) for record in part]
            rows = self.relations({parent for parent, _ in pairs}, {child for _, child in pairs})
            for record, pair in zip(part, pairs, strict=True):
                wanted = record.values.get("type")
                record.sys_id = next(
                    (
                        row["sys_id"]
                        for row in rows
                        if (row["parent"], row["child"]) == pair and wanted in {None, row.get("type")}
                    ),
                    None,
                )

        self._run(adopt, [[part] for part in chunks(records, RELATION_ROWS)])

    def relations_of(self, sys_ids: Iterable[str], side: str, name: str) -> list[dict[str, Any]]:
        """Return the CI relationships of one type that have any of these CIs on one side."""
        found: list[dict[str, Any]] = []

        def read(part: Sequence[str]) -> None:
            found.extend(self.relations(*((part, ()) if side == "parent" else ((), part)), name=name))

        self._run(read, [[part] for part in chunks(sorted(sys_ids), RELATION_ROWS)])
        return found

    def relations(self, parents: Iterable[str], children: Iterable[str], name: str = "") -> list[dict[str, Any]]:
        """Return the CI relationships from any of `parents` to any of `children`, or to any CI when one is empty."""
        conditions = [
            f"{side}IN{','.join(ids)}"
            for side, ids in (("parent", sorted(parents)), ("child", sorted(children)))
            if ids
        ]
        if name:
            conditions.append(f"type.name={name}")
        return self.client.read(
            TableRead(table=RELATIONS, query="^".join(conditions), required={"parent", "child", "type"})
        )

    def send_rows(self, requests: Sequence[RowRequest]) -> None:
        """Send requests on rows in batches. A request that fails gets an `error`."""
        self._run(self._batch, [[chunk] for chunk in chunks(requests, self.options.write_batch_size)])

    def _batch(self, requests: Sequence[RowRequest]) -> None:
        waiting = list(requests)
        attempt = 0
        while waiting:
            again = self._batch_once(waiting, last=attempt >= MAX_RETRIES)
            if again:
                time.sleep(backoff(attempt))
            waiting = again
            attempt += 1

    def _batch_once(self, requests: list[RowRequest], *, last: bool) -> list[RowRequest]:
        body = {
            "batch_request_id": "1",
            "rest_requests": [self._batch_item(str(index), request) for index, request in enumerate(requests)],
        }
        status, answer = self.client.call(BATCH_API, body, "Batch API")
        if status != 200 or not isinstance(answer, dict):
            if len(requests) > 1:
                middle = len(requests) // 2
                return [
                    request
                    for half in (requests[:middle], requests[middle:])
                    for request in self._batch_once(half, last=last)
                ]
            requests[0].error = str(answer) if status != 200 else "ServiceNow returned no result for this record"
            return []
        answers = {str(item.get("id")): item for item in answer.get("serviced_requests") or []}
        again: list[RowRequest] = []
        for index, request in enumerate(requests):
            item = answers.get(str(index))
            request.status = int(item.get("status_code") or 0) if item else 0
            if request.status in {200, 201, 204} or (request.method == "DELETE" and request.status == 404):
                request.error = ""
            elif (item is None or request.status in RETRY_STATUSES) and not last:
                again.append(request)
            else:
                request.error = self._batch_error(item)
        return again

    @staticmethod
    def _batch_item(name: str, request: RowRequest) -> dict[str, Any]:
        path = f"{TABLE_API}{table_name(request.table)}"
        if request.method != "POST":
            path += f"/{request.sys_id}"
        item: dict[str, Any] = {
            "id": name,
            "method": request.method,
            "url": f"{path}?sysparm_fields=sys_id",
            "headers": [
                {"name": "Content-Type", "value": "application/json"},
                {"name": "Accept", "value": "application/json"},
            ],
        }
        if request.values is not None:
            item["body"] = base64.b64encode(json.dumps(request.values).encode()).decode()
        return item

    def _batch_error(self, item: dict[str, Any] | None) -> str:
        if item is None:
            return "ServiceNow did not handle this request of the batch"
        text = ""
        try:
            error = json.loads(base64.b64decode(item.get("body") or "")).get("error") or {}
            text = ": ".join(str(error[name]) for name in ("message", "detail") if error.get(name))
        except (ValueError, AttributeError, TypeError):
            pass
        return f"HTTP {item.get('status_code')}: {self.client.safe_text(text)}".rstrip(": ")

    # --- Read back ---

    def _read_back(self, records: Sequence[RecordWrite]) -> None:
        """Compare what ServiceNow stores with what was sent.

        ServiceNow reports success when it ignores a field that does not exist, a value that is no
        choice of the field, or a change that a rule refuses, and when it cuts a text that is too long.
        """
        by_table: dict[str, list[RecordWrite]] = defaultdict(list)
        for record in records:
            by_table[record.table].append(record)
        parts = [(table, part) for table, group in by_table.items() for part in chunks(group, READ_BACK_ROWS)]
        self._run(self._compare, [[part] for part in parts])

    def _compare(self, part: tuple[str, Sequence[RecordWrite]]) -> None:
        table, records = part
        fields = {name for record in records for name in record.values}
        rows = self.client.rows_by_id(table, fields, (str(record.sys_id) for record in records))
        for record in records:
            row = rows.get(str(record.sys_id))
            if row is None:
                record.error = record.error or (
                    "ServiceNow reported success, but the account cannot read the record. It does not exist, or"
                    " belongs to another table"
                )
                record.outcome = ""
                continue
            if not record.ire:
                record.error = ""  # the answer to the first try was lost, and the row exists
            problems = []
            unfindable = []
            for name, value in record.values.items():
                stored = row.get(name)
                same = stored is not None and same_text(value, str(stored), numeric=name in record.numeric)
                if not same and name in record.found_by:
                    unfindable.append(name)
                if stored is None:
                    problems.append(f"{name}: the table has no such field, or the account cannot read it")
                elif not same:
                    sent, kept = self.client.safe_text(value)[:80], self.client.safe_text(stored)[:80]
                    problems.append(f"{name}: ServiceNow stores '{kept}' instead of '{sent}'")
            text = "; ".join(problems)
            if unfindable and record.outcome == CREATED:
                self._undo(record, f"{text}. The next sync could not find the record by {', '.join(unfindable)}")
            elif text and self.options.stored_differently == "fail":
                record.error = record.error or text
            else:
                record.warning = text
        self._check_query(table, [record for record in records if record.query and record.outcome])

    def _check_query(self, table: str, records: Sequence[RecordWrite]) -> None:
        """Check that the next sync finds the records, or it would create them again."""
        by_query: dict[str, list[RecordWrite]] = defaultdict(list)
        for record in records:
            by_query[record.query].append(record)
        for query, group in by_query.items():
            found = self.client.rows_by_id(table, (), (str(record.sys_id) for record in group), query)
            for record in group:
                if str(record.sys_id) in found:
                    continue
                record.error = "`query` leaves the record out as it is now, so the next sync cannot find it"
                if record.outcome == CREATED:
                    self._undo(record, record.error)

    def _undo(self, record: RecordWrite, reason: str) -> None:
        """Delete a new record that the next sync would not find, because it would create another one."""
        request = RowRequest("DELETE", record.table, str(record.sys_id), record.label)
        self._batch([request])
        if request.error:
            record.error = f"{reason}. It could not be deleted again: {request.error}"
            return
        record.error = f"{reason}. It was deleted again"
        record.sys_id, record.outcome = None, ""

    def delete(self, records: Iterable[tuple[str, str, str]]) -> list[RowRequest]:
        """Delete rows, each given as table, sys_id and label. A row that is already gone is no error."""
        requests = [RowRequest("DELETE", table, sys_id, label) for table, sys_id, label in records]
        self.send_rows(requests)
        return requests


__all__ = ["RecordWrite", "RowRequest", "ServicenowError", "ServicenowWriter", "same_text"]
