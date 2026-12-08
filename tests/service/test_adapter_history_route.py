"""The history of an adapter (spec 031, T136, FR-057, FR-059; contracts/http-api.md).

``GET /adapters/{name}/history`` lists each install and each install by a start of one adapter,
newest first, for every signed-in account. No entry has the action ``activate`` (FR-056 removed). An
entry stays after the file of its version was removed, with ``file_kept`` false. The actor is shown
by the name of the account.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from infrahub_sync.account_roles import Role
from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, read_archive
from infrahub_sync.adapter_files.declaration import parse_declaration
from infrahub_sync.adapter_files.libraries import stored_libraries
from infrahub_sync.product_store import InstallSource, NewAdapterVersion
from infrahub_sync.product_store.adapter_sources_stored import pack_source
from tests.adapter_files.archives import adapter_members, zip_bytes
from tests.product_store.sample_adapters import ADMIN, install_adapter_file
from tests.service.account_api import AccountApi, build_account_api

if TYPE_CHECKING:
    from pathlib import Path

    from httpx import Response

T0 = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)


@pytest.fixture(name="api")
def _api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AccountApi:
    return build_account_api(tmp_path, monkeypatch, alice_roles=(Role.ADAPTER_MANAGER,))


def _history(api: AccountApi, name: str = "sample", **params: Any) -> Response:  # noqa: ANN401
    return api.client.get(f"/adapters/{name}/history", headers=api.token_headers("alice"), params=params)


def _install(api: AccountApi, version: str, hour: int, reason: str = "a test install", actor: str = ADMIN) -> None:
    install_adapter_file(
        api.store,
        zip_bytes(adapter_members(version=version)),
        now=T0 + timedelta(hours=hour),
        reason=reason,
        actor=actor,
    )


def test_any_account_views_the_history_newest_first(api: AccountApi) -> None:
    _install(api, "1.0.0", 0, reason="first install")
    _install(api, "1.1.0", 1, reason="NetBox adapter fix")
    _install(api, "1.0.0", 2, reason="1.1.0 breaks a run", actor=api.identifier("root"))

    response = _history(api)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["next_cursor"] is None
    assert [(item["action"], item["version"], item["previous_version"], item["reason"]) for item in body["items"]] == [
        ("install", "1.0.0", "1.1.0", "1.1.0 breaks a run"),
        ("install", "1.1.0", "1.0.0", "NetBox adapter fix"),
        ("install", "1.0.0", None, "first install"),
    ]
    again = body["items"][0]
    assert again["actor"] == "root"
    assert again["source"] == {
        "kind": "adapter-source",
        "adapter_source": "acme",
        "address": "https://git.example.com/acme/adapters.git",
        "reference": "v1.0.0",
        "directory": None,
        "commit": "d" * 40,
    }
    assert (again["file_kept"], again["invalid_configurations"]) == (True, 0)
    # The build job of an install is removed with the build worker (T247).
    assert "build_job_id" not in again
    # The identifier of an account is shown as its name.
    assert api.identifier("root") not in response.text


def test_an_entry_stays_after_the_file_of_its_version_was_removed(api: AccountApi) -> None:
    """FR-044, FR-096: the install of 1.1.0 removes the stored source of 1.0.0, and its entry stays."""
    _install(api, "1.0.0", 0)
    _install(api, "1.1.0", 1)

    items = _history(api).json()["items"]

    assert [(item["version"], item["file_kept"]) for item in items] == [("1.1.0", True), ("1.0.0", False)]


def test_the_history_pages_with_a_cursor(api: AccountApi) -> None:
    for hour, version in enumerate(("1.0.0", "1.1.0", "1.2.0")):
        _install(api, version, hour)

    seen: list[str] = []
    cursor: str | None = None
    for _ in range(4):
        params: dict[str, Any] = {"limit": 2}
        if cursor is not None:
            params["cursor"] = cursor
        page = _history(api, **params).json()
        seen.extend(item["version"] for item in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert seen == ["1.2.0", "1.1.0", "1.0.0"]
    first = _history(api, limit=1).json()["next_cursor"]
    other = _history(api, "other", limit=1, cursor=first)
    assert (other.status_code, other.json()["error"]["code"]) == (422, "invalid-cursor")


def test_an_adapter_source_names_the_repository_and_the_commit_and_no_token(api: AccountApi) -> None:
    """The source of an install from an adapter source, as the history entry copied it (FR-057)."""
    data = zip_bytes(adapter_members())
    view = read_archive(data, DEFAULT_ARCHIVE_LIMITS)
    declaration = parse_declaration(view.declaration)
    stored = pack_source({"adapter-file.zip": data})
    source = InstallSource(
        kind="adapter-source",
        details={
            "adapter_source": "opsmill",
            "address": "https://github.com/opsmill/infrahub-sync.git",
            "reference": "adapter-sample/1.0.0",
            "directory": "adapters/sample",
            "commit": "d" * 40,
        },
    )
    api.store.install_adapter_version(
        NewAdapterVersion.model_validate(
            {
                "adapter_name": declaration.name,
                "adapter_version": declaration.version,
                "sha256": stored.sha256,
                "declaration": json.loads(view.declaration or b"{}"),
                "sync_versions": declaration.sync_versions,
                "libraries": stored_libraries(view),
                "origin": "api",
                "adapter_source_name": source.details["adapter_source"],
                "adapter_source_address": source.details["address"],
                "git_reference": source.details["reference"],
                "directory": source.details["directory"],
                "git_commit": source.details["commit"],
                "lock_sha256": stored.sha256,
            }
        ),
        stored_source=stored,
        actor=ADMIN,
        reason="from the OpsMill repository",
        source=source,
    )

    (item,) = _history(api).json()["items"]
    listed = api.client.get("/adapters", headers=api.token_headers("alice")).json()["items"][0]

    expected = {"kind": "adapter-source", **source.details}
    assert item["source"] == expected
    assert "build_job_id" not in item
    assert listed["active"]["source"] == expected


def test_an_adapter_with_no_entry_has_an_empty_history(api: AccountApi) -> None:
    response = _history(api)

    assert response.status_code == 200, response.text
    assert response.json() == {"items": [], "next_cursor": None}
