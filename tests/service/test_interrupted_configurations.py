"""The configuration registrations and new versions that stop in the middle, then are sent again with the same key (spec 037, US2).

One case for each stop point of ``quickstart.md`` section 1, for a registration and for a new
version. A stop is a ``ProcessStop`` raised from a patched call: it passes every
``except Exception`` of the service, as the end of the process does, so no handler releases the
receipt. The request is sent inside ``killed_process``, because a killed process runs no
``finally`` either.

The projection reads the real time for a claim, so a case cannot move a clock past the reclaim
age. The cases that retry after the reclaim age build the store with a reclaim age of zero; the
case of a request in progress keeps the default age of 15 minutes.

A retry of a new version answers ``201`` with one ``CONFIG_VERSION_REGISTERED`` event, the answer
of the first attempt, not ``200`` with ``CONFIG_VERSION_RETRIEVED``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from infrahub_sync.product_store import MutationReceipt, ProductProjection
from infrahub_sync.product_store.store import FileArtifactStore, SQLiteRunStore
from infrahub_sync.service import config_routes
from infrahub_sync.service.events import CONFIG_REGISTERED, CONFIG_VERSION_REGISTERED, CONFIG_VERSION_RETRIEVED
from tests.configuration.validation_configurations import configuration_data
from tests.product_store.receipt_helpers import ProcessStop, killed_process
from tests.service.account_api import AccountApi, build_account_api
from tests.service.adapter_access_api import admin_headers

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from httpx import Response

_KEY = "configuration-interrupted"
_NAME = "interrupted-configuration"
_FIRST_URL = "https://first.netbox.example"
_SECOND_URL = "https://second.netbox.example"


def _configuration(url: str) -> dict[str, Any]:
    data = configuration_data(_NAME)
    data["configuration"]["source"]["settings"]["url"] = url
    return data


@dataclass
class _Operation:
    """One configuration request: how to prepare it, send it and check that it was made once."""

    name: str
    method: str
    event_type: str
    prepare: Callable[[AccountApi], str | None]
    send: Callable[[AccountApi, str | None], Response]
    made: Callable[[AccountApi], bool]


def _nothing(_api: AccountApi) -> None:
    return None


def _register_first(api: AccountApi) -> str:
    response = api.client.post(
        "/configs",
        headers=admin_headers("register-first"),
        json={"configuration": _configuration(_FIRST_URL), "reason": "first"},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["configuration"]["config_id"])


def _send_register(api: AccountApi, _config_id: str | None) -> Response:
    return api.client.post(
        "/configs",
        headers=admin_headers(_KEY),
        json={"configuration": _configuration(_FIRST_URL), "reason": "register"},
    )


def _send_version(api: AccountApi, config_id: str | None) -> Response:
    return api.client.post(
        f"/configs/{config_id}/versions",
        headers=admin_headers(_KEY),
        json={"configuration": _configuration(_SECOND_URL), "reason": "second version"},
    )


def _registered(api: AccountApi) -> bool:
    return len(api.store.list_configurations()) == 1


def _one_new_version(api: AccountApi) -> bool:
    (configuration,) = api.store.list_configurations()
    versions = api.store.list_configuration_versions(configuration.config_id)
    return sorted(version.registry_version for version in versions) == [1, 2]


_OPERATIONS = (
    _Operation("register", "create_configuration", CONFIG_REGISTERED, _nothing, _send_register, _registered),
    _Operation(
        "new-version",
        "add_configuration_version",
        CONFIG_VERSION_REGISTERED,
        _register_first,
        _send_version,
        _one_new_version,
    ),
)


@pytest.fixture(name="operation", params=_OPERATIONS, ids=[operation.name for operation in _OPERATIONS])
def _operation(request: pytest.FixtureRequest) -> _Operation:
    return request.param


def _api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, reclaim_age: timedelta | None) -> AccountApi:
    """Return the API over a SQLite store, with ``reclaim_age`` or the default reclaim age."""
    root = tmp_path.resolve()
    records = (
        SQLiteRunStore(root / "product-records.sqlite3")
        if reclaim_age is None
        else SQLiteRunStore(root / "product-records.sqlite3", receipt_reclaim_age=reclaim_age)
    )
    projection = ProductProjection(records, FileArtifactStore(root / "artifacts"))
    return build_account_api(tmp_path, monkeypatch, projection=projection)


class _Receipts:
    """Records the receipt that the request reserved, to read its state after a stop."""

    def __init__(self, api: AccountApi, monkeypatch: pytest.MonkeyPatch) -> None:
        self._api = api
        self.reserved: MutationReceipt | None = None
        reserve = api.store.reserve_mutation

        def recording_reserve(receipt: MutationReceipt, **arguments: Any) -> tuple[MutationReceipt, bool]:  # noqa: ANN401
            stored, created = reserve(receipt, **arguments)
            self.reserved = stored
            return stored, created

        monkeypatch.setattr(api.store, "reserve_mutation", recording_reserve)

    def current(self) -> MutationReceipt:
        """Return the receipt as the store holds it now."""
        assert self.reserved is not None
        found = self._api.store.lookup_mutation(self.reserved.actor, self.reserved.key_digest).value
        assert found is not None
        return found


def _accepted_events(api: AccountApi, event_type: str) -> int:
    return sum(1 for event in api.events() if event.event_type == event_type and event.outcome == "accepted")


def _stop(*_arguments: Any, **_keywords: Any) -> Any:  # noqa: ANN401
    raise ProcessStop


def _assert_answered(response: Response, operation: _Operation) -> None:
    assert response.status_code == 201, response.text
    assert response.json()["version"]["registry_version"] == (1 if operation.name == "register" else 2)


def _assert_one_acceptance(api: AccountApi, operation: _Operation) -> None:
    assert _accepted_events(api, operation.event_type) == 1
    assert _accepted_events(api, CONFIG_VERSION_RETRIEVED) == 0


def test_interrupted_configuration_request_after_the_commit_returns_the_stored_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """The process stops after the commit, before the HTTP answer: the retry returns the stored answer."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    config_id = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    write = getattr(api.store, operation.method)

    def write_then_stop(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        write(*arguments, **keywords)
        raise ProcessStop

    monkeypatch.setattr(api.store, operation.method, write_then_stop)
    with killed_process(api.store), pytest.raises(ProcessStop):
        operation.send(api, config_id)
    monkeypatch.setattr(api.store, operation.method, write)
    assert receipts.current().state == "accepted"
    assert receipts.current().response_status == 201

    retry = operation.send(api, config_id)

    _assert_answered(retry, operation)
    assert retry.json() == receipts.current().response_body
    assert operation.made(api)
    _assert_one_acceptance(api, operation)


def test_interrupted_configuration_request_inside_the_transaction_saves_nothing_and_the_retry_makes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """The process stops inside the transaction, after the write: nothing is saved, the receipt stays claimed."""
    api = _api(tmp_path, monkeypatch, reclaim_age=timedelta(0))
    config_id = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    build_event = config_routes.config_event

    def stop_at_the_acceptance(**arguments: Any) -> Any:  # noqa: ANN401
        if arguments["outcome"] == "accepted":
            raise ProcessStop
        return build_event(**arguments)

    monkeypatch.setattr(config_routes, "config_event", stop_at_the_acceptance)
    with killed_process(api.store), pytest.raises(ProcessStop):
        operation.send(api, config_id)
    monkeypatch.setattr(config_routes, "config_event", build_event)

    assert not operation.made(api)
    assert _accepted_events(api, operation.event_type) == 0
    assert receipts.current().state == "processing"

    retry = operation.send(api, config_id)

    _assert_answered(retry, operation)
    assert operation.made(api)
    _assert_one_acceptance(api, operation)
    assert receipts.current().state == "accepted"


def test_interrupted_configuration_request_after_the_claim_and_the_retry_makes_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """The process stops after the claim, before the write: after the reclaim age the retry runs as a first attempt."""
    api = _api(tmp_path, monkeypatch, reclaim_age=timedelta(0))
    config_id = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    write = getattr(api.store, operation.method)

    monkeypatch.setattr(api.store, operation.method, _stop)
    with killed_process(api.store), pytest.raises(ProcessStop):
        operation.send(api, config_id)
    monkeypatch.setattr(api.store, operation.method, write)
    assert receipts.current().state == "processing"

    retry = operation.send(api, config_id)

    _assert_answered(retry, operation)
    assert operation.made(api)
    _assert_one_acceptance(api, operation)


def test_interrupted_configuration_request_in_progress_is_refused_before_the_reclaim_age(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """With the default reclaim age, a retry right after a stop finds the request in progress."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    config_id = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    write = getattr(api.store, operation.method)

    monkeypatch.setattr(api.store, operation.method, _stop)
    with killed_process(api.store), pytest.raises(ProcessStop):
        operation.send(api, config_id)
    monkeypatch.setattr(api.store, operation.method, write)
    assert receipts.reserved is not None
    first = receipts.reserved.receipt_id

    retry = operation.send(api, config_id)

    assert retry.status_code == 409, retry.text
    error = retry.json()["error"]
    assert error["code"] == "idempotency-in-progress"
    assert error["mutation_id"] == first
    assert not operation.made(api)


def test_interrupted_configuration_request_with_a_late_commit_after_a_reclaim_is_refused_and_keeps_the_second_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """A first attempt is reclaimed before its transaction: its commit fails, and the second claim stays."""
    api = _api(tmp_path, monkeypatch, reclaim_age=timedelta(0))
    config_id = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    write = getattr(api.store, operation.method)
    second_claims: list[str | None] = []

    def reclaim_then_write(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401
        assert receipts.reserved is not None
        second_claims.append(api.store.claim_mutation(receipts.reserved.receipt_id))
        return write(*arguments, **keywords)

    monkeypatch.setattr(api.store, operation.method, reclaim_then_write)

    late = operation.send(api, config_id)

    assert late.status_code == 409, late.text
    error = late.json()["error"]
    assert error["code"] == "idempotency-in-progress"
    assert receipts.reserved is not None
    assert error["mutation_id"] == receipts.reserved.receipt_id
    (second_claim,) = second_claims
    assert second_claim is not None
    current = receipts.current()
    assert (current.state, current.updated_at.isoformat(timespec="microseconds")) == ("processing", second_claim)
    assert not operation.made(api)
    assert _accepted_events(api, operation.event_type) == 0

    monkeypatch.setattr(api.store, operation.method, write)
    retry = operation.send(api, config_id)

    _assert_answered(retry, operation)
    assert operation.made(api)
    _assert_one_acceptance(api, operation)


def test_configuration_request_that_fails_with_a_storage_error_releases_its_receipt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """A `503` in a live process releases the receipt, so the retry runs at once (research R4)."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    config_id = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    write = getattr(api.store, operation.method)

    def fail(*_arguments: Any, **_keywords: Any) -> Any:  # noqa: ANN401
        message = "the disk is full"
        raise OSError(message)

    monkeypatch.setattr(api.store, operation.method, fail)
    refused = operation.send(api, config_id)
    monkeypatch.setattr(api.store, operation.method, write)

    assert refused.status_code == 503, refused.text
    assert receipts.current().state == "reserved"

    retry = operation.send(api, config_id)

    _assert_answered(retry, operation)
    assert operation.made(api)
    _assert_one_acceptance(api, operation)


class _Stopped(BaseException):
    """Stands in for a stop that is not an `Exception` and not a kill, such as a cancellation."""


def _stopped(*_arguments: Any, **_keywords: Any) -> Any:  # noqa: ANN401
    raise _Stopped


def test_stopped_configuration_request_releases_its_receipt_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    """A stop that is not an `Exception` releases the receipt: the retry runs before the reclaim age (FR-003)."""
    api = _api(tmp_path, monkeypatch, reclaim_age=None)
    config_id = operation.prepare(api)
    receipts = _Receipts(api, monkeypatch)
    write = getattr(api.store, operation.method)

    monkeypatch.setattr(api.store, operation.method, _stopped)
    with pytest.raises(_Stopped):
        operation.send(api, config_id)
    monkeypatch.setattr(api.store, operation.method, write)
    assert receipts.current().state == "reserved"

    retry = operation.send(api, config_id)

    _assert_answered(retry, operation)
    assert operation.made(api)
    _assert_one_acceptance(api, operation)
