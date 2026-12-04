"""Rows of the test adapter ``sample`` and packages whose source names it (spec 031).

The row of an adapter version holds the declaration of its file and no byte of the file, so a
test of the registry writes the row from the declaration of the fixture project, without
building the adapter file. Version 1.0.0 allows the settings ``records_path`` and ``encoding``.
Version 1.1.0 allows ``records_path`` only, so a package that sets ``encoding`` is valid with
1.0.0 and has an error finding with 1.1.0.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, read_archive
from infrahub_sync.adapter_files.declaration import parse_declaration
from infrahub_sync.adapter_files.libraries import stored_libraries
from infrahub_sync.product_store import InstallSource, NewAdapterVersion
from tests.configuration.validation_packages import package_data
from tests.conftest import SAMPLE_ADAPTER_PROJECTS

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sync.product_store import AdapterAction, AdapterVersion, ProductProjection

SAMPLE = "sample"
ADMIN = "acct_" + "a" * 32
T0 = datetime(2026, 11, 25, 9, 0, tzinfo=timezone.utc)


def sample_declaration(version: str) -> dict[str, Any]:
    """Return the declaration of one version of the test adapter, as its project states it."""
    document = SAMPLE_ADAPTER_PROJECTS / version / "infrahub-sync-adapter.json"
    return json.loads(document.read_text(encoding="utf-8"))


def new_sample_version(
    version: str, *, sync_versions: str | None = None, as_version: str | None = None
) -> NewAdapterVersion:
    """Return what a registration records of one version of the test adapter.

    ``sync_versions`` replaces the versions of Sync that the declaration supports. ``as_version``
    gives the declaration of ``version`` another version, for a test that needs more versions than
    the two of the fixture project; its checksum is then another one.
    """
    declaration = sample_declaration(version)
    if sync_versions is not None:
        declaration["sync_versions"] = sync_versions
    if as_version is not None:
        declaration["version"] = as_version
    content = sample_content(declaration)
    return NewAdapterVersion.model_validate(
        {
            "adapter_name": declaration["name"],
            "adapter_version": declaration["version"],
            "sha256": hashlib.sha256(content).hexdigest(),
            "size_bytes": len(content),
            "python_tag": declaration["python_tag"],
            "platform": declaration["platform"],
            "declaration": declaration,
            "sync_versions": declaration["sync_versions"],
            "libraries": '{"libraries":[]}',
            "origin": "api",
        }
    )


def sample_content(declaration: dict[str, Any]) -> bytes:
    """Return the bytes whose checksum a row of :func:`new_sample_version` holds: a stand-in for its file."""
    return json.dumps(declaration, sort_keys=True).encode()


def install_sample(  # noqa: PLR0913 - one argument for each fact of an install that a case changes.
    projection: ProductProjection,
    version: str,
    *,
    as_version: str | None = None,
    now: datetime = T0,
    reason: str = "a test install",
    check: bool = False,
    store_object: bool = True,
) -> AdapterAction:
    """Install one version of the test adapter from a prebuilt file, as the install route will (T131).

    The object is a stand-in with the checksum of the row, stored first unless ``store_object`` is
    false or ``check`` is true. No event is written.
    """
    new = new_sample_version(version, as_version=as_version)
    if store_object and not check:
        projection.put_adapter_file(new.adapter_name, new.adapter_version, sample_content(new.declaration))
    return projection.install_adapter_version(
        new, actor=ADMIN, reason=reason, source=InstallSource(kind="file"), check=check, now=now
    )


def install_samples(projection: ProductProjection, *versions: str) -> None:
    """Install versions of the test adapter in this order; without ``versions``, 1.0.0 then 1.1.0.

    The last version is the active version, as after the installs of an administrator. No event is
    written.
    """
    for version in versions or ("1.0.0", "1.1.0"):
        install_sample(projection, version)


def register_sample(projection: ProductProjection, *versions: str, sync_versions: str | None = None) -> None:
    """Register versions of the test adapter; without ``versions``, both 1.0.0 and 1.1.0."""
    for version in versions or ("1.0.0", "1.1.0"):
        projection.register_adapter_version(
            new_sample_version(version, sync_versions=sync_versions), actor=ADMIN, now=T0
        )


def registered_sample(projection: ProductProjection, version: str) -> AdapterVersion:
    """Return the row of one registered version of the test adapter."""
    found = projection.read_adapter_version(SAMPLE, version)
    assert found is not None
    return found


def sample_package_data(name: str = "sample-prod", *, encoding: str | None = None, **settings: Any) -> dict[str, Any]:  # noqa: ANN401
    """Return a valid package whose source names the test adapter, as mutable content.

    With ``encoding``, the source sets the setting that only version 1.0.0 allows. ``settings``
    adds other source settings.
    """
    data = package_data(name)
    source_settings: dict[str, Any] = {"records_path": "records.json", **settings}
    if encoding is not None:
        source_settings["encoding"] = encoding
    data["configuration"]["source"] = {"name": SAMPLE, "settings": source_settings}
    return data


def register_adapter_file(
    projection: ProductProjection, content: bytes | Path, *, libraries: str | None = None
) -> AdapterVersion:
    """Store an adapter file as an object and record its row, as a registration does, and return the row.

    The row holds the checksum, the size, the declaration and the libraries of ``content``, so a
    run can load the file. No event is written. ``libraries`` replaces
    the stored libraries of the row: see :func:`libraries_requiring`.
    """
    data = content if isinstance(content, bytes) else content.read_bytes()
    view = read_archive(data, DEFAULT_ARCHIVE_LIMITS)
    declaration = parse_declaration(view.declaration)
    assert view.declaration is not None
    checksum = projection.put_adapter_file(declaration.name, declaration.version, data)
    change = projection.register_adapter_version(
        NewAdapterVersion.model_validate(
            {
                "adapter_name": declaration.name,
                "adapter_version": declaration.version,
                "sha256": checksum,
                "size_bytes": len(data),
                "python_tag": declaration.python_tag,
                "platform": declaration.platform,
                "declaration": json.loads(view.declaration),
                "sync_versions": declaration.sync_versions,
                "libraries": stored_libraries(view) if libraries is None else libraries,
                "origin": "api",
            }
        ),
        actor=ADMIN,
        now=T0,
    )
    return change.version


def install_adapter_file(
    projection: ProductProjection,
    content: bytes | Path,
    *,
    now: datetime = T0,
    reason: str = "a test install",
    libraries: str | None = None,
) -> AdapterAction:
    """Store an adapter file as an object and install it, as the install route does, and return the action.

    The version becomes active. No event is written. ``libraries`` replaces the stored libraries
    of the row: see :func:`libraries_requiring`.
    """
    data = content if isinstance(content, bytes) else content.read_bytes()
    view = read_archive(data, DEFAULT_ARCHIVE_LIMITS)
    declaration = parse_declaration(view.declaration)
    assert view.declaration is not None
    checksum = projection.put_adapter_file(declaration.name, declaration.version, data)
    new = NewAdapterVersion.model_validate(
        {
            "adapter_name": declaration.name,
            "adapter_version": declaration.version,
            "sha256": checksum,
            "size_bytes": len(data),
            "python_tag": declaration.python_tag,
            "platform": declaration.platform,
            "declaration": json.loads(view.declaration),
            "sync_versions": declaration.sync_versions,
            "libraries": stored_libraries(view) if libraries is None else libraries,
            "origin": "api",
        }
    )
    return projection.install_adapter_version(
        new, actor=ADMIN, reason=reason, source=InstallSource(kind="file"), now=now
    )


def libraries_requiring(*requirements: str) -> str:
    """Return the stored libraries of a file whose adapter distribution states these requirements.

    The text has the shape that ``stored_libraries`` writes. The test adapter requires no
    library, so a test that needs a requirement on a provided library records it with this text.
    """
    document = {
        "libraries": [
            {
                "name": "infrahub-sync-sample",
                "version": "1.0.0",
                "requires": list(requirements),
                "tags": ["py3-none-any"],
            }
        ]
    }
    return json.dumps(document, sort_keys=True, separators=(",", ":"))
