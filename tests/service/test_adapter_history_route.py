"""The history of an adapter (spec 031, T136, FR-057, FR-059; contracts/http-api.md).

``GET /adapters/{name}/history`` lists each install, activation and activation by a start of one
adapter, newest first, for every signed-in account. An entry stays after the file of its version
was removed, with ``file_kept`` false. The actor is shown by the name of the account.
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


def _install(api: AccountApi, version: str, hour: int, reason: str = "a test install") -> None:
    install_adapter_file(
        api.store, zip_bytes(adapter_members(version=version)), now=T0 + timedelta(hours=hour), reason=reason
    )


def test_any_account_views_the_history_newest_first(api: AccountApi) -> None:
    _install(api, "1.0.0", 0, reason="first install")
    _install(api, "1.1.0", 1, reason="NetBox adapter fix")
    api.store.activate_adapter_version(
        "sample", "1.0.0", actor=api.identifier("root"), reason="1.1.0 breaks a run", now=T0 + timedelta(hours=2)
    )

    response = _history(api)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["next_cursor"] is None
    assert [(item["action"], item["version"], item["previous_version"], item["reason"]) for item in body["items"]] == [
        ("activate", "1.0.0", "1.1.0", "1.1.0 breaks a run"),
        ("install", "1.1.0", "1.0.0", "NetBox adapter fix"),
        ("install", "1.0.0", None, "first install"),
    ]
    activation = body["items"][0]
    assert activation["actor"] == "root"
    assert activation["source"] == {
        "kind": "file",
        "sha256": None,
        "adapter_source": None,
        "address": None,
        "reference": None,
        "directory": None,
        "commit": None,
    }
    assert (activation["file_kept"], activation["invalid_configurations"], activation["build_job_id"]) == (
        True,
        0,
        None,
    )
    # The identifier of an account is shown as its name.
    assert api.identifier("root") not in response.text


def test_an_entry_stays_after_the_file_of_its_version_was_removed(api: AccountApi) -> None:
    _install(api, "1.0.0", 0)
    _install(api, "1.1.0", 1)
    api.store.remove_adapter_version("sample", "1.0.0", actor=api.identifier("root"))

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
    checksum = api.store.put_adapter_file(declaration.name, declaration.version, data)
    source = InstallSource(
        kind="adapter-source",
        details={
            "adapter_source": "opsmill",
            "address": "https://github.com/opsmill/infrahub-sync.git",
            "reference": "adapter-sample/1.0.0",
            "directory": "adapters/sample",
            "commit": "d" * 40,
        },
        build_job_id="b-0001",
    )
    api.store.install_adapter_version(
        NewAdapterVersion.model_validate(
            {
                "adapter_name": declaration.name,
                "adapter_version": declaration.version,
                "sha256": checksum,
                "size_bytes": len(data),
                "python_tag": declaration.python_tag,
                "platform": declaration.platform,
                "declaration": json.loads(view.declaration or b"{}"),
                "sync_versions": declaration.sync_versions,
                "libraries": stored_libraries(view),
                "origin": "api",
            }
        ),
        actor=ADMIN,
        reason="from the OpsMill repository",
        source=source,
    )

    (item,) = _history(api).json()["items"]
    listed = api.client.get("/adapters", headers=api.token_headers("alice")).json()["items"][0]

    expected = {"kind": "adapter-source", "sha256": None, **source.details}
    assert item["source"] == expected
    assert item["build_job_id"] == "b-0001"
    assert listed["active"]["source"] == expected


def test_an_adapter_with_no_entry_has_an_empty_history(api: AccountApi) -> None:
    response = _history(api)

    assert response.status_code == 200, response.text
    assert response.json() == {"items": [], "next_cursor": None}
