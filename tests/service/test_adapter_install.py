"""The reads of the adapters, and the removed install routes (spec 031, T136, T216, contracts/http-api.md).

The reads are ``GET /adapters`` (one item for each adapter), ``GET /adapters/{name}`` and the version
route. ``POST /adapters/install/file`` and ``POST /adapters/install/source`` are removed (FR-060 and
FR-063 removed, T217): they answer ``404`` and store nothing. The refusals that every install shares
are tested on the install from an adapter source (``test_adapter_install_adapter_source.py``).

Each version is installed through the store, from an adapter file built in memory from fake content,
as the install that follows a build job records it.
"""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from infrahub_sync.account_roles import Role
from infrahub_sync.adapter_files.archive import ArchiveLimits
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.configuration import SyncConfiguration
from infrahub_sync.product_store.adapter_installs import AdapterAction, InstallOutcome, InstallSource
from infrahub_sync.service.adapter_actions import (
    AdapterActions,
    AdapterRegistrationSettings,
    install_result,
    process_adapter_settings,
)
from infrahub_sync.service.settings import (
    ADAPTER_MAX_MEMBERS_ENV,
    ADAPTER_UNPACKED_MAX_BYTES_ENV,
)
from tests.adapter_files.archives import adapter_members, zip_bytes
from tests.product_store.sample_adapters import install_adapter_file, sample_configuration_data
from tests.service.account_api import AccountApi, build_account_api

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from httpx import Response

REASON = "the fix of the sample adapter"
# A text that only the content of a member holds. No answer may repeat it.
CONTENT_MARKER = "adapter-file-content-marker-41c7"
KIBIBYTE = 1024
LIMITS = ArchiveLimits(max_file_bytes=64 * KIBIBYTE, max_unpacked_bytes=128 * KIBIBYTE, max_members=20)


def _settings(*, limits: ArchiveLimits = LIMITS) -> AdapterRegistrationSettings:
    return AdapterRegistrationSettings(limits=limits, provided=packaged_provided_libraries(), machine="x86_64")


@dataclass
class Deployment:
    """The API of one case and the directory of its object store."""

    api: AccountApi
    root: Path
    settings: AdapterRegistrationSettings = field(default_factory=_settings)

    def install(self, data: bytes) -> dict[str, Any]:
        """Install the adapter file ``data`` through the store as the account ``root``, and return what it recorded."""
        action = install_adapter_file(self.api.store, data, actor=self.api.identifier("root"), reason=REASON)
        return {"adapter": {"sha256": action.sha256}}

    def send(self, method: str, path: str, **arguments: Any) -> Response:  # noqa: ANN401
        """Send one request, and check that its answer shows no content of a file and no account identifier.

        ``AccountApi.call`` is not used: it refuses every answer that holds 64 hexadecimal digits,
        and the answer of an adapter route holds the checksum of the file.
        """
        response = self.api.client.request(method, path, **arguments)
        repeated = CONTENT_MARKER in response.text
        assert not repeated
        assert "acct_" not in response.text
        return response

    def get(self, path: str, *, account: str = "alice", **arguments: Any) -> Response:  # noqa: ANN401
        return self.send("GET", path, headers=self.api.token_headers(account), **arguments)


@pytest.fixture
def deployment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Deployment]:
    """Return the builder of a deployment with the given install settings."""

    def build(**changes: Any) -> Deployment:  # noqa: ANN401
        settings = _settings(**changes)
        api = build_account_api(tmp_path, monkeypatch, adapter_settings=settings, alice_roles=(Role.ADAPTER_MANAGER,))
        return Deployment(api, tmp_path.resolve(), settings)

    return build


def _file(**changes: object) -> bytes:
    """Return a valid adapter file of ``sample`` whose adapter module holds the content marker."""
    members = adapter_members(**changes)
    members["infrahub_sync_sample/adapter.py"] = (
        f'MARKER = "{CONTENT_MARKER}"\n\n\nclass SampleAdapter: ...\n\n\nclass SampleModel: ...\n'
    )
    return zip_bytes(members)


def _error(response: Response) -> dict[str, Any]:
    return response.json()["error"]


# --- The removed install routes (T217) ---------------------------------------------------------


@pytest.mark.parametrize("path", ["/adapters/install/file", "/adapters/install/source"])
def test_an_install_of_a_file_or_of_an_uploaded_archive_is_not_found_and_stores_nothing(
    deployment: Callable[..., Deployment], path: str
) -> None:
    site = deployment()
    headers = {**site.api.token_headers("root"), "Idempotency-Key": "upload-1"}

    response = site.send("POST", path, headers=headers, params={"reason": REASON}, content=_file())

    assert response.status_code == 404, response.text
    assert site.api.store.list_adapter_versions(include_removed=True).items == ()
    assert not [event for event in site.api.events() if (event.event_type or "").startswith("infrahub_sync.adapter.")]


def test_the_routes_of_the_application_hold_no_upload_of_an_adapter(deployment: Callable[..., Deployment]) -> None:
    paths = deployment().api.client.app.openapi()["paths"]

    assert "/adapters/install/file" not in paths
    assert "/adapters/install/source" not in paths
    assert "/adapters/install/adapter-source" in paths


# --- The reads ---------------------------------------------------------------------------------


def test_an_adapter_manager_lists_the_adapters_and_views_an_adapter_and_a_version(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    data = _file()
    installed = site.install(data)

    listed = site.get("/adapters")
    adapter = site.get("/adapters/sample")
    viewed = site.get("/adapters/sample/versions/1.0.0")

    assert listed.status_code == 200, listed.text
    (item,) = listed.json()["items"]
    assert listed.json()["next_cursor"] is None
    active = item.pop("active")
    assert item == {"name": "sample", "kept_versions": ["1.0.0"], "configurations": 0, "pending_install": None}
    assert active == {
        "version": "1.0.0",
        "sha256": installed["adapter"]["sha256"],
        "origin": "api",
        "origin_text": "installed through the Sync API",
        "source": {
            "kind": "adapter-source",
            "adapter_source": "acme",
            "address": "https://git.example.com/acme/adapters.git",
            "reference": "v1.0.0",
            "directory": None,
            "commit": "d" * 40,
        },
        "supports_this_sync_version": True,
        "activated_by": "root",
        "activated_at": active["activated_at"],
        # No sync worker recorded its readiness here (FR-095, T251).
        "ready_workers": 0,
    }
    assert adapter.status_code == 200, adapter.text
    detail = adapter.json()
    assert detail["active"] == active
    assert detail["configurations_not_valid"] == []
    assert [(version["version"], version["kept"], version["active"]) for version in detail["versions"]] == [
        ("1.0.0", True, True)
    ]
    assert viewed.status_code == 200, viewed.text
    body = viewed.json()
    declaration = body.pop("declaration")
    assert body == detail["versions"][0]
    assert "signature_state" not in body
    assert "used_by" not in body
    assert (body["registered_by"], body["state"], body["sha256"]) == (
        "root",
        "registered",
        installed["adapter"]["sha256"],
    )
    assert (declaration["name"], declaration["version"], declaration["roles"]) == ("sample", "1.0.0", ["source"])
    assert declaration["entry"] == {
        "adapter": "infrahub_sync_sample.adapter:SampleAdapter",
        "model": "infrahub_sync_sample.adapter:SampleModel",
    }


def test_the_adapter_page_lists_removed_versions_and_the_configurations_that_are_not_valid(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    site.install(_file(allowed_settings=["records_path", "encoding"]))
    sync_configuration = sample_configuration_data("sample-prod", encoding="utf-8")
    config = site.api.store.create_configuration(SyncConfiguration.model_validate(sync_configuration))
    # The install of 2.0.0 removes the stored source of 1.0.0, which no run uses (FR-096).
    site.install(_file(version="2.0.0"))

    detail = site.get("/adapters/sample").json()

    assert [(item["version"], item["state"], item["kept"], item["active"]) for item in detail["versions"]] == [
        ("1.0.0", "removed", False, False),
        ("2.0.0", "registered", True, True),
    ]
    assert detail["kept_versions"] == ["2.0.0"]
    assert detail["configurations"] == 1
    assert detail["configurations_not_valid"] == [
        {"config_id": config.config_id, "name": "sample-prod", "registry_version": 1}
    ]


def test_an_adapter_with_no_version_is_not_found(deployment: Callable[..., Deployment]) -> None:
    site = deployment()

    response = site.get("/adapters/sample")

    assert (response.status_code, _error(response)["code"]) == (404, "adapter-not-found")


def test_the_declaration_of_the_view_is_the_document_of_the_file(
    deployment: Callable[..., Deployment], sample_adapter_files: dict[str, Path]
) -> None:
    site = deployment(
        limits=ArchiveLimits(max_file_bytes=1024 * KIBIBYTE, max_unpacked_bytes=4096 * KIBIBYTE, max_members=200)
    )
    path = sample_adapter_files["1.0.0"]
    site.install(path.read_bytes())
    with zipfile.ZipFile(path) as archive:
        document = json.loads(archive.read("infrahub-sync-adapter.json"))

    assert site.get("/adapters/sample/versions/1.0.0").json()["declaration"] == document


def test_a_version_that_does_not_exist_is_not_found(deployment: Callable[..., Deployment]) -> None:
    site = deployment()
    site.install(_file())

    for path in ("/adapters/sample/versions/9.9.9", "/adapters/other/versions/1.0.0", "/adapters/sample/versions/x"):
        response = site.get(path)
        assert (response.status_code, _error(response)["code"]) == (404, "adapter-version-not-found")


def test_the_list_has_one_item_for_each_adapter_pages_by_name_and_filters_by_name(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    for name, version in (("sample", "1.0.0"), ("sample", "1.1.0"), ("other", "2.0.0")):
        site.install(_file(name=name, version=version))

    def keys(response: Response) -> list[tuple[str, str, list[str]]]:
        assert response.status_code == 200, response.text
        return [(item["name"], item["active"]["version"], item["kept_versions"]) for item in response.json()["items"]]

    # The install of 1.1.0 removed the stored source of 1.0.0, which no run uses (FR-096).
    assert keys(site.get("/adapters")) == [("other", "2.0.0", ["2.0.0"]), ("sample", "1.1.0", ["1.1.0"])]
    assert keys(site.get("/adapters", params={"name": "sample"})) == [("sample", "1.1.0", ["1.1.0"])]

    seen: list[tuple[str, str, list[str]]] = []
    cursor: str | None = None
    for _ in range(3):
        params: dict[str, Any] = {"limit": 1}
        if cursor is not None:
            params["cursor"] = cursor
        page = site.get("/adapters", params=params)
        seen.extend(keys(page))
        cursor = page.json()["next_cursor"]
        if cursor is None:
            break
    assert [item[0] for item in seen] == ["other", "sample"]

    first = site.get("/adapters", params={"limit": 1}).json()["next_cursor"]
    other_filter = site.get("/adapters", params={"name": "sample", "limit": 1, "cursor": first})
    assert (other_filter.status_code, _error(other_filter)["code"]) == (422, "invalid-cursor")


def test_the_viewed_version_says_whether_it_supports_this_sync_version(deployment: Callable[..., Deployment]) -> None:
    site = deployment()
    site.install(_file())
    older = replace(site.settings, provided=replace(site.settings.provided, sync_version="0.9.0"))
    viewed = AdapterActions(site.api.service, older).read_version("sample", "1.0.0")

    assert viewed.supports_this_sync_version is False
    assert site.get("/adapters/sample/versions/1.0.0").json()["supports_this_sync_version"] is True


# --- The settings of the process ----------------------------------------------------------------


def test_the_settings_of_the_process_come_from_the_environment_and_the_sync_configuration() -> None:
    settings = process_adapter_settings(
        {
            "INFRAHUB_SYNC_ADAPTER_FILE_MAX_BYTES": "1000",
            ADAPTER_UNPACKED_MAX_BYTES_ENV: "2000",
            ADAPTER_MAX_MEMBERS_ENV: "30",
        }
    )

    # The limit on the size of one adapter file is removed with the build (T247): its variable is not read.
    assert settings.limits == ArchiveLimits(
        max_file_bytes=64 * KIBIBYTE * KIBIBYTE, max_unpacked_bytes=2000, max_members=30
    )
    assert settings.provided == packaged_provided_libraries()


def test_the_default_limits_of_the_settings() -> None:
    settings = process_adapter_settings({})

    assert settings.limits == ArchiveLimits(
        max_file_bytes=64 * KIBIBYTE * KIBIBYTE, max_unpacked_bytes=256 * KIBIBYTE * KIBIBYTE, max_members=40_000
    )


@pytest.mark.parametrize(
    "variable",
    [ADAPTER_UNPACKED_MAX_BYTES_ENV, ADAPTER_MAX_MEMBERS_ENV],
)
def test_the_sync_api_does_not_start_with_a_setting_that_is_not_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.setenv(variable, "not-accepted")

    with pytest.raises(ValueError, match=variable) as refused:
        build_account_api(tmp_path, monkeypatch)

    assert "not-accepted" not in str(refused.value)


@pytest.mark.parametrize(
    ("outcome", "history_id", "check", "status"),
    [
        pytest.param("registered", "h-1", False, 201, id="new-version"),
        pytest.param("restored", "h-1", False, 201, id="restored-version"),
        # A kept version that is not active: its row is unchanged, and it becomes active again.
        pytest.param("unchanged", "h-1", False, 201, id="kept-version-made-active"),
        pytest.param("unchanged", None, False, 200, id="active-version-again"),
        pytest.param("unchanged", None, True, 200, id="check"),
    ],
)
def test_an_install_answers_201_exactly_when_the_active_version_changed(
    outcome: InstallOutcome,
    history_id: str | None,
    check: bool,  # noqa: FBT001 -- a pytest parameter
    status: int,
) -> None:
    action = AdapterAction(
        adapter_name="netbox",
        adapter_version="1.5.0",
        sha256="a" * 64,
        action="install",
        outcome=outcome,
        previous_version="1.6.0",
        check=check,
        history_id=history_id,
        source=InstallSource(kind="adapter-source"),
    )

    assert install_result(action)["status"] == status
