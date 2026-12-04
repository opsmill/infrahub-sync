"""The activation of a kept adapter version (spec 031, T136, FR-055, FR-056, SC-011; contracts/http-api.md).

``POST /adapters/{name}/activate`` makes a kept version active: an earlier one, a newer one, or a
version that a start added. It validates the configurations whose source names the adapter and
answers the warning, as an install does. It checks the stored row against this Sync release before
the transaction, reads no object of the object store and no address outside the deployment, and
writes ``adapter.activated``, or ``adapter.activation_refused`` with the code in ``cause``.

The adapter files are built in memory: their objects are stored by the install helper, so each
version is kept.
"""

from __future__ import annotations

import socket
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from infrahub_sync.configuration import ConfigurationPackage
from infrahub_sync.product_store import NewAdapterVersion
from tests.adapter_files.archives import adapter_members, zip_bytes
from tests.product_store.sample_adapters import install_adapter_file, libraries_requiring, sample_package_data
from tests.service.account_api import AccountApi, build_account_api

if TYPE_CHECKING:
    from pathlib import Path

    from httpx import Response

    from infrahub_sync.product_store import AuditEvent

ACTIVATED = "infrahub_sync.adapter.activated"
REFUSED = "infrahub_sync.adapter.activation_refused"
REASON = "1.1.0 breaks sample-prod"
_keys = iter(range(1_000_000))


@pytest.fixture(name="api")
def _api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AccountApi:
    return build_account_api(tmp_path, monkeypatch)


def _file(version: str, **changes: object) -> bytes:
    return zip_bytes(adapter_members(version=version, **changes))


def _install(api: AccountApi, *versions: str, **changes: object) -> None:
    """Install versions of the test adapter in this order; the last one is the active version."""
    for version in versions:
        install_adapter_file(api.store, _file(version, **changes))


def _activate(  # noqa: PLR0913 - one argument for each part of the request that a case changes.
    api: AccountApi,
    version: str,
    *,
    reason: str = REASON,
    check: bool = False,
    account: str = "root",
    key: str | None = None,
) -> Response:
    headers = {**api.token_headers(account), "Idempotency-Key": key or f"activate-{next(_keys)}"}
    body: dict[str, Any] = {"version": version, "reason": reason}
    if check:
        body["check"] = True
    return api.client.post("/adapters/sample/activate", headers=headers, json=body)


def _active(api: AccountApi) -> str | None:
    active = api.store.read_active_version("sample")
    return None if active is None else active.adapter_version


def _events(api: AccountApi, event_type: str) -> list[AuditEvent]:
    return [event for event in api.events() if event.event_type == event_type]


def _error(response: Response) -> dict[str, Any]:
    return response.json()["error"]


# --- An accepted activation -------------------------------------------------------------------------


def test_an_administrator_activates_an_earlier_kept_version(api: AccountApi) -> None:
    _install(api, "1.0.0", "1.1.0")

    response = _activate(api, "1.0.0")

    assert response.status_code == 200, response.text
    body = response.json()
    row = api.store.read_adapter_version("sample", "1.0.0")
    assert row is not None
    assert body == {
        "adapter": {"name": "sample", "version": "1.0.0", "sha256": row.sha256},
        "previous_version": "1.1.0",
        "check": False,
        "history_id": body["history_id"],
        "configurations_not_valid": [],
        "summary": {"validated": 0, "not_valid": 0},
        "libraries_checked": True,
        "reserved_name_override": False,
    }
    assert _active(api) == "1.0.0"
    (entry,) = [item for item in api.store.read_adapter_history("sample").items if item.action == "activate"]
    assert (entry.history_id, entry.action, entry.actor, entry.reason, entry.source_kind) == (
        body["history_id"],
        "activate",
        api.identifier("root"),
        REASON,
        "file",
    )
    (event,) = _events(api, ACTIVATED)
    assert (event.actor, event.operation, event.reason, event.outcome) == (
        api.identifier("root"),
        "adapter-activate",
        REASON,
        "accepted",
    )
    assert event.details is not None
    assert (event.details.adapter_version, event.details.from_adapter_version, event.details.sha256) == (
        "1.0.0",
        "1.1.0",
        row.sha256,
    )


def test_an_activation_warns_with_the_configurations_that_are_not_valid_and_makes_the_version_active(
    api: AccountApi,
) -> None:
    _install(api, "1.0.0", allowed_settings=["records_path", "encoding"])
    package = sample_package_data("sample-prod", encoding="setting-value-marker-61b2")
    config = api.store.create_configuration(ConfigurationPackage.model_validate(package))
    _install(api, "1.1.0", allowed_settings=["records_path", "encoding"])
    _install(api, "1.2.0")
    api.store.activate_adapter_version("sample", "1.1.0", actor=api.identifier("root"), reason="back")

    response = _activate(api, "1.2.0")

    assert response.status_code == 200, response.text
    assert "setting-value-marker-61b2" not in response.text
    (item,) = response.json()["configurations_not_valid"]
    assert item["config_id"] == config.config_id
    assert [finding["code"] for finding in item["findings"]] == ["undeclared-setting"]
    assert response.json()["summary"] == {"validated": 1, "not_valid": 1}
    assert _active(api) == "1.2.0"
    (event,) = [
        event for event in _events(api, ACTIVATED) if event.details and event.details.adapter_version == "1.2.0"
    ]
    assert event.details is not None
    assert event.details.invalid_configurations == 1


def test_a_check_answers_the_warning_and_changes_nothing(api: AccountApi) -> None:
    _install(api, "1.0.0", "1.1.0")
    history = api.store.read_adapter_history("sample").items

    response = _activate(api, "1.0.0", check=True)

    assert response.status_code == 200, response.text
    assert (response.json()["check"], response.json()["history_id"]) == (True, None)
    assert _active(api) == "1.1.0"
    assert api.store.read_adapter_history("sample").items == history
    assert _events(api, ACTIVATED) == []


def test_a_repeat_with_the_same_key_returns_the_stored_answer(api: AccountApi) -> None:
    _install(api, "1.0.0", "1.1.0")

    first = _activate(api, "1.0.0", key="one-key")
    again = _activate(api, "1.0.0", key="one-key")
    other = _activate(api, "1.1.0", key="one-key")

    assert (first.status_code, again.status_code) == (200, 200)
    assert again.json() == first.json()
    assert (other.status_code, _error(other)["code"]) == (409, "idempotency-conflict")
    assert len(_events(api, ACTIVATED)) == 1


# --- No object and no address outside the deployment (SC-011) ---------------------------------------


class _NoObjectStore:
    """An object store that fails the test at any call."""

    def __getattr__(self, name: str) -> Any:  # noqa: ANN401
        pytest.fail(f"the activation called the object store: {name}")


def test_an_activation_reads_no_object_and_no_address_outside_the_deployment(
    api: AccountApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install(api, "1.0.0", "1.1.0")
    monkeypatch.setattr(api.store, "_artifacts", _NoObjectStore())
    for name in ("read_adapter_file", "put_adapter_file", "delete_adapter_file"):
        monkeypatch.setattr(api.store, name, lambda *_arguments, _name=name, **_named: pytest.fail(_name))

    def no_network(*_arguments: object, **_named: object) -> None:
        pytest.fail("the activation opened a network connection")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)

    response = _activate(api, "1.0.0")

    assert response.status_code == 200, response.text
    assert _active(api) == "1.0.0"


# --- One refusal for each code; nothing changes --------------------------------------------------------


def _refused(
    api: AccountApi, response: Response, status: int, code: str, *, cause: str | None = None
) -> dict[str, Any]:
    """Check a refusal: its answer, no change of the active version, and one refusal event with its cause.

    The cause is the code of the refusal, or ``cause`` when the event names another fact.
    """
    assert (response.status_code, _error(response)["code"]) == (status, code), response.text
    assert _active(api) == "1.1.0"
    assert _events(api, ACTIVATED) == []
    (event,) = _events(api, REFUSED)
    assert event.details is not None
    assert event.details.cause == (cause or code)
    return _error(response)


@pytest.mark.parametrize("version", ["9.9.9", "not a version"])
def test_a_version_that_does_not_exist_is_refused_with_404(api: AccountApi, version: str) -> None:
    _install(api, "1.0.0", "1.1.0")

    _refused(api, _activate(api, version), 404, "adapter-version-not-found")


def test_a_version_whose_file_was_removed_is_refused_with_409_adapter_version_not_kept(api: AccountApi) -> None:
    _install(api, "1.0.0", "1.1.0")
    api.store.remove_adapter_version("sample", "1.0.0", actor=api.identifier("root"))

    error = _refused(api, _activate(api, "1.0.0"), 409, "adapter-version-not-kept")

    assert "install" in error["message"]


def test_the_active_version_is_refused_with_409_adapter_version_active(api: AccountApi) -> None:
    _install(api, "1.0.0", "1.1.0")

    _refused(api, _activate(api, "1.1.0"), 409, "adapter-version-active")


def _register_version(api: AccountApi, version: str, **changes: Any) -> None:  # noqa: ANN401
    """Record a kept version that an earlier Sync release installed, with the stated row values."""
    row = api.store.read_adapter_version("sample", "1.1.0")
    assert row is not None
    fields = row.model_dump(include=set(NewAdapterVersion.model_fields))
    fields.update({"adapter_version": version, "sha256": "e" * 64, **changes})
    api.store.register_adapter_version(NewAdapterVersion.model_validate(fields), actor=api.identifier("root"))


def test_a_version_that_does_not_support_this_sync_version_is_refused_with_its_findings(api: AccountApi) -> None:
    _install(api, "1.0.0", "1.1.0")
    _register_version(api, "0.9.0", sync_versions="<1")

    error = _refused(api, _activate(api, "0.9.0"), 422, "adapter-sync-version-unsupported")

    assert [finding["code"] for finding in error["details"]["findings"]] == ["adapter-sync-version-unsupported"]
    assert all(finding["message"] for finding in error["details"]["findings"])


def test_a_version_whose_library_this_release_does_not_provide_is_refused_with_its_findings(api: AccountApi) -> None:
    _install(api, "1.0.0", "1.1.0")
    _register_version(api, "0.8.0", libraries=libraries_requiring("httpx<0.0.1", "a-library-that-nothing-provides"))

    error = _refused(api, _activate(api, "0.8.0"), 422, "adapter-library-version")

    assert {finding["code"] for finding in error["details"]["findings"]} == {
        "adapter-library-version",
        "adapter-library-missing",
    }


def test_a_reason_that_holds_a_token_is_refused_and_not_recorded(api: AccountApi) -> None:
    _install(api, "1.0.0", "1.1.0")
    token = api.token("root")

    response = _activate(api, "1.0.0", reason=f"see {token}")

    _refused(api, response, 422, "secret-parameter-refused")
    assert token not in api.stored_text()


def test_an_account_that_is_not_an_administrator_is_refused_with_403(api: AccountApi) -> None:
    _install(api, "1.0.0", "1.1.0")

    # The event names the permission that the account does not hold, as every refusal of a permission does.
    _refused(api, _activate(api, "1.0.0", account="alice"), 403, "forbidden", cause="manage-adapters")
