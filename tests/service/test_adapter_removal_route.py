"""``DELETE /adapters/{name}/versions/{version}`` and the expiry task (spec 031, contracts/http-api.md).

Decision of the product owner of 2026-12-08: an administrator removes an adapter version that is not active,
with a reason. The removal refuses the active version (``409 adapter-version-active``), removes the stored
source and moves the row to ``removed`` with the account, as the expiry task (``sync:expiry``) does, and
writes ``adapter.removed`` with the account and the reason. An unfinished run does not keep the version
from this removal: a later verify, apply or resume of its plan is refused with ``adapter-version-removed``
(``tests/service/test_apply_removed_adapter_version.py``). The store cases are in
``tests/product_store/test_adapter_removal.py``.

This module covers what the Sync API answers: the route, its refusals and its receipt, what an earlier run
and an earlier configuration version still show after the source is removed (FR-044), and a run in
progress, which ends as it would have.

The adapter files are the built files of the test adapter ``sample``.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")
pytest.importorskip("cryptography")

from infrahub_sync.product_store import ProductRun
from infrahub_sync.service import flow as service_flow
from infrahub_sync.service.events import ADAPTER_REMOVAL_REFUSED, ADAPTER_REMOVED
from tests.helpers.stored_credentials import create_stored_credential_names
from tests.product_store.sample_adapters import ADMIN, SAMPLE, T0, install_adapter_file, register_adapter_file
from tests.service import test_flow_adapter_loading as flow_tests
from tests.service.account_api import AccountApi, build_account_api
from tests.service.test_flow_adapter_loading import _DESTINATION_CREDENTIAL, Site, _flow

if TYPE_CHECKING:
    from httpx import Response

    from infrahub_sync.product_store import AdapterVersion, AuditEvent

_REASON = "the version has a defect"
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


def _row(api: AccountApi, version: str) -> AdapterVersion:
    found = api.store.read_adapter_version(SAMPLE, version)
    assert found is not None
    return found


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


def _unfinished_run(api: AccountApi, run_id: str, version: str) -> None:
    """Create a run that loaded ``version`` and has a stage running, so an install keeps its stored source."""
    api.store.create_run(
        ProductRun(
            run_id=run_id,
            operation="plan",
            configuration_reference="sha256:configuration",
            actor=ADMIN,
            started_at=datetime(2026, 12, 8, 9, 0, tzinfo=UTC),
            phase="accepted",
        )
    )
    row = _row(api, version)
    api.store.record_run_adapter_use(
        run_id,
        adapter_name=SAMPLE,
        adapter_version=version,
        sha256_hex=row.sha256,
        git_commit=row.git_commit,
        lock_sha256=row.lock_sha256,
    )


# --- The removal by an administrator (decision of 2026-12-08) --------------------------------------


def test_a_version_that_is_not_active_is_removed_with_its_stored_source_by_the_account_with_its_reason(
    api: AccountApi, files: dict[str, Path]
) -> None:
    install_adapter_file(api.store, files["1.0.0"])
    _unfinished_run(api, "run-unfinished", "1.0.0")
    install_adapter_file(api.store, files["1.1.0"], now=T0 + timedelta(hours=1))
    assert api.store.read_stored_source(SAMPLE, "1.0.0") is not None

    response = _remove(api)

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["name"], body["version"], body["state"]) == (SAMPLE, "1.0.0", "removed")
    root = api.identifier("root")
    assert _row(api, "1.0.0").removed_by == root
    assert api.store.read_stored_source(SAMPLE, "1.0.0") is None
    (event,) = _events(api, ADAPTER_REMOVED)
    assert (event.actor, event.operation, event.reason) == (root, "adapter-remove", _REASON)
    # The history entry of 1.0.0 stays and says that its source is no longer stored (FR-044).
    entries = api.store.read_adapter_history(SAMPLE).items
    assert [(entry.adapter_version, entry.file_kept) for entry in entries] == [("1.1.0", True), ("1.0.0", False)]


def test_the_active_version_answers_409_and_names_the_install(api: AccountApi, files: dict[str, Path]) -> None:
    installed = install_adapter_file(api.store, files["1.0.0"]).version
    assert installed is not None

    error = _refused(api, _remove(api), 409, "adapter-version-active")

    assert "adapters activate" not in error["message"]
    assert "adapters install" in error["message"]
    # Nothing changed: the row, the stored source and the active version.
    assert _row(api, "1.0.0") == installed
    assert api.store.read_stored_source(SAMPLE, "1.0.0") is not None
    active = api.store.read_active_version(SAMPLE)
    assert active is not None
    assert active.adapter_version == "1.0.0"


def test_a_refused_key_is_accepted_after_another_version_is_installed_again(
    api: AccountApi, files: dict[str, Path]
) -> None:
    install_adapter_file(api.store, files["1.0.0"])
    install_adapter_file(api.store, files["1.1.0"], now=T0 + timedelta(hours=1))
    assert _error(_remove(api, "1.1.0", key="adapter-remove-active"), 409)["code"] == "adapter-version-active"
    # An unfinished run of 1.1.0 keeps its source from the expiry task of the next install.
    _unfinished_run(api, "run-unfinished", "1.1.0")
    install_adapter_file(api.store, files["1.0.0"], now=T0 + timedelta(hours=2))

    # The refusal released the receipt: the same key is accepted now.
    removed = _remove(api, "1.1.0", key="adapter-remove-active")

    assert (removed.status_code, removed.json()["state"]) == (200, "removed")
    assert len(_events(api, ADAPTER_REMOVED)) == 1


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
    """The raw text reaches no receipt, no audit event and no log line."""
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


def test_a_removal_without_a_reason_is_accepted_and_records_no_reason(api: AccountApi, files: dict[str, Path]) -> None:
    """The reason is optional (product owner, 2026-12-08): the event records none, never a default text."""
    register_adapter_file(api.store, files["1.0.0"])

    response = _remove(api, reason=None)

    assert (response.status_code, response.json()["state"]) == (200, "removed")
    (event,) = _events(api, ADAPTER_REMOVED)
    assert (event.operation, event.reason) == ("adapter-remove", None)


def test_the_same_key_without_a_reason_and_with_one_is_a_conflict(api: AccountApi, files: dict[str, Path]) -> None:
    register_adapter_file(api.store, files["1.0.0"])

    first = _remove(api, key="adapter-remove-no-reason", reason=None)
    with_reason = _remove(api, key="adapter-remove-no-reason")

    assert first.status_code == 200, first.text
    assert _error(with_reason, 409)["code"] == "idempotency-conflict"


@pytest.mark.parametrize("reason", ["", " padded ", "a\x00b", "x" * 513])
def test_a_removal_with_a_reason_outside_the_rules_is_refused(
    api: AccountApi, files: dict[str, Path], reason: str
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


def test_the_openapi_document_declares_the_removal_with_its_optional_reason_and_its_refusals(api: AccountApi) -> None:
    openapi = api.client.get("/openapi.json").json()

    removal = openapi["paths"]["/adapters/{name}/versions/{version}"]["delete"]
    reason = next(parameter for parameter in removal["parameters"] if parameter["name"] == "reason")
    assert (reason["in"], reason.get("required", False)) == ("query", False)
    assert {"200", "401", "403", "404", "409", "422"} <= set(removal["responses"])
    assert removal["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/AdapterVersionResource"
    }


# --- What stays readable after the source is removed (FR-044) ------------------------------------------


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
    row = _row(api, "1.0.0")
    assert _flow(site, monkeypatch, version, "run-earlier").is_completed()
    expected = {
        "name": SAMPLE,
        "version": "1.0.0",
        "sha256": row.sha256,
        "commit": row.git_commit,
        "lock_sha256": row.lock_sha256,
    }
    assert _run_adapter(api, "run-earlier") == expected
    # The saved plan of the run can still be applied, so an install of 1.1.0 keeps the source of 1.0.0 (FR-093).
    site.register("1.1.0")
    assert api.store.read_stored_source(SAMPLE, "1.0.0") is not None
    # Once the plan is withdrawn, the next install that makes a version active removes it (FR-096).
    api.store.finish_run("run-earlier", phase="cancelled", outcome="cancelled", summary={}, results={})
    site.register("1.0.0", "1.1.0")

    assert api.store.read_stored_source(SAMPLE, "1.0.0") is None
    assert _row(api, "1.0.0").state == "removed"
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
def test_a_run_in_progress_keeps_the_stored_source_of_its_adapter_version(
    api: AccountApi,
    flow_site: Site,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FR-096: an install while the run reads its source does not remove the source of the version it loaded."""
    site = _site_of(api, flow_site)
    site.register("1.0.0", "1.1.0")
    version = site.configuration()
    # 1.1.0 is the active version. The run loads it, then the administrator installs 1.0.0 again
    # before the run reads its source.
    installed: list[str] = []
    load = service_flow.load_registered_adapter

    def load_then_install(*arguments: Any, **named: Any) -> Any:  # noqa: ANN401
        loaded = load(*arguments, **named)
        if loaded is not None and not installed:
            site.register("1.0.0")
            installed.append("1.0.0")
        return loaded

    monkeypatch.setattr(service_flow, "load_registered_adapter", load_then_install)
    row = _row(api, "1.1.0")

    state = _flow(site, monkeypatch, version, "run-in-progress")

    assert installed == ["1.0.0"]
    assert api.store.read_stored_source(SAMPLE, "1.1.0") is not None
    assert _row(api, "1.1.0").state == "registered"
    assert state.is_completed(), state.message
    stored = api.store.lookup_run("run-in-progress").value
    assert stored is not None
    assert stored.summary["by_action"] == {"create": 1, "update": 1}, stored.summary
    assert _run_adapter(api, "run-in-progress") == {
        "name": SAMPLE,
        "version": "1.1.0",
        "sha256": row.sha256,
        "commit": row.git_commit,
        "lock_sha256": row.lock_sha256,
    }


@pytest.mark.usefixtures("prefect_harness")
def test_a_run_in_progress_ends_as_it_would_have_when_an_administrator_removes_its_adapter_version(
    api: AccountApi,
    flow_site: Site,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Decision of 2026-12-08: the stage keeps the directory that it loaded, and finishes."""
    site = _site_of(api, flow_site)
    site.register("1.0.0", "1.1.0")
    version = site.configuration()
    # 1.1.0 is the active version. The run loads it, then the administrator installs 1.0.0 again
    # and removes 1.1.0, before the run reads its source.
    removed: list[int] = []
    load = service_flow.load_registered_adapter

    def load_then_remove(*arguments: Any, **named: Any) -> Any:  # noqa: ANN401
        loaded = load(*arguments, **named)
        if loaded is not None and not removed:
            site.register("1.0.0")
            removed.append(_remove(api, "1.1.0").status_code)
        return loaded

    monkeypatch.setattr(service_flow, "load_registered_adapter", load_then_remove)
    row = _row(api, "1.1.0")

    state = _flow(site, monkeypatch, version, "run-in-progress")

    assert removed == [200]
    assert _row(api, "1.1.0").state == "removed"
    assert api.store.read_stored_source(SAMPLE, "1.1.0") is None
    # The run read its two records with the classes that it had loaded, and completed.
    assert state.is_completed(), state.message
    stored = api.store.lookup_run("run-in-progress").value
    assert stored is not None
    assert stored.summary["by_action"] == {"create": 1, "update": 1}, stored.summary
    assert _run_adapter(api, "run-in-progress") == {
        "name": SAMPLE,
        "version": "1.1.0",
        "sha256": row.sha256,
        "commit": row.git_commit,
        "lock_sha256": row.lock_sha256,
    }


def test_the_classes_that_a_run_loaded_stay_usable_after_the_removal(api: AccountApi, flow_site: Site) -> None:
    site = _site_of(api, flow_site)
    site.register("1.0.0", "1.1.0")
    version = site.configuration()
    site.run(version, "run-loaded")
    instance = site.context(version, "run-loaded", "plan")
    adapter_class = instance._runtime_models.source.adapter_class
    site.register("1.0.0")

    assert _remove(api, "1.1.0").status_code == 200

    module = sys.modules[adapter_class.__module__]
    assert Path(module.__file__ or "").is_file()
    assert instance._runtime_models.source.adapter_class is adapter_class
    assert adapter_class.__name__ == "SampleAdapter"


class _Stopped(BaseException):
    """Stands in for a stop that is not an `Exception`, such as a cancellation or an interrupt."""


def test_a_stop_during_the_removal_releases_its_retry_key(
    api: AccountApi, files: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue 469: a receipt left in progress would answer the retry `409 idempotency-in-progress`."""
    install_adapter_file(api.store, files["1.0.0"])
    _unfinished_run(api, "run-unfinished", "1.0.0")
    install_adapter_file(api.store, files["1.1.0"], now=T0 + timedelta(hours=1))
    real_remove = api.store.remove_adapter_version
    stops = [_Stopped()]

    def stopping_once(*arguments: Any, **keywords: Any) -> Any:  # noqa: ANN401 - the arguments of the removal
        if stops:
            raise stops.pop()
        return real_remove(*arguments, **keywords)

    monkeypatch.setattr(api.store, "remove_adapter_version", stopping_once)

    with pytest.raises(_Stopped):
        _remove(api, key="stopped")
    retried = _remove(api, key="stopped")

    assert retried.status_code == 200, retried.text
