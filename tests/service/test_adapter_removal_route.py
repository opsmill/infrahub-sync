"""``DELETE /adapters/{name}/versions/{version}`` (spec 031, contracts/http-api.md; FR-042 to FR-044).

The answer of a removal, the refusal of the active version (``409 adapter-version-active``), a
removal and an activation of one version at the same moment, the required reason, the refusal for
an account that is not an administrator, the receipt of the request, and what stays readable
afterwards: an earlier run still shows its adapter name, version and checksum, an earlier
configuration version still shows the adapter version that it was validated with, and a run in
progress ends as it would have.

The adapter files are the built files of the test adapter ``sample``, so each registered version
has an object in the object store of the test.

Covered elsewhere and not repeated here: registering the same file again after a removal answers
``201`` (``test_adapter_registration.py``), and a start does not register again a version of the
image that was removed (``test_bootstrap_adapters.py``); both remove through the product store.
"""

from __future__ import annotations

import sys
import threading
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

from infrahub_sync.configuration import ConfigurationPackage
from infrahub_sync.product_store import (
    AdapterAction,
    AdapterFileStoreError,
    AdapterFileUnavailableError,
    AdapterVersionNotKeptError,
)
from infrahub_sync.service import flow as service_flow
from infrahub_sync.service.events import ADAPTER_REMOVAL_REFUSED, ADAPTER_REMOVED
from tests.helpers.stored_credentials import create_stored_credential_names
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    T0,
    install_adapter_file,
    register_adapter_file,
    sample_package_data,
)
from tests.service import test_flow_adapter_loading as flow_tests
from tests.service.account_api import AccountApi, build_account_api
from tests.service.test_flow_adapter_loading import _DESTINATION_CREDENTIAL, Site, _flow

if TYPE_CHECKING:
    from httpx import Response

    from infrahub_sync.product_store import AdapterVersion, AuditEvent

_REASON = "the version has a defect"
_ROUNDS = 4
_keys = iter(range(1_000_000))

# The fixtures of the flow tests: a site whose worker reads a stand-in destination, and a throwaway Prefect backend.
flow_site = flow_tests.site
prefect_harness = flow_tests.prefect_harness


@pytest.fixture(name="api")
def _api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AccountApi:
    return build_account_api(tmp_path, monkeypatch)


@pytest.fixture(name="files")
def _files(sample_adapter_files: dict[str, Path]) -> dict[str, Path]:
    return sample_adapter_files


def _remove(
    api: AccountApi,
    version: str = "1.0.0",
    *,
    account: str = "root",
    key: str | None = None,
    reason: str | None = _REASON,
) -> Response:
    headers = {**api.token_headers(account), "Idempotency-Key": key or f"adapter-remove-{next(_keys)}"}
    params = {} if reason is None else {"reason": reason}
    return api.client.delete(f"/adapters/{SAMPLE}/versions/{version}", headers=headers, params=params)


def _configuration(api: AccountApi, name: str = "sample-prod") -> str:
    """Register a configuration whose source names the test adapter; it uses the newest registered version."""
    package = ConfigurationPackage.model_validate(sample_package_data(name))
    return api.store.create_configuration(package, registered_by=ADMIN).config_id


def _row(api: AccountApi, version: str) -> AdapterVersion:
    found = api.store.read_adapter_version(SAMPLE, version)
    assert found is not None
    return found


def _has_file(api: AccountApi, row: AdapterVersion) -> bool:
    try:
        api.store.read_adapter_file(
            row.adapter_name, row.adapter_version, row.sha256, size_bytes=row.size_bytes, limit=row.size_bytes
        )
    except AdapterFileUnavailableError:
        return False
    return True


def _events(api: AccountApi, event_type: str) -> list[AuditEvent]:
    return [event for event in api.events() if event.event_type == event_type]


def _error(response: Response, status: int) -> dict[str, Any]:
    assert response.status_code == status, response.text
    return response.json()["error"]


def _refused(api: AccountApi, response: Response, status: int, code: str) -> dict[str, Any]:
    """Check the refusal, that it was recorded with its code and its reason, and that nothing was removed."""
    error = _error(response, status)
    assert error["code"] == code
    refusals = [
        event for event in _events(api, ADAPTER_REMOVAL_REFUSED) if event.details and event.details.cause == code
    ]
    assert [(event.operation, event.outcome, event.reason) for event in refusals] == [
        ("adapter-remove", "rejected", _REASON)
    ]
    assert _events(api, ADAPTER_REMOVED) == []
    return error


def _activate(api: AccountApi, version: str, hour: int) -> AdapterAction:
    """Make a kept version active through the product store."""
    return api.store.activate_adapter_version(
        SAMPLE, version, actor=api.identifier("root"), reason="activate", now=T0 + timedelta(hours=hour)
    )


# --- A removal --------------------------------------------------------------------------------------


def test_a_removal_answers_the_version_with_the_state_removed(api: AccountApi, files: dict[str, Path]) -> None:
    registered = register_adapter_file(api.store, files["1.0.0"])
    headers = api.token_headers("root")
    before = api.client.get(f"/adapters/{SAMPLE}/versions/1.0.0", headers=headers).json()

    response = _remove(api)

    assert response.status_code == 200, response.text
    expected = {key: value for key, value in before.items() if key != "declaration"}
    assert response.json() == {**expected, "state": "removed", "kept": False}
    # The row stays, and the read route returns it. The adapter lists it with its versions, as not kept.
    shown = api.client.get(f"/adapters/{SAMPLE}/versions/1.0.0", headers=headers)
    assert (shown.status_code, shown.json()["state"]) == (200, "removed")
    assert shown.json()["declaration"] == before["declaration"]
    (item,) = api.client.get("/adapters", headers=headers).json()["items"]
    assert (item["name"], item["kept_versions"], item["active"]) == (SAMPLE, [], None)
    versions = api.client.get(f"/adapters/{SAMPLE}", headers=headers).json()["versions"]
    assert [(item["version"], item["state"]) for item in versions] == [("1.0.0", "removed")]
    # The object of the adapter file is deleted.
    assert not _has_file(api, registered)


def test_a_removal_writes_one_event_with_the_reason_and_the_checksum(api: AccountApi, files: dict[str, Path]) -> None:
    registered = register_adapter_file(api.store, files["1.0.0"])

    assert _remove(api).status_code == 200

    (event,) = _events(api, ADAPTER_REMOVED)
    assert (event.actor, event.operation, event.reason, event.outcome) == (
        api.identifier("root"),
        "adapter-remove",
        _REASON,
        "accepted",
    )
    assert {(item.kind, item.id) for item in event.related} == {
        ("account", api.identifier("root")),
        ("adapter_version", "sample@1.0.0"),
    }
    assert event.details is not None
    assert (event.details.adapter_version, event.details.sha256) == ("1.0.0", registered.sha256)
    assert _events(api, ADAPTER_REMOVAL_REFUSED) == []


def test_removing_a_removed_version_answers_200_and_changes_nothing(api: AccountApi, files: dict[str, Path]) -> None:
    register_adapter_file(api.store, files["1.0.0"])
    first = _remove(api)
    removed = _row(api, "1.0.0")

    again = _remove(api, reason="a second request")

    assert (first.status_code, again.status_code) == (200, 200)
    assert again.json() == first.json()
    assert _row(api, "1.0.0") == removed
    assert len(_events(api, ADAPTER_REMOVED)) == 1
    assert _events(api, ADAPTER_REMOVAL_REFUSED) == []


def test_an_object_that_cannot_be_deleted_still_answers_the_removed_version(
    api: AccountApi, files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    registered = register_adapter_file(api.store, files["1.0.0"])

    def refuse(*_arguments: str) -> None:
        raise AdapterFileStoreError

    monkeypatch.setattr(api.store, "delete_adapter_file", refuse)

    response = _remove(api)

    assert response.status_code == 200, response.text
    assert response.json()["state"] == "removed"
    assert _row(api, "1.0.0").state == "removed"
    assert len(_events(api, ADAPTER_REMOVED)) == 1
    monkeypatch.undo()
    # The object is left in the object store; no answer names it.
    assert _has_file(api, registered)


# --- The active version ----------------------------------------------------------------------------


def test_the_active_version_answers_409_and_names_the_ways_to_change_it(
    api: AccountApi, files: dict[str, Path]
) -> None:
    installed = install_adapter_file(api.store, files["1.0.0"]).version
    assert installed is not None

    error = _refused(api, _remove(api), 409, "adapter-version-active")

    assert "adapters activate" in error["message"]
    assert "install" in error["message"]
    # Nothing changed: the row, the object and the active version.
    assert _row(api, "1.0.0") == installed
    assert _has_file(api, installed)
    active = api.store.read_active_version(SAMPLE)
    assert active is not None
    assert active.adapter_version == "1.0.0"


def test_a_refused_key_is_accepted_after_another_version_is_activated(api: AccountApi, files: dict[str, Path]) -> None:
    install_adapter_file(api.store, files["1.0.0"])
    install_adapter_file(api.store, files["1.1.0"], now=T0 + timedelta(hours=1))
    # A configuration validated with 1.1.0 does not keep it from being removed once it is not active.
    _configuration(api)
    assert _error(_remove(api, "1.1.0", key="adapter-remove-active"), 409)["code"] == "adapter-version-active"

    _activate(api, "1.0.0", 2)

    # The refusal released the receipt: the same key is accepted now.
    removed = _remove(api, "1.1.0", key="adapter-remove-active")
    assert (removed.status_code, removed.json()["state"]) == (200, "removed")
    assert len(_events(api, ADAPTER_REMOVED)) == 1
    entries = api.store.read_adapter_history(SAMPLE).items
    assert [(entry.adapter_version, entry.file_kept) for entry in entries] == [
        ("1.0.0", True),
        ("1.1.0", False),
        ("1.0.0", True),
    ]


def _activation_and_removal_at_once(api: AccountApi, hour: int) -> tuple[AdapterAction | None, Response]:
    """Activate 1.0.0 through the store and remove it through the route at the same moment.

    The activation is ``None`` when it was refused because the file of the version was removed.
    """
    barrier = threading.Barrier(2)
    activations: list[AdapterAction | None] = []
    removals: list[Response] = []

    def activate() -> None:
        barrier.wait(timeout=30)
        try:
            activations.append(_activate(api, "1.0.0", hour))
        except AdapterVersionNotKeptError:
            activations.append(None)

    def remove() -> None:
        barrier.wait(timeout=30)
        removals.append(_remove(api, "1.0.0"))

    threads = [threading.Thread(target=activate), threading.Thread(target=remove)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)
    (activation,) = activations
    (removal,) = removals
    return activation, removal


def test_a_removal_and_an_activation_of_one_version_at_the_same_moment_never_both_succeed(
    api: AccountApi, files: dict[str, Path]
) -> None:
    install_adapter_file(api.store, files["1.0.0"])
    install_adapter_file(api.store, files["1.1.0"], now=T0 + timedelta(hours=1))

    for round_number in range(_ROUNDS):
        hour = 2 + 2 * round_number
        activation, removal = _activation_and_removal_at_once(api, hour)

        active = api.store.read_active_version(SAMPLE)
        assert active is not None
        if activation is not None:
            # The activation committed first: the removal found the version active.
            assert _error(removal, 409)["code"] == "adapter-version-active"
            assert (_row(api, "1.0.0").state, active.adapter_version) == ("registered", "1.0.0")
        else:
            # The removal committed first: the activation found the file removed.
            assert removal.status_code == 200, removal.text
            assert (_row(api, "1.0.0").state, active.adapter_version) == ("removed", "1.1.0")
            install_adapter_file(api.store, files["1.0.0"], now=T0 + timedelta(hours=hour + 1))
        assert _has_file(api, _row(api, active.adapter_version))
        # The next round starts with 1.1.0 active and 1.0.0 kept.
        _activate(api, "1.1.0", hour + 1)


def test_a_version_that_does_not_exist_answers_404(api: AccountApi, files: dict[str, Path]) -> None:
    register_adapter_file(api.store, files["1.0.0"])

    _refused(api, _remove(api, "9.9.9"), 404, "adapter-version-not-found")

    assert _row(api, "1.0.0").state == "registered"


@pytest.mark.parametrize(
    ("path_text", "raw"),
    [("not-a-version", "not-a-version"), ("%1B%5B31mx%0Ay", "\x1b[31mx\ny"), ("a%00b", "a\x00b")],
    ids=["not-a-version", "control-characters", "nul"],
)
def test_a_text_that_is_not_a_version_answers_404_and_records_nothing(
    api: AccountApi, files: dict[str, Path], caplog: pytest.LogCaptureFixture, path_text: str, raw: str
) -> None:
    """The raw text reaches no receipt, no audit event and no log line (spec 031, review finding)."""
    register_adapter_file(api.store, files["1.0.0"])
    before = len(api.events())
    key = f"adapter-remove-raw-{next(_keys)}"

    with caplog.at_level("DEBUG"):
        refused = _remove(api, path_text, key=key)

    assert _error(refused, 404)["code"] == "adapter-version-not-found"
    assert len(api.events()) == before
    # The test client logs the request it sends; only the records of the Sync API count.
    server = [record for record in caplog.records if record.name != "httpx"]
    assert all(raw not in record.getMessage() and raw not in str(record.__dict__) for record in server)
    # No receipt holds the key: the same key removes the version afterwards.
    removed = _remove(api, key=key)
    assert (removed.status_code, removed.json()["state"]) == (200, "removed")


# --- The reason, the rights and the receipt ---------------------------------------------------------


@pytest.mark.parametrize("reason", [None, "", " padded ", "a\x00b", "x" * 513])
def test_a_removal_without_an_accepted_reason_is_refused(
    api: AccountApi, files: dict[str, Path], reason: str | None
) -> None:
    register_adapter_file(api.store, files["1.0.0"])

    response = _remove(api, reason=reason)

    assert _error(response, 422)["code"] == "request-invalid"
    assert _row(api, "1.0.0").state == "registered"
    assert _events(api, ADAPTER_REMOVED) == []


def test_a_reason_that_holds_a_token_prefix_is_refused_and_not_recorded(
    api: AccountApi, files: dict[str, Path]
) -> None:
    register_adapter_file(api.store, files["1.0.0"])
    token = api.token("root")

    response = _remove(api, reason=f"see {token}")

    assert _error(response, 422)["code"] == "secret-parameter-refused"
    assert _row(api, "1.0.0").state == "registered"
    (event,) = api.refusals("refused-secret-parameter")
    assert (event.event_type, event.operation, event.reason) == (ADAPTER_REMOVAL_REFUSED, "adapter-remove", None)
    assert token not in api.stored_text()


def test_an_account_that_is_not_an_administrator_answers_403_and_the_refusal_is_recorded(
    api: AccountApi, files: dict[str, Path]
) -> None:
    registered = register_adapter_file(api.store, files["1.0.0"])

    response = _remove(api, account="alice")

    assert _error(response, 403)["code"] == "forbidden"
    assert _row(api, "1.0.0") == registered
    assert _has_file(api, registered)
    (event,) = api.refusals("refused-authorization")
    assert (event.event_type, event.operation, event.actor) == (
        ADAPTER_REMOVAL_REFUSED,
        "adapter-remove",
        api.identifier("alice"),
    )


def test_a_request_without_an_idempotency_key_is_refused(api: AccountApi, files: dict[str, Path]) -> None:
    register_adapter_file(api.store, files["1.0.0"])

    response = api.client.delete(
        f"/adapters/{SAMPLE}/versions/1.0.0", headers=api.token_headers("root"), params={"reason": _REASON}
    )

    assert response.status_code in {400, 422}, response.text
    assert _row(api, "1.0.0").state == "registered"


def test_the_same_key_returns_the_stored_answer_and_another_request_is_a_conflict(
    api: AccountApi, files: dict[str, Path]
) -> None:
    register_adapter_file(api.store, files["1.0.0"])
    register_adapter_file(api.store, files["1.1.0"])
    first = _remove(api, key="adapter-remove-once")

    again = _remove(api, key="adapter-remove-once")
    other_reason = _remove(api, key="adapter-remove-once", reason="another reason")
    other_version = _remove(api, "1.1.0", key="adapter-remove-once")

    assert (first.status_code, again.status_code) == (200, 200)
    assert again.json() == first.json()
    assert _error(other_reason, 409)["code"] == "idempotency-conflict"
    assert _error(other_version, 409)["code"] == "idempotency-conflict"
    assert _row(api, "1.1.0").state == "registered"
    assert len(_events(api, ADAPTER_REMOVED)) == 1


def test_the_openapi_document_declares_the_removal_with_its_reason_and_its_refusals(api: AccountApi) -> None:
    openapi = api.client.get("/openapi.json").json()

    removal = openapi["paths"]["/adapters/{name}/versions/{version}"]["delete"]
    reason = next(parameter for parameter in removal["parameters"] if parameter["name"] == "reason")
    assert (reason["in"], reason["required"]) == ("query", True)
    assert {"200", "401", "403", "404", "409", "422"} <= set(removal["responses"])
    assert removal["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/AdapterVersionResource"
    }


# --- What stays readable after a removal (FR-044) ---------------------------------------------------


def _site_of(api: AccountApi, site: Site) -> Site:
    """Return the site of the flow tests over the product store of the API."""
    site.projection = api.store
    create_stored_credential_names(api.store, _DESTINATION_CREDENTIAL)
    return site


def _run_adapter(api: AccountApi, run_id: str) -> dict[str, Any] | None:
    response = api.client.get(f"/runs/{run_id}", headers=api.token_headers("root"))
    assert response.status_code == 200, response.text
    return response.json()["adapter"]


@pytest.mark.usefixtures("prefect_harness")
def test_an_earlier_run_and_an_earlier_configuration_version_still_show_the_removed_adapter_version(
    api: AccountApi,
    flow_site: Site,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site = _site_of(api, flow_site)
    site.register("1.0.0")
    version = site.configuration()
    checksum = _row(api, "1.0.0").sha256
    assert _flow(site, monkeypatch, version, "run-earlier").is_completed()
    expected = {"name": SAMPLE, "version": "1.0.0", "sha256": checksum}
    assert _run_adapter(api, "run-earlier") == expected
    # An install of 1.1.0 makes it the active version, so 1.0.0 can be removed.
    site.register("1.1.0")

    assert _remove(api).status_code == 200

    headers = api.token_headers("root")
    assert _run_adapter(api, "run-earlier") == expected
    listed = {item["run_id"]: item["adapter"] for item in api.client.get("/runs", headers=headers).json()["items"]}
    assert listed["run-earlier"] == expected
    shown = api.client.get(f"/configs/{version.config_id}/versions/1", headers=headers)
    assert shown.status_code == 200, shown.text
    assert shown.json()["validated_with"] == [
        {"name": SAMPLE, "version": "1.0.0"},
        {"name": SAMPLE, "version": "1.1.0"},
    ]
    assert api.client.get(f"/configs/{version.config_id}", headers=headers).json()["adapter"] == {
        "name": SAMPLE,
        "version": "1.1.0",
    }


@pytest.mark.usefixtures("prefect_harness")
def test_a_run_in_progress_ends_as_it_would_have_when_its_adapter_version_is_removed(
    api: AccountApi,
    flow_site: Site,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The process of the run unpacked its own copy, so the removal of the object does not reach it."""
    site = _site_of(api, flow_site)
    site.register("1.0.0", "1.1.0")
    version = site.configuration()
    # 1.1.0 is the active version. The run loads it, then the administrator activates 1.0.0
    # and removes 1.1.0, before the run reads its source.
    removed: list[int] = []
    load = service_flow.load_registered_adapter

    def load_then_remove(*arguments: Any, **named: Any) -> Any:  # noqa: ANN401
        loaded = load(*arguments, **named)
        if loaded is not None and not removed:
            api.store.activate_adapter_version(SAMPLE, "1.0.0", actor=ADMIN, reason="back to 1.0.0")
            removed.append(_remove(api, "1.1.0").status_code)
        return loaded

    monkeypatch.setattr(service_flow, "load_registered_adapter", load_then_remove)
    row = _row(api, "1.1.0")

    state = _flow(site, monkeypatch, version, "run-in-progress")

    assert removed == [200]
    assert (_row(api, "1.1.0").state, _has_file(api, row)) == ("removed", False)
    # The run read its two records with the classes that it had loaded, and completed.
    assert state.is_completed(), state.message
    stored = api.store.lookup_run("run-in-progress").value
    assert stored is not None
    assert stored.summary["by_action"] == {"create": 1, "update": 1}, stored.summary
    assert _run_adapter(api, "run-in-progress") == {"name": SAMPLE, "version": "1.1.0", "sha256": row.sha256}


def test_the_classes_that_a_run_loaded_stay_usable_after_the_removal(
    api: AccountApi,
    flow_site: Site,
) -> None:
    site = _site_of(api, flow_site)
    site.register("1.0.0", "1.1.0")
    version = site.configuration()
    site.run(version, "run-loaded")
    instance = site.context(version, "run-loaded", "plan")
    adapter_class = instance._runtime_models.source.adapter_class
    api.store.activate_adapter_version(SAMPLE, "1.0.0", actor=ADMIN, reason="back to 1.0.0")

    assert _remove(api, "1.1.0").status_code == 200

    module = sys.modules[adapter_class.__module__]
    assert Path(module.__file__ or "").is_file()
    assert instance._runtime_models.source.adapter_class is adapter_class
    assert adapter_class.__name__ == "SampleAdapter"
    assert _run_adapter(api, "run-loaded") == {
        "name": SAMPLE,
        "version": "1.1.0",
        "sha256": _row(api, "1.1.0").sha256,
    }
