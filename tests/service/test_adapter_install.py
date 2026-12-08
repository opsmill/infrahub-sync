"""The install of a prebuilt adapter file, and the reads of the adapters (spec 031, T136, contracts/http-api.md).

``POST /adapters/install/file`` is the gate of the code that a run later executes with the
credentials of the source and of the destination. These cases hold: one refusal for each code of
contracts/adapter-file.md, each with no row, no object and no active version left, and one refusal
event; the administrator level (FR-017); the second install of the same file (FR-014); the check
that stores nothing (FR-055); the warning of the configurations that are not valid (FR-053); and
the rule that the Sync API reads a file and never imports it (FR-008). The reads are
``GET /adapters`` (one item for each adapter), ``GET /adapters/{name}`` and the version route.

Each archive is built in memory from fake content, except the two files of the test adapter that
the build command made.
"""

from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from fastapi.testclient import TestClient

from infrahub_sync.account_roles import Role
from infrahub_sync.adapter_files.archive import ArchiveLimits
from infrahub_sync.adapter_files.libraries import packaged_provided_libraries
from infrahub_sync.adapter_files.names import ImageAdapterFile
from infrahub_sync.configuration import ConfigurationPackage
from infrahub_sync.product_store import AdapterFileStoreError, NewAdapterVersion
from infrahub_sync.service import adapter_actions as adapter_actions_module
from infrahub_sync.service.adapter_actions import (
    AdapterActions,
    AdapterRegistrationSettings,
    process_adapter_settings,
)
from infrahub_sync.service.adapter_bootstrap import register_image_adapters
from infrahub_sync.service.adapter_checks import (
    OPSMILL_REPOSITORY,
    AdapterFileRefusedError,
    check_reserved_file_name,
    check_reserved_name,
)
from infrahub_sync.service.settings import (
    ADAPTER_FILE_MAX_BYTES_ENV,
    ADAPTER_MAX_MEMBERS_ENV,
    ADAPTER_UNPACKED_MAX_BYTES_ENV,
)
from tests.adapter_files.archives import adapter_members, dist_info, record_digest, same_crc32, zip_bytes
from tests.product_store.sample_adapters import sample_package_data
from tests.service.account_api import AccountApi, build_account_api

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from httpx import Response

    from infrahub_sync.product_store import AuditEvent
    from infrahub_sync.service.adapter_bootstrap import ImageAdaptersResult

EVENT_PREFIX = "infrahub_sync.adapter."
INSTALL_PATH = "/adapters/install/file"
INSTALLED = "infrahub_sync.adapter.installed"
REFUSED = "infrahub_sync.adapter.install_refused"
REMOVED = "infrahub_sync.adapter.removed"
REASON = "the fix of the sample adapter"
# A text that only the content of a member holds. No answer, event or receipt may repeat it.
CONTENT_MARKER = "adapter-file-content-marker-41c7"
KIBIBYTE = 1024
LIMITS = ArchiveLimits(max_file_bytes=64 * KIBIBYTE, max_unpacked_bytes=128 * KIBIBYTE, max_members=20)

_keys = iter(range(1_000_000))


def _key() -> str:
    return f"adapter-test-{next(_keys)}"


def _settings(
    *, limits: ArchiveLimits = LIMITS, image_adapter_names: frozenset[str] = frozenset()
) -> AdapterRegistrationSettings:
    """Return the install settings of a case; ``image_adapter_names`` stands for the list of the image."""
    return AdapterRegistrationSettings(
        limits=limits,
        provided=packaged_provided_libraries(),
        machine="x86_64",
        image_adapter_names=image_adapter_names,
    )


@dataclass
class Deployment:
    """The API of one case and the directory of its object store."""

    api: AccountApi
    root: Path
    settings: AdapterRegistrationSettings = field(default_factory=_settings)

    def install(  # noqa: PLR0913 - one argument for each part of the request that a case changes.
        self,
        data: bytes | Iterator[bytes],
        *,
        account: str = "root",
        key: str | None = None,
        headers: dict[str, str] | None = None,
        reason: str = REASON,
        check: bool = False,
        allow_reserved_name: bool = False,
    ) -> Response:
        """Send one install of a prebuilt file, and check that its answer repeats no content of the file."""
        sent = {**self.api.token_headers(account), "Idempotency-Key": key or _key(), **(headers or {})}
        params: dict[str, Any] = {"reason": reason}
        if check:
            params["check"] = "true"
        if allow_reserved_name:
            params["allow_reserved_name"] = "true"
        return self.send("POST", INSTALL_PATH, headers=sent, params=params, content=data)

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

    def rows(self) -> list[tuple[str, str, str]]:
        """Return the name, the version and the state of every adapter version of the store."""
        page = self.api.store.list_adapter_versions(include_removed=True, limit=200)
        return [(row.adapter_name, row.adapter_version, row.state) for row in page.items]

    def objects(self) -> list[Path]:
        """Return every file that the object store holds below ``adapters/``."""
        return sorted(path for path in self.root.rglob("*") if path.is_file() and "adapters" in path.parts)

    def events(self, event_type: str = EVENT_PREFIX) -> list[AuditEvent]:
        """Return the adapter events, or those of one type. Events of one instant have no order."""
        return [event for event in self.api.events() if (event.event_type or "").startswith(event_type)]


@pytest.fixture
def deployment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Deployment]:
    """Return the builder of a deployment with the given install settings."""

    def build(**changes: Any) -> Deployment:  # noqa: ANN401
        settings = _settings(**changes)
        api = build_account_api(tmp_path, monkeypatch, adapter_settings=settings, alice_roles=(Role.ADAPTER_MANAGER,))
        api.add("observer")
        return Deployment(api, tmp_path.resolve(), settings)

    return build


def _file(**changes: object) -> bytes:
    """Return a valid adapter file of ``sample`` whose adapter module holds the content marker."""
    members = adapter_members(**changes)
    members["infrahub_sync_sample/adapter.py"] = (
        f'MARKER = "{CONTENT_MARKER}"\n\n\nclass SampleAdapter: ...\n\n\nclass SampleModel: ...\n'
    )
    return zip_bytes(members)


def _with(extra: dict[str, bytes | str], **changes: object) -> bytes:
    return zip_bytes({**adapter_members(**changes), **extra})


def _error(response: Response) -> dict[str, Any]:
    return response.json()["error"]


# --- An accepted install -----------------------------------------------------------------------


def _answer(data: bytes, *, previous: str | None = None) -> dict[str, Any]:
    """Return the answer of an install of ``data`` that made version 1.0.0 of ``sample`` active, with no warning."""
    return {
        "adapter": {"name": "sample", "version": "1.0.0", "sha256": hashlib.sha256(data).hexdigest()},
        "previous_version": previous,
        "check": False,
        "history_id": None,
        "configurations_not_valid": [],
        "summary": {"validated": 0, "not_valid": 0},
        "libraries_checked": True,
        "reserved_name_override": False,
    }


def test_an_administrator_installs_a_file_and_its_version_becomes_active(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    data = _file()

    response = site.install(data)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["history_id"]
    assert body == {**_answer(data), "history_id": body["history_id"]}
    checksum = hashlib.sha256(data).hexdigest()
    row = site.api.store.read_adapter_version("sample", "1.0.0")
    assert row is not None
    assert (row.sha256, row.origin, row.registered_by) == (checksum, "api", site.api.identifier("root"))
    active = site.api.store.read_active_version("sample")
    assert active is not None
    assert (active.adapter_version, active.history_id) == ("1.0.0", body["history_id"])
    (entry,) = site.api.store.read_adapter_history("sample").items
    assert (entry.action, entry.reason, entry.source_kind, entry.actor) == (
        "install",
        REASON,
        "file",
        site.api.identifier("root"),
    )
    stored = site.api.store.read_adapter_file("sample", "1.0.0", checksum, size_bytes=len(data), limit=len(data))
    assert stored == data
    assert len(site.objects()) == 1


def test_an_install_writes_one_event_with_the_version_the_checksum_the_source_and_the_reason(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    first, second = _file(), _file(version="2.0.0")
    assert site.install(first).status_code == 201

    assert site.install(second).status_code == 201

    installed = [
        event for event in site.events(INSTALLED) if event.details and event.details.adapter_version == "2.0.0"
    ]
    (event,) = installed
    assert (event.event_type, event.operation, event.outcome, event.reason) == (
        INSTALLED,
        "adapter-install",
        "accepted",
        REASON,
    )
    assert event.actor == site.api.identifier("root")
    assert ("adapter_version", "sample@2.0.0") in {(related.kind, related.id) for related in event.related}
    assert event.details is not None
    assert (event.details.sha256, event.details.from_adapter_version, event.details.source_kind) == (
        hashlib.sha256(second).hexdigest(),
        "1.0.0",
        "file",
    )
    assert event.details.invalid_configurations == 0
    repeated = CONTENT_MARKER in site.api.stored_text()
    assert not repeated


def test_an_install_lists_the_configurations_that_are_not_valid_and_makes_the_version_active(
    deployment: Callable[..., Deployment],
) -> None:
    """The warning of FR-053: the version becomes active, with each finding and no value of a setting."""
    site = deployment()
    assert site.install(_file(allowed_settings=["records_path", "encoding"])).status_code == 201
    package = sample_package_data("sample-prod", encoding="setting-value-marker-93a1")
    config = site.api.store.create_configuration(ConfigurationPackage.model_validate(package))
    # 2.0.0 allows `records_path` only.
    narrower = _file(version="2.0.0")

    response = site.install(narrower)

    assert response.status_code == 201, response.text
    body = response.json()
    assert "setting-value-marker-93a1" not in response.text
    assert body["summary"] == {"validated": 1, "not_valid": 1}
    (item,) = body["configurations_not_valid"]
    assert (item["config_id"], item["name"]) == (config.config_id, "sample-prod")
    assert item["versions"] == [{"registry_version": 1, "latest": True, "schedules": []}]
    assert [(finding["code"], finding["location"], finding["severity"]) for finding in item["findings"]] == [
        ("undeclared-setting", "/configuration/source/settings/encoding", "error")
    ]
    assert all("message" not in finding for finding in item["findings"])
    active = site.api.store.read_active_version("sample")
    assert active is not None
    assert active.adapter_version == "2.0.0"


def test_an_adapter_manager_who_is_not_an_administrator_installs_and_activates_a_version_that_configurations_use(
    deployment: Callable[..., Deployment],
) -> None:
    """No administrator check applies to an install or an activation that changes what registered runs use."""
    site = deployment()
    assert site.install(_file(), account="alice").status_code == 201
    package = sample_package_data("sample-prod")
    site.api.store.create_configuration(ConfigurationPackage.model_validate(package))

    installed = site.install(_file(version="1.1.0"), account="alice")

    assert installed.status_code == 201, installed.text
    assert installed.json()["summary"] == {"validated": 1, "not_valid": 0}
    _later(site)
    headers = {**site.api.token_headers("alice"), "Idempotency-Key": _key()}
    activated = site.send(
        "POST", "/adapters/sample/activate", headers=headers, json={"version": "1.0.0", "reason": REASON}
    )
    assert activated.status_code == 200, activated.text
    assert activated.json()["summary"] == {"validated": 1, "not_valid": 0}
    active = site.api.store.read_active_version("sample")
    assert active is not None
    assert active.adapter_version == "1.0.0"


def test_a_stored_version_that_sets_source_adapter_is_listed_as_not_valid(
    deployment: Callable[..., Deployment],
) -> None:
    """FR-024a: a version stored by an earlier release with `source.adapter` is listed with its finding."""
    site = deployment()
    package = sample_package_data("sample-override")
    package["configuration"]["source"]["adapter"] = "acme_adapter.adapter:AcmeAdapter"
    parsed = ConfigurationPackage.model_validate(package)
    stored = site.api.store._records.create_configuration(parsed, declarations=_PermissiveDeclarations())

    response = site.install(_file())

    assert response.status_code == 201, response.text
    (item,) = response.json()["configurations_not_valid"]
    assert item["config_id"] == stored.config_id
    assert ("adapter-override-not-supported", "/configuration/source/adapter") in {
        (finding["code"], finding["location"]) for finding in item["findings"]
    }


class _PermissiveDeclarations:
    """The declarations of a release before spec 031, which stored a package without a registered adapter."""

    def get(self, name: str) -> Any:  # noqa: ANN401, PLR6301 - the method of a declaration source
        """Return no declaration: the store records the package as an earlier release did."""
        del name


def test_an_install_removes_the_files_that_are_no_longer_kept_with_one_event_each(
    deployment: Callable[..., Deployment],
) -> None:
    """FR-058, FR-021: the five most recent versions and the active one are kept; each other file is removed."""
    site = deployment()
    responses = [site.install(_file(version=f"1.{minor}.0")) for minor in range(7)]

    assert [response.status_code for response in responses] == [201] * 7
    removed = site.events(REMOVED)
    assert sorted(
        (event.actor, event.reason, event.details.adapter_version if event.details else None) for event in removed
    ) == [("sync:expiry", "kept-versions-limit", "1.0.0"), ("sync:expiry", "kept-versions-limit", "1.1.0")]
    assert site.rows() == [
        ("sample", "1.0.0", "removed"),
        ("sample", "1.1.0", "removed"),
        *(("sample", f"1.{minor}.0", "registered") for minor in range(2, 7)),
    ]
    assert len(site.objects()) == 5


def test_a_check_validates_and_answers_the_warning_and_stores_nothing(deployment: Callable[..., Deployment]) -> None:
    site = deployment()
    data = _file()

    response = site.install(data, check=True)

    assert response.status_code == 200, response.text
    assert response.json() == {**_answer(data), "check": True}
    assert site.rows() == []
    assert site.objects() == []
    assert site.api.store.read_active_version("sample") is None
    assert site.events(INSTALLED) == []


def test_the_files_that_the_build_command_makes_are_installed(
    deployment: Callable[..., Deployment], sample_adapter_files: dict[str, Path]
) -> None:
    site = deployment(
        limits=ArchiveLimits(max_file_bytes=1024 * KIBIBYTE, max_unpacked_bytes=4096 * KIBIBYTE, max_members=200)
    )

    for version, path in sample_adapter_files.items():
        response = site.install(path.read_bytes())
        assert response.status_code == 201, response.text
        assert response.json()["adapter"]["version"] == version

    assert site.rows() == [("sample", "1.0.0", "registered"), ("sample", "1.1.0", "registered")]
    assert len(site.objects()) == 2


def test_a_file_whose_adapter_raises_at_import_is_installed_without_running_it(
    deployment: Callable[..., Deployment],
) -> None:
    """The Sync API reads bytes and metadata only (FR-008): code that would raise at import never runs."""
    site = deployment()
    members = adapter_members()
    members["infrahub_sync_sample/__init__.py"] = 'raise RuntimeError("the adapter package was imported")\n'
    members["infrahub_sync_sample/adapter.py"] = 'raise RuntimeError("the adapter module was imported")\n'

    response = site.install(zip_bytes(members))

    assert response.status_code == 201, response.text
    imported = [name for name in sys.modules if name.split(".")[0] == "infrahub_sync_sample"]
    assert imported == []


def test_a_declared_version_is_recorded_and_stored_in_its_normal_form(deployment: Callable[..., Deployment]) -> None:
    site = deployment()
    data = _file(version="v1.0")

    response = site.install(data)

    assert response.status_code == 201, response.text
    assert response.json()["adapter"]["version"] == "1.0"
    checksum = hashlib.sha256(data).hexdigest()
    assert site.api.store.read_adapter_file("sample", "1.0", checksum, size_bytes=len(data), limit=len(data)) == data


def test_the_longest_name_and_the_longest_version_that_a_record_holds_are_installed(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    name = "a" * 128
    version = "1." + "9" * 62
    data = _file(name=name, version=version)

    response = site.install(data)

    assert response.status_code == 201, response.text
    assert (response.json()["adapter"]["name"], response.json()["adapter"]["version"]) == (name, version)
    assert len(version) == 64
    checksum = hashlib.sha256(data).hexdigest()
    assert site.api.store.read_adapter_file(name, version, checksum, size_bytes=len(data), limit=len(data)) == data
    (event,) = site.events(INSTALLED)
    assert [related.id for related in event.related if related.kind == "adapter_version"] == [f"{name}@{version}"]
    assert site.get(f"/adapters/{name}/versions/{version}").status_code == 200


# --- The same file again (FR-014) ---------------------------------------------------------------


def test_installing_the_active_file_again_answers_200_and_changes_nothing(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    data = _file()
    first = site.install(data)

    second = site.install(data)

    assert (first.status_code, second.status_code) == (201, 200)
    assert second.json() == _answer(data, previous="1.0.0")
    assert site.rows() == [("sample", "1.0.0", "registered")]
    assert len(site.objects()) == 1
    assert [event.event_type for event in site.events()] == [INSTALLED]


def test_a_repeat_with_the_same_key_returns_the_stored_answer(deployment: Callable[..., Deployment]) -> None:
    site = deployment()
    data = _file()
    first = site.install(data, key="one-key")

    again = site.install(data, key="one-key")

    assert (first.status_code, again.status_code) == (201, 201)
    assert again.json() == first.json()
    assert [event.event_type for event in site.events()] == [INSTALLED]


def test_the_same_key_with_another_file_is_refused(deployment: Callable[..., Deployment]) -> None:
    site = deployment()
    assert site.install(_file(), key="one-key").status_code == 201

    response = site.install(_file(version="2.0.0"), key="one-key")

    assert (response.status_code, _error(response)["code"]) == (409, "idempotency-conflict")
    assert site.rows() == [("sample", "1.0.0", "registered")]


def test_another_checksum_for_a_known_version_is_refused_and_leaves_no_object(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    first = _file()
    assert site.install(first).status_code == 201
    other = _with({"infrahub_sync_sample/extra.py": "EXTRA = 1\n"})

    response = site.install(other)

    assert (response.status_code, _error(response)["code"]) == (409, "adapter-version-exists")
    row = site.api.store.read_adapter_version("sample", "1.0.0")
    assert row is not None
    assert row.sha256 == hashlib.sha256(first).hexdigest()
    assert len(site.objects()) == 1
    (refusal,) = site.events(REFUSED)
    assert refusal.outcome == "rejected"
    assert refusal.details is not None
    assert refusal.details.cause == "adapter-version-exists"
    assert refusal.details.sha256 == hashlib.sha256(other).hexdigest()


def test_a_removed_version_installed_again_with_the_same_checksum_answers_201(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    data = _file()
    assert site.install(data).status_code == 201
    assert site.install(_file(version="2.0.0")).status_code == 201
    site.api.store.remove_adapter_version("sample", "1.0.0", actor=site.api.identifier("root"))

    response = site.install(data)

    assert response.status_code == 201, response.text
    assert response.json()["previous_version"] == "2.0.0"
    assert site.rows() == [("sample", "1.0.0", "registered"), ("sample", "2.0.0", "registered")]


def test_a_known_version_that_is_not_active_becomes_active_and_answers_200(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    data = _file()
    assert site.install(data).status_code == 201
    assert site.install(_file(version="2.0.0")).status_code == 201

    response = site.install(data)

    assert response.status_code == 200, response.text
    assert response.json()["history_id"]
    active = site.api.store.read_active_version("sample")
    assert active is not None
    assert active.adapter_version == "1.0.0"
    assert len(site.objects()) == 2


# --- One refusal for each code of contracts/adapter-file.md -------------------------------------


def _library(name: str, files: dict[str, bytes | str], **arguments: Any) -> dict[str, bytes | str]:  # noqa: ANN401
    return dist_info(name, "1.0.0", files, **arguments)


def _lying_record() -> dict[str, bytes | str]:
    """Return a carried library whose `RECORD` states the SHA-256 of other content for one module.

    The other content has the size and the CRC-32 of the module, as a worker compares them.
    """
    honest = b"VALUE = 'reviewed'\n"
    other = same_crc32(honest, len(honest))
    members = _library("sample-helper", {"sample_helper/__init__.py": honest})
    record = "sample_helper-1.0.0.dist-info/RECORD"
    members[record] = str(members[record]).replace(
        "sample_helper/__init__.py,,", f"sample_helper/__init__.py,{record_digest(other)},{len(other)}"
    )
    return members


@dataclass(frozen=True)
class Refused:
    """One file that the install refuses: its bytes, the answer, and the settings of the deployment."""

    data: Callable[[], bytes]
    status: int
    code: str
    settings: dict[str, Any] = field(default_factory=dict)
    details: dict[str, Any] | None = None
    # The adapter version that the refusal event names, or ``None`` when the refusal came before a valid name.
    named: str | None = "sample@1.0.0"


_PROVIDED_LIBRARY = packaged_provided_libraries().libraries[0]


def _compiled_adapter_project() -> bytes:
    """Return a file that passes every other check and whose adapter package holds compiled code.

    The adapter project states a compiled tag of the interpreter of this Sync on `x86_64`, the
    processor type of the deployment, and the declaration states that platform: only the compiled
    code in the package of the adapter is refused (FR-067).
    """
    python_tag = packaged_provided_libraries().python_tag
    project = _library(
        "infrahub-sync-sample",
        {f"infrahub_sync_sample/_speedups.{python_tag}-x86_64-linux-gnu.so": b"\x7fELF"},
        tags=(f"{python_tag}-{python_tag}-manylinux_2_17_x86_64",),
    )
    return _with(project, python_tag=python_tag, platform="linux_x86_64")


REFUSALS = {
    "not-a-zip-archive": Refused(lambda: b"this is not a zip archive", 422, "adapter-file-unreadable", named=None),
    "an-empty-body": Refused(lambda: b"", 422, "adapter-file-unreadable", named=None),
    "a-body-above-the-file-limit": Refused(
        lambda: b"\0" * (LIMITS.max_file_bytes + 1),
        413,
        "adapter-file-too-large",
        details={"limit": "file-bytes", "maximum": LIMITS.max_file_bytes},
        named=None,
    ),
    "more-members-than-the-limit": Refused(
        lambda: _with({f"infrahub_sync_sample/part_{index}.py": "" for index in range(LIMITS.max_members)}),
        422,
        "adapter-file-too-large",
        details={"limit": "members", "maximum": LIMITS.max_members},
        named=None,
    ),
    "more-unpacked-bytes-than-the-limit": Refused(
        lambda: _with({"infrahub_sync_sample/data.py": b"#" * (LIMITS.max_unpacked_bytes + 1)}),
        422,
        "adapter-file-too-large",
        details={"limit": "unpacked-bytes", "maximum": LIMITS.max_unpacked_bytes},
        named=None,
    ),
    "no-declaration": Refused(
        lambda: zip_bytes({"infrahub_sync_sample/__init__.py": ""}),
        422,
        "adapter-declaration-missing",
        named=None,
    ),
    "a-declaration-that-breaks-a-rule": Refused(
        lambda: _file(roles=["destination"]),
        422,
        "adapter-declaration-invalid",
        details={"field": "roles"},
        named=None,
    ),
    "a-declaration-with-an-unknown-field": Refused(
        lambda: _file(runs_at_start=True),
        422,
        "adapter-declaration-invalid",
        details={"field": "runs_at_start"},
        named=None,
    ),
    "a-declaration-with-an-unknown-field-holding-control-characters": Refused(
        lambda: _file(**{"\x1b[31mx\ny\x00": True}),
        422,
        "adapter-declaration-invalid",
        details={"field": "' [31mx y '"},
        named=None,
    ),
    "the-name-infrahub": Refused(
        lambda: _file(name="infrahub"),
        422,
        "adapter-name-reserved",
        details={"name": "infrahub"},
        named="infrahub@1.0.0",
    ),
    "the-name-genericrestapi": Refused(
        lambda: _file(name="genericrestapi"),
        422,
        "adapter-name-reserved",
        details={"name": "genericrestapi"},
        named="genericrestapi@1.0.0",
    ),
    "a-name-of-the-list-of-the-image": Refused(
        lambda: _file(name="netbox"),
        422,
        "adapter-name-reserved",
        settings={"image_adapter_names": frozenset({"netbox", "nautobot"})},
        details={"name": "netbox"},
        named="netbox@1.0.0",
    ),
    "a-reserved-name-is-refused-before-sync-versions": Refused(
        lambda: _file(name="genericrestapi", sync_versions="<1"),
        422,
        "adapter-name-reserved",
        details={"name": "genericrestapi"},
        named="genericrestapi@1.0.0",
    ),
    "a-name-longer-than-a-record-holds": Refused(
        lambda: _file(name="a" * 129),
        422,
        "adapter-declaration-invalid",
        details={"field": "name"},
        named=None,
    ),
    "a-version-longer-than-a-record-holds": Refused(
        lambda: _file(version="1." + "9" * 70),
        422,
        "adapter-declaration-invalid",
        details={"field": "version"},
        named=None,
    ),
    "a-later-format-version": Refused(
        lambda: _file(format_version=2),
        422,
        "adapter-format-unsupported",
        details={"field": "format_version"},
        named=None,
    ),
    "sync-versions-without-this-sync": Refused(
        lambda: _file(sync_versions="<1"), 422, "adapter-sync-version-unsupported"
    ),
    "a-platform-that-the-content-does-not-have": Refused(
        lambda: _file(python_tag="cp313", platform="linux_x86_64"), 422, "adapter-platform-mismatch"
    ),
    "a-library-that-sync-provides": Refused(
        lambda: _with(
            dist_info(_PROVIDED_LIBRARY.name, _PROVIDED_LIBRARY.version, {"carried_copy_of_provided/__init__.py": ""})
        ),
        422,
        "adapter-library-provided",
    ),
    "a-requirement-that-sync-does-not-meet": Refused(
        lambda: _with(
            _library("sample-helper", {"sample_helper/__init__.py": ""}, requires=(f"{_PROVIDED_LIBRARY.name}<0.0.1",))
        ),
        422,
        "adapter-library-version",
    ),
    "a-requirement-that-nothing-provides": Refused(
        lambda: _with(
            _library("sample-helper", {"sample_helper/__init__.py": ""}, requires=("library-that-nothing-carries",))
        ),
        422,
        "adapter-library-missing",
    ),
    "a-module-with-a-standard-library-name": Refused(
        lambda: _with(_library("sample-helper", {"json/__init__.py": ""})), 422, "adapter-module-collision"
    ),
    "a-member-that-nothing-accounts-for": Refused(
        lambda: _with({"stray/notes.txt": "notes"}), 422, "adapter-file-unexpected-member"
    ),
    "byte-code-in-the-adapter-package": Refused(
        lambda: _with({"infrahub_sync_sample/__pycache__/adapter.cpython-313.pyc": b"\x00"}),
        422,
        "adapter-file-unexpected-member",
    ),
    "a-record-hash-of-other-content-with-the-same-size-and-crc-32": Refused(
        lambda: _with(_lying_record()), 422, "adapter-file-record-mismatch"
    ),
    "an-entry-outside-the-file": Refused(
        lambda: _file(
            entry={
                "adapter": "infrahub_sync_sample.adapter:SampleAdapter",
                "model": "package_outside_the_file.adapter:SampleModel",
            }
        ),
        422,
        "adapter-entry-outside-file",
    ),
    "compiled-code-in-the-adapter-package-of-a-compiled-adapter-project": Refused(
        _compiled_adapter_project, 422, "adapter-compiled-code-not-supported"
    ),
    "compiled-code-in-the-adapter-package-of-a-pure-adapter-project": Refused(
        lambda: _with({"infrahub_sync_sample/_speedups.so": b"\x7fELF"}), 422, "adapter-compiled-code-not-supported"
    ),
}


@pytest.mark.parametrize("case", list(REFUSALS.values()), ids=list(REFUSALS))
def test_a_refused_file_leaves_no_row_and_no_object_and_one_refusal_event(
    deployment: Callable[..., Deployment], case: Refused
) -> None:
    site = deployment(**case.settings)
    data = case.data()

    response = site.install(data)

    error = _error(response)
    assert (response.status_code, error["code"]) == (case.status, case.code), error["message"]
    assert error["status"] == case.status
    if case.details is not None:
        assert error["details"] == case.details
    assert site.rows() == []
    assert site.objects() == []
    assert site.api.store.read_active_version("sample") is None
    (event,) = site.events()
    assert (event.event_type, event.operation, event.outcome) == (REFUSED, "adapter-install", "rejected")
    assert event.actor == site.api.identifier("root")
    assert event.details is not None
    assert event.details.cause == case.code
    versions = [related.id for related in event.related if related.kind == "adapter_version"]
    assert versions == ([] if case.named is None else [case.named])
    if case.status != 413:
        assert event.details.sha256 == hashlib.sha256(data).hexdigest()
    repeated = CONTENT_MARKER in site.api.stored_text()
    assert not repeated


# --- The reserved names (FR-020, SC-016) --------------------------------------------------------


@pytest.mark.parametrize("name", ["infrahub", "genericrestapi", "netbox"])
def test_a_check_of_a_file_under_a_reserved_name_is_refused_and_names_it(
    deployment: Callable[..., Deployment], name: str
) -> None:
    site = deployment(image_adapter_names=frozenset({"netbox"}))

    response = site.install(_file(name=name), check=True)

    error = _error(response)
    assert (response.status_code, error["code"], error["details"]) == (422, "adapter-name-reserved", {"name": name})
    assert repr(name) in error["message"]
    assert site.rows() == []
    assert [event.details.cause for event in site.events(REFUSED) if event.details] == ["adapter-name-reserved"]


def test_a_name_that_the_image_does_not_carry_is_installed(deployment: Callable[..., Deployment]) -> None:
    """An extended maintained adapter carries its own name (spec.md, second session of 2026-11-30)."""
    site = deployment(image_adapter_names=frozenset({"netbox"}))

    response = site.install(_file(name="netbox-acme"))

    assert response.status_code == 201, response.text
    assert site.rows() == [("netbox-acme", "1.0.0", "registered")]


@pytest.mark.parametrize(
    ("name", "release_tag", "refused"),
    [
        ("infrahub", True, True),
        ("genericrestapi", True, True),
        ("netbox", False, True),
        ("netbox", True, False),
        ("netbox-acme", False, False),
    ],
)
def test_the_shared_check_accepts_a_name_of_the_image_from_a_source_only_at_a_release_tag_of_the_opsmill_repository(
    name: str,
    release_tag: bool,  # noqa: FBT001
    refused: bool,  # noqa: FBT001
) -> None:
    """A source archive passes no release tag; the adapter source route (T163) sets it after it checks the tag.

    The prebuilt file route has a check of its own, :func:`check_reserved_file_name` (T181).
    """
    if not refused:
        check_reserved_name(name, "1.0.0", image_names=frozenset({"netbox"}), opsmill_release_tag=release_tag)
        return
    with pytest.raises(AdapterFileRefusedError) as error:
        check_reserved_name(name, "1.0.0", image_names=frozenset({"netbox"}), opsmill_release_tag=release_tag)
    assert (error.value.code, error.value.details, error.value.name) == ("adapter-name-reserved", {"name": name}, name)
    assert OPSMILL_REPOSITORY == "https://github.com/opsmill/infrahub-sync"


@pytest.mark.parametrize(
    ("name", "allow", "refused"),
    [
        ("infrahub", True, True),
        ("genericrestapi", True, True),
        ("netbox", False, True),
        ("netbox", True, False),
        ("netbox-acme", False, False),
        ("netbox-acme", True, False),
    ],
)
def test_the_check_of_a_prebuilt_file_accepts_a_name_of_the_image_only_with_the_option(
    name: str,
    allow: bool,  # noqa: FBT001
    refused: bool,  # noqa: FBT001
) -> None:
    """Decision of 2026-12-01 (T181): `infrahub` and `genericrestapi` stay refused with the option."""
    if not refused:
        check_reserved_file_name(name, "1.0.0", image_names=frozenset({"netbox"}), allow_reserved_name=allow)
        return
    with pytest.raises(AdapterFileRefusedError) as error:
        check_reserved_file_name(name, "1.0.0", image_names=frozenset({"netbox"}), allow_reserved_name=allow)
    assert (error.value.code, error.value.details, error.value.name) == ("adapter-name-reserved", {"name": name}, name)
    if name == "netbox":
        assert "allow_reserved_name" in str(error.value)
        assert "--allow-reserved-name" in str(error.value)


# --- A prebuilt file under a reserved name, with the option (decision of 2026-12-01, T181) ------


IMAGE_NAMES = frozenset({"netbox", "nautobot"})


def _later(site: Deployment) -> None:
    """Move the clock of the deployment, so the history of a case has one order."""
    site.api.clock.now += timedelta(minutes=1)


def _activate(site: Deployment, name: str, version: str, *, key: str | None = None) -> Response:
    _later(site)
    headers = {**site.api.token_headers("root"), "Idempotency-Key": key or _key()}
    return site.send("POST", f"/adapters/{name}/activate", headers=headers, json={"version": version, "reason": REASON})


def test_a_name_of_the_image_with_the_option_is_installed_and_the_override_is_recorded_and_shown(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment(image_adapter_names=IMAGE_NAMES)
    data = _file(name="netbox", version="1.5.1")

    response = site.install(data, allow_reserved_name=True)

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["adapter"]["name"], body["adapter"]["version"], body["reserved_name_override"]) == (
        "netbox",
        "1.5.1",
        True,
    )
    row = site.api.store.read_adapter_version("netbox", "1.5.1")
    assert row is not None
    assert row.origin == "api"
    (entry,) = site.api.store.read_adapter_history("netbox").items
    assert (entry.action, entry.source_kind, entry.reserved_name_override) == ("install", "file", True)
    (event,) = site.events(INSTALLED)
    assert event.details is not None
    assert (event.details.source_kind, event.details.reserved_name_override) == ("file", True)
    history = site.get("/adapters/netbox/history").json()["items"]
    assert [(item["action"], item["reserved_name_override"]) for item in history] == [("install", True)]
    adapter = site.get("/adapters/netbox").json()
    assert (adapter["active"]["version"], adapter["active"]["reserved_name_override"]) == ("1.5.1", True)
    (listed,) = site.get("/adapters").json()["items"]
    assert listed["active"]["reserved_name_override"] is True


def test_an_adapter_manager_who_is_not_an_administrator_uses_the_option_and_the_override_is_recorded(
    deployment: Callable[..., Deployment],
) -> None:
    """The option needs no administrator: it is the trust of installing and activating any prebuilt file."""
    site = deployment(image_adapter_names=IMAGE_NAMES)
    alice = site.api.identifier("alice")

    response = site.install(_file(name="netbox", version="1.5.1"), account="alice", allow_reserved_name=True)

    assert response.status_code == 201, response.text
    assert response.json()["reserved_name_override"] is True
    (entry,) = site.api.store.read_adapter_history("netbox").items
    assert (entry.action, entry.actor, entry.reserved_name_override) == ("install", alice, True)
    (event,) = site.events(INSTALLED)
    assert event.actor == alice
    assert event.details is not None
    assert event.details.reserved_name_override is True


@pytest.mark.parametrize("name", ["infrahub", "genericrestapi"])
def test_the_option_does_not_install_a_name_that_is_part_of_sync(
    deployment: Callable[..., Deployment], name: str
) -> None:
    site = deployment(image_adapter_names=IMAGE_NAMES)

    response = site.install(_file(name=name), allow_reserved_name=True)

    error = _error(response)
    assert (response.status_code, error["code"], error["details"]) == (422, "adapter-name-reserved", {"name": name})
    assert "part of Sync" in error["message"]
    assert site.rows() == []
    assert site.objects() == []
    assert [event.details.cause for event in site.events(REFUSED) if event.details] == ["adapter-name-reserved"]


def test_without_the_option_a_name_of_the_image_is_refused_and_the_message_names_the_option(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment(image_adapter_names=IMAGE_NAMES)

    response = site.install(_file(name="netbox"))

    error = _error(response)
    assert (response.status_code, error["code"], error["details"]) == (422, "adapter-name-reserved", {"name": "netbox"})
    assert "--allow-reserved-name" in error["message"]
    assert site.rows() == []


def test_the_option_with_a_name_that_is_not_reserved_records_nothing_special(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment(image_adapter_names=IMAGE_NAMES)
    data = _file(name="netbox-acme")

    response = site.install(data, allow_reserved_name=True)

    assert response.status_code == 201, response.text
    assert response.json()["reserved_name_override"] is False
    (entry,) = site.api.store.read_adapter_history("netbox-acme").items
    assert entry.reserved_name_override is False
    (event,) = site.events(INSTALLED)
    assert event.details is not None
    assert event.details.reserved_name_override is None
    assert site.get("/adapters/netbox-acme").json()["active"]["reserved_name_override"] is False


def test_a_check_with_the_option_answers_the_override_and_stores_nothing(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment(image_adapter_names=IMAGE_NAMES)

    response = site.install(_file(name="netbox"), check=True, allow_reserved_name=True)

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["check"], body["history_id"], body["reserved_name_override"]) == (True, None, True)
    assert site.rows() == []
    assert site.objects() == []
    assert site.events(INSTALLED) == []


def test_the_same_key_with_another_value_of_the_option_is_not_the_same_request(
    deployment: Callable[..., Deployment],
) -> None:
    """The option is part of the fingerprint of the receipt; a refusal releases its receipt."""
    site = deployment(image_adapter_names=IMAGE_NAMES)
    data = _file(name="netbox")

    refused = site.install(data, key="reserved-key")
    accepted = site.install(data, key="reserved-key", allow_reserved_name=True)
    without = site.install(data, key="reserved-key")

    assert (refused.status_code, _error(refused)["code"]) == (422, "adapter-name-reserved")
    assert accepted.status_code == 201, accepted.text
    assert (without.status_code, _error(without)["code"]) == (409, "idempotency-conflict")
    again = site.install(data, key="reserved-key", allow_reserved_name=True)
    assert (again.status_code, again.json()) == (201, accepted.json())


def test_an_activation_of_a_version_installed_with_the_option_copies_the_override(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment(image_adapter_names=IMAGE_NAMES)
    assert site.install(_file(name="netbox", version="1.5.1"), allow_reserved_name=True).status_code == 201
    _later(site)
    assert site.install(_file(name="netbox", version="1.5.2"), allow_reserved_name=True).status_code == 201

    response = _activate(site, "netbox", "1.5.1")

    assert response.status_code == 200, response.text
    assert response.json()["reserved_name_override"] is True
    history = site.get("/adapters/netbox/history").json()["items"]
    assert [(item["action"], item["version"], item["reserved_name_override"]) for item in history] == [
        ("activate", "1.5.1", True),
        ("install", "1.5.2", True),
        ("install", "1.5.1", True),
    ]
    activated = site.events("infrahub_sync.adapter.activated")
    assert [event.details.reserved_name_override for event in activated if event.details] == [True]
    adapter = site.get("/adapters/netbox").json()
    assert (adapter["active"]["version"], adapter["active"]["reserved_name_override"]) == ("1.5.1", True)


def _start(site: Deployment, directory: Path, files: dict[str, bytes], name: str = "netbox") -> ImageAdaptersResult:
    """Run the start step with an image that carries ``files``, by version, under ``name``."""
    directory.mkdir(parents=True, exist_ok=True)
    listed = []
    for version, data in files.items():
        (directory / f"{name}-{version}.adapter.zip").write_bytes(data)
        listed.append(ImageAdapterFile(name=name, version=version, sha256=hashlib.sha256(data).hexdigest()))
    _later(site)
    return register_image_adapters(
        site.api.store, directory=directory, listed=listed, machine="x86_64", now=site.api.clock.now
    )


def test_an_activation_of_the_version_of_the_image_does_not_carry_the_override(
    deployment: Callable[..., Deployment], tmp_path: Path
) -> None:
    site = deployment(image_adapter_names=IMAGE_NAMES)
    assert _start(site, tmp_path / "image", {"1.5.0": _file(name="netbox", version="1.5.0")}).failed == 0
    _later(site)
    assert site.install(_file(name="netbox", version="1.5.1"), allow_reserved_name=True).status_code == 201

    response = _activate(site, "netbox", "1.5.0")

    assert response.status_code == 200, response.text
    assert response.json()["reserved_name_override"] is False
    newest = site.get("/adapters/netbox/history").json()["items"][0]
    assert (newest["action"], newest["source"]["kind"], newest["reserved_name_override"]) == (
        "activate",
        "image",
        False,
    )


def test_a_start_keeps_the_version_installed_with_the_option_active(
    deployment: Callable[..., Deployment], tmp_path: Path
) -> None:
    """The start rule: an active version that can run stays active; the image version is kept (FR-032)."""
    site = deployment(image_adapter_names=IMAGE_NAMES)
    installed = _file(name="netbox", version="1.5.1")
    assert site.install(installed, allow_reserved_name=True).status_code == 201

    result = _start(site, tmp_path / "image", {"1.5.0": _file(name="netbox", version="1.5.0")})

    assert (result.failed, result.registered, result.activated) == (0, ("netbox@1.5.0",), ())
    active = site.api.store.read_active_version("netbox")
    assert active is not None
    assert active.adapter_version == "1.5.1"
    assert site.rows() == [("netbox", "1.5.0", "registered"), ("netbox", "1.5.1", "registered")]
    assert [entry.action for entry in site.api.store.read_adapter_history("netbox").items] == ["install"]


def test_a_start_whose_image_carries_the_same_version_with_another_checksum_changes_nothing(
    deployment: Callable[..., Deployment], tmp_path: Path
) -> None:
    """A version does not change (FR-014): the start skips the file of the image and completes."""
    site = deployment(image_adapter_names=IMAGE_NAMES)
    installed = _file(name="netbox", version="1.5.1")
    assert site.install(installed, allow_reserved_name=True).status_code == 201
    other = _with({"infrahub_sync_sample/extra.py": "EXTRA = 1\n"}, name="netbox", version="1.5.1")

    result = _start(site, tmp_path / "image", {"1.5.1": other})

    assert (result.failed, result.registered, result.activated, result.present) == (0, (), (), 1)
    row = site.api.store.read_adapter_version("netbox", "1.5.1")
    assert row is not None
    assert (row.sha256, row.origin) == (hashlib.sha256(installed).hexdigest(), "api")
    active = site.api.store.read_active_version("netbox")
    assert active is not None
    assert active.adapter_version == "1.5.1"


def test_the_settings_of_the_process_reserve_the_names_of_the_list_of_the_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    files = (
        ImageAdapterFile(name="netbox", version="1.0.0", sha256="a" * 64),
        ImageAdapterFile(name="nautobot", version="1.0.0", sha256="b" * 64),
    )
    monkeypatch.setattr(adapter_actions_module, "image_adapter_files", lambda: files)

    assert process_adapter_settings({}).image_adapter_names == frozenset({"netbox", "nautobot"})


def test_a_refusal_for_the_libraries_lists_each_finding_with_its_code(deployment: Callable[..., Deployment]) -> None:
    site = deployment()
    library = _library(
        "sample-helper",
        {"sample_helper/__init__.py": ""},
        requires=(f"{_PROVIDED_LIBRARY.name}<0.0.1", "library-that-nothing-carries"),
    )

    response = site.install(_with(library))

    error = _error(response)
    assert response.status_code == 422
    codes = [finding["code"] for finding in error["details"]["findings"]]
    assert set(codes) == {"adapter-library-version", "adapter-library-missing"}
    assert error["code"] == codes[0]
    # The message names the library and both versions (User Story 4, scenario 3).
    version_message = next(
        finding["message"] for finding in error["details"]["findings"] if finding["code"] == "adapter-library-version"
    )
    assert _PROVIDED_LIBRARY.name in version_message
    assert "<0.0.1" in version_message
    assert _PROVIDED_LIBRARY.version in version_message


def test_a_body_above_the_limit_is_refused_from_its_stated_length_and_when_it_states_none(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    size = LIMITS.max_file_bytes + 1

    def chunks() -> Iterator[bytes]:
        for _ in range(size // KIBIBYTE + 1):
            yield b"\0" * KIBIBYTE

    stated = site.install(b"\0" * size)
    streamed = site.install(chunks())

    for response in (stated, streamed):
        assert (response.status_code, _error(response)["code"]) == (413, "adapter-file-too-large")
    assert site.rows() == []
    assert site.objects() == []
    assert [event.details.cause for event in site.events() if event.details] == ["adapter-file-too-large"] * 2


def test_a_file_of_exactly_the_limit_is_read(deployment: Callable[..., Deployment]) -> None:
    data = _file()
    site = deployment(limits=replace(LIMITS, max_file_bytes=len(data)))

    assert site.install(data).status_code == 201


def test_a_failure_of_the_object_store_answers_503_and_records_nothing(
    deployment: Callable[..., Deployment], monkeypatch: pytest.MonkeyPatch
) -> None:
    site = deployment()

    def fail(*_arguments: object) -> str:
        raise AdapterFileStoreError

    monkeypatch.setattr(site.api.store, "put_adapter_file", fail)

    response = site.install(_file(), key="store-down")

    assert (response.status_code, _error(response)["code"]) == (503, "object-store-unavailable")
    assert site.rows() == []
    assert site.events() == []

    monkeypatch.undo()
    # The receipt was released, so the same key installs the file once the object store answers.
    again = Deployment(site.api, site.root).install(_file(), key="store-down")
    assert again.status_code == 201, again.text


# --- Who may act (FR-016, FR-017) ---------------------------------------------------------------


def test_an_account_without_manage_adapters_is_refused_and_the_refusal_is_recorded(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()

    response = site.install(_file(), account="observer")

    assert (response.status_code, _error(response)["code"]) == (403, "forbidden")
    assert site.rows() == []
    assert site.objects() == []
    (event,) = site.events()
    assert (event.event_type, event.operation, event.outcome) == (REFUSED, "adapter-install", "refused-authorization")
    assert event.actor == site.api.identifier("observer")
    assert event.details is not None
    assert event.details.cause == "manage-adapters"
    assert event.details.sha256 is None


def test_a_refused_account_is_answered_before_the_file_limit_is_applied(deployment: Callable[..., Deployment]) -> None:
    site = deployment()

    response = site.install(b"\0" * (LIMITS.max_file_bytes + 1), account="observer")

    assert (response.status_code, _error(response)["code"]) == (403, "forbidden")
    assert [event.outcome for event in site.events()] == ["refused-authorization"]


class _CountingBody:
    """Pass every request to the application, and count the parts of the request body that it asks for."""

    def __init__(self, application: Any) -> None:  # noqa: ANN401 - an ASGI application.
        self._application = application
        self.parts_read = 0

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:  # noqa: ANN401 - the ASGI signature.
        async def counted() -> Any:  # noqa: ANN401 - an ASGI message.
            self.parts_read += 1
            return await receive()

        await self._application(scope, counted, send)


UNREAD_REFUSALS: dict[str, tuple[str | None, bool, int, str]] = {
    # The account, whether the request has a key, and the answer.
    "an-account-without-manage-adapters": ("observer", True, 403, "forbidden"),
    "no-token": (None, True, 401, "unauthenticated"),
    "no-idempotency-key": ("root", False, 422, "idempotency-key-required"),
    "a-stated-length-above-the-limit": ("root", True, 413, "adapter-file-too-large"),
}


@pytest.mark.parametrize("case", list(UNREAD_REFUSALS))
def test_a_request_refused_before_the_checks_of_the_file_has_no_byte_of_its_body_read(
    deployment: Callable[..., Deployment], case: str
) -> None:
    """The gate reads nothing of a body that it refuses for its sender, its key or its stated length."""
    account, with_key, status, code = UNREAD_REFUSALS[case]
    site = deployment()
    counting = _CountingBody(site.api.client.app)
    headers = {} if account is None else site.api.token_headers(account)
    if with_key:
        headers["Idempotency-Key"] = _key()

    response = TestClient(counting).post(
        INSTALL_PATH, headers=headers, params={"reason": REASON}, content=b"\0" * (LIMITS.max_file_bytes + 1)
    )

    assert (response.status_code, _error(response)["code"]) == (status, code)
    assert counting.parts_read == 0
    assert site.rows() == []
    assert site.objects() == []


def test_an_accepted_install_reads_the_body(deployment: Callable[..., Deployment]) -> None:
    """The count of the case above is not always zero: an install that is accepted reads its body."""
    site = deployment()
    counting = _CountingBody(site.api.client.app)
    headers = {**site.api.token_headers("root"), "Idempotency-Key": _key()}

    response = TestClient(counting).post(INSTALL_PATH, headers=headers, params={"reason": REASON}, content=_file())

    assert response.status_code == 201, response.text
    assert counting.parts_read > 0


def test_an_adapter_manager_lists_the_adapters_and_views_an_adapter_and_a_version(
    deployment: Callable[..., Deployment],
) -> None:
    site = deployment()
    data = _file()
    installed = site.install(data).json()

    listed = site.get("/adapters")
    adapter = site.get("/adapters/sample")
    viewed = site.get("/adapters/sample/versions/1.0.0")

    assert listed.status_code == 200, listed.text
    (item,) = listed.json()["items"]
    assert listed.json()["next_cursor"] is None
    active = item.pop("active")
    assert item == {"name": "sample", "kept_versions": ["1.0.0"], "newer_maintained_version": None, "configurations": 0}
    assert active == {
        "version": "1.0.0",
        "sha256": hashlib.sha256(data).hexdigest(),
        "origin": "api",
        "origin_text": "installed through the Sync API",
        "source": {
            "kind": "file",
            "sha256": None,
            "adapter_source": None,
            "address": None,
            "reference": None,
            "directory": None,
            "commit": None,
        },
        "supports_this_sync_version": True,
        "activated_by": "root",
        "activated_at": active["activated_at"],
        "reserved_name_override": False,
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
    assert site.install(_file(allowed_settings=["records_path", "encoding"])).status_code == 201
    package = sample_package_data("sample-prod", encoding="utf-8")
    config = site.api.store.create_configuration(ConfigurationPackage.model_validate(package))
    assert site.install(_file(version="2.0.0")).status_code == 201
    site.api.store.remove_adapter_version("sample", "1.0.0", actor=site.api.identifier("root"))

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
    assert site.install(path.read_bytes()).status_code == 201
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
        assert site.install(_file(name=name, version=version)).status_code == 201

    def keys(response: Response) -> list[tuple[str, str, list[str]]]:
        assert response.status_code == 200, response.text
        return [(item["name"], item["active"]["version"], item["kept_versions"]) for item in response.json()["items"]]

    assert keys(site.get("/adapters")) == [("other", "2.0.0", ["2.0.0"]), ("sample", "1.1.0", ["1.0.0", "1.1.0"])]
    assert keys(site.get("/adapters", params={"name": "sample"})) == [("sample", "1.1.0", ["1.0.0", "1.1.0"])]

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
    assert site.install(_file()).status_code == 201
    older = replace(site.settings, provided=replace(site.settings.provided, sync_version="0.9.0"))
    viewed = AdapterActions(site.api.service, older).read_version("sample", "1.0.0")

    assert viewed.supports_this_sync_version is False
    assert site.get("/adapters/sample/versions/1.0.0").json()["supports_this_sync_version"] is True


def test_the_list_names_a_newer_version_that_a_start_added(deployment: Callable[..., Deployment]) -> None:
    """Decision E: a version of the image ordered after the active version is shown, not activated."""
    site = deployment()
    assert site.install(_file()).status_code == 201
    new = site.api.store.read_adapter_version("sample", "1.0.0")
    assert new is not None
    image = new.model_copy(update={"adapter_version": "1.2.0", "origin": "image", "sha256": "e" * 64})
    site.api.store.register_adapter_version(
        NewAdapterVersion.model_validate(image.model_dump(include=set(NewAdapterVersion.model_fields))),
        actor=site.api.identifier("root"),
    )

    (item,) = site.get("/adapters").json()["items"]

    assert item["newer_maintained_version"] == "1.2.0"
    assert item["active"]["version"] == "1.0.0"


# --- The settings of the process ----------------------------------------------------------------


def test_the_settings_of_the_process_come_from_the_environment_and_the_sync_package() -> None:
    settings = process_adapter_settings(
        {
            ADAPTER_FILE_MAX_BYTES_ENV: "1000",
            ADAPTER_UNPACKED_MAX_BYTES_ENV: "2000",
            ADAPTER_MAX_MEMBERS_ENV: "30",
        }
    )

    assert settings.limits == ArchiveLimits(max_file_bytes=1000, max_unpacked_bytes=2000, max_members=30)
    assert settings.provided == packaged_provided_libraries()


def test_the_default_limits_of_the_settings() -> None:
    settings = process_adapter_settings({})

    assert settings.limits == ArchiveLimits(
        max_file_bytes=64 * KIBIBYTE * KIBIBYTE, max_unpacked_bytes=256 * KIBIBYTE * KIBIBYTE, max_members=40_000
    )


def test_an_application_built_without_settings_applies_those_of_the_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _file()
    monkeypatch.setenv(ADAPTER_FILE_MAX_BYTES_ENV, str(len(data) - 1))
    refusing = Deployment(build_account_api(tmp_path / "small", monkeypatch), tmp_path / "small")
    # The setting is read when the application is built: a later change of the environment changes nothing.
    monkeypatch.setenv(ADAPTER_FILE_MAX_BYTES_ENV, str(len(data) * 10))

    refused = refusing.install(data)

    assert (refused.status_code, _error(refused)["code"]) == (413, "adapter-file-too-large")


@pytest.mark.parametrize(
    "variable",
    [ADAPTER_FILE_MAX_BYTES_ENV, ADAPTER_UNPACKED_MAX_BYTES_ENV, ADAPTER_MAX_MEMBERS_ENV],
)
def test_the_sync_api_does_not_start_with_a_setting_that_is_not_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str
) -> None:
    monkeypatch.setenv(variable, "not-accepted")

    with pytest.raises(ValueError, match=variable) as refused:
        build_account_api(tmp_path, monkeypatch)

    assert "not-accepted" not in str(refused.value)
