"""Rows of the test adapter ``sample`` and sync configurations whose source names it (spec 031).

The row of an adapter version holds the declaration of its file and no byte of the file, so a
test of the registry writes the row from the declaration of the fixture project, without
building the adapter file. Version 1.0.0 allows the settings ``records_path`` and ``encoding``.
Version 1.1.0 allows ``records_path`` only, so a sync configuration that sets ``encoding`` is valid with
1.0.0 and has an error finding with 1.1.0.
"""

from __future__ import annotations

import hashlib
import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, read_archive, unpack
from infrahub_sync.adapter_files.declaration import parse_declaration
from infrahub_sync.adapter_files.git_runtime import directory_digest
from infrahub_sync.adapter_files.libraries import stored_libraries
from infrahub_sync.product_store import InstallSource, NewAdapterVersion
from infrahub_sync.product_store.adapter_installs import expire_sources
from infrahub_sync.product_store.adapter_sources_stored import StoredSource, pack_source
from tests.configuration.validation_configurations import configuration_data
from tests.conftest import SAMPLE_ADAPTER_PROJECTS

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub_sync.adapter_files.archive import ArchiveView
    from infrahub_sync.product_store import AdapterAction, AdapterVersion, ProductProjection
    from infrahub_sync.product_store.adapter_versions import AdapterVersionChange

SAMPLE = "sample"
ADMIN = "acct_" + "a" * 32
T0 = datetime(2026, 11, 25, 9, 0, tzinfo=UTC)
# The source of an install of a test: an adapter source, the only source of an install by an account
# since the install of a prebuilt file and of an uploaded source archive were removed (T217).
SAMPLE_SOURCE = InstallSource(
    kind="adapter-source",
    details={
        "adapter_source": "acme",
        "address": "https://git.example.com/acme/adapters.git",
        "reference": "v1.0.0",
        "commit": "d" * 40,
    },
)
# The directory of the test adapter in the repository of :data:`SAMPLE_SOURCE`.
SAMPLE_DIRECTORY = "adapters/sample"
# The source of an install whose version a run loads: a Git install records the runtime ``git-directory``.
SAMPLE_GIT_SOURCE = InstallSource(kind="adapter-source", details={**SAMPLE_SOURCE.details, "runtime": "git-directory"})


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
    declaration = _sample_declaration(version, sync_versions=sync_versions, as_version=as_version)
    files = sample_source_files(version, sync_versions=sync_versions, as_version=as_version)
    stored = pack_source(files)
    return NewAdapterVersion.model_validate(
        {
            "adapter_name": declaration["name"],
            "adapter_version": declaration["version"],
            "sha256": stored.sha256,
            "declaration": declaration,
            "sync_versions": declaration["sync_versions"],
            "libraries": '{"libraries":[]}',
            "origin": "api",
            "adapter_source_name": SAMPLE_SOURCE.details["adapter_source"],
            "adapter_source_address": SAMPLE_SOURCE.details["address"],
            "git_reference": SAMPLE_SOURCE.details["reference"],
            "directory": SAMPLE_DIRECTORY,
            "git_commit": SAMPLE_SOURCE.details["commit"],
            "lock_sha256": hashlib.sha256(files["uv.lock"]).hexdigest(),
        }
    )


def _sample_declaration(
    version: str, *, sync_versions: str | None = None, as_version: str | None = None
) -> dict[str, Any]:
    declaration = sample_declaration(version)
    if sync_versions is not None:
        declaration["sync_versions"] = sync_versions
    if as_version is not None:
        declaration["version"] = as_version
    return declaration


def sample_source_files(
    version: str, *, sync_versions: str | None = None, as_version: str | None = None
) -> dict[str, bytes]:
    """Return the files of the stored source of one version of the test adapter, by their path.

    They are the files of the fixture project, with the declaration that :func:`new_sample_version`
    records, so the checksum of the source changes with ``sync_versions`` and ``as_version``.
    """
    project = SAMPLE_ADAPTER_PROJECTS / version
    files = {
        path.relative_to(project).as_posix(): path.read_bytes()
        for path in sorted(project.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }
    declaration = _sample_declaration(version, sync_versions=sync_versions, as_version=as_version)
    files["infrahub-sync-adapter.json"] = json.dumps(declaration, sort_keys=True, indent=2).encode()
    return files


def sample_stored_source(
    version: str, *, sync_versions: str | None = None, as_version: str | None = None
) -> StoredSource:
    """Return the stored source whose checksum the row of :func:`new_sample_version` holds."""
    return pack_source(sample_source_files(version, sync_versions=sync_versions, as_version=as_version))


def install_sample(  # noqa: PLR0913 - one argument for each fact of an install that a case changes.
    projection: ProductProjection,
    version: str,
    *,
    as_version: str | None = None,
    now: datetime = T0,
    reason: str = "a test install",
    check: bool = False,
) -> AdapterAction:
    """Install one version of the test adapter from an adapter source, as the install of a build job does (T131).

    No object is stored: no version is an adapter file (spec 031, T222). No event is written.
    """
    new = new_sample_version(version, as_version=as_version)
    return projection.install_adapter_version(
        new,
        stored_source=sample_stored_source(version, as_version=as_version),
        actor=ADMIN,
        reason=reason,
        source=SAMPLE_SOURCE,
        check=check,
        now=now,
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


def expire_versions(
    projection: ProductProjection, adapter_name: str, *, keep: str = "", now: datetime = T0
) -> tuple[AdapterVersionChange, ...]:
    """Run the expiry task for one adapter, as the transaction of an install does, and return what it removed.

    ``keep`` stands for the active version: the expiry task keeps it and each version that an unfinished
    run uses, and removes the stored source of every other ``registered`` version, which moves to
    ``removed`` by ``sync:expiry`` (FR-096). A test uses it to get a removed version from rows that it
    registered without an install. No event is written.
    """
    # The statement of the install transaction, run on its own.
    records = cast("Any", projection._records)  # pylint: disable=protected-access
    with records._transaction() as cursor:
        return expire_sources(cursor, records._sql, adapter_name, keep, now=now)


def registered_sample(projection: ProductProjection, version: str) -> AdapterVersion:
    """Return the row of one registered version of the test adapter."""
    found = projection.read_adapter_version(SAMPLE, version)
    assert found is not None
    return found


def sample_configuration_data(
    name: str = "sample-prod",
    *,
    encoding: str | None = None,
    **settings: Any,  # noqa: ANN401
) -> dict[str, Any]:
    """Return a valid sync configuration whose source names the test adapter, as mutable content.

    With ``encoding``, the source sets the setting that only version 1.0.0 allows. ``settings``
    adds other source settings.
    """
    data = configuration_data(name)
    source_settings: dict[str, Any] = {"records_path": "records.json", **settings}
    if encoding is not None:
        source_settings["encoding"] = encoding
    data["configuration"]["source"] = {"name": SAMPLE, "settings": source_settings}
    return data


def _staged(content: bytes | Path) -> tuple[bytes, ArchiveView, str]:
    """Return the bytes of an adapter file, its archive view, and the digest of the directory it unpacks to.

    The digest is the one that a worker computes for the directory of a Git install
    (:func:`infrahub_sync.adapter_files.git_runtime.directory_digest`), so the row of the version
    holds it as its checksum, and :func:`recover_sample_directory` gives the same directory again.
    """
    data = content if isinstance(content, bytes) else content.read_bytes()
    view = read_archive(data, DEFAULT_ARCHIVE_LIMITS)
    with tempfile.TemporaryDirectory(prefix="sample-adapter-") as work:
        directory = Path(work) / "runtime"
        unpack(data, directory, DEFAULT_ARCHIVE_LIMITS)
        digest = directory_digest(directory, DEFAULT_ARCHIVE_LIMITS)
    _STAGED[digest] = data
    return data, view, digest


# The adapter files whose directory :func:`recover_sample_directory` gives, by the digest of that directory.
_STAGED: dict[str, bytes] = {}


def recover_sample_directory(version: AdapterVersion, stored: StoredSource, work: Path) -> Path:
    """Give a run the directory of a version that :func:`install_adapter_file` installed, as a worker installs it.

    It stands for the install of the stored source and of its wheels (``AdapterLoadSettings.install``,
    T241): the loading step checked the SHA-256 of ``stored`` first, and this unpacks the adapter file of
    the version into ``work``.
    """
    del stored
    directory = work / "runtime"
    unpack(_STAGED[version.sha256], directory, DEFAULT_ARCHIVE_LIMITS)
    return directory


def sample_installer(settings: object, *, network: object) -> Callable[[AdapterVersion, StoredSource, Path], Path]:
    """Stand in for ``worker_install.stored_source_installer`` of a worker: the settings and the network are not used."""
    del settings, network
    return recover_sample_directory


def _new_version(view: ArchiveView, sha256: str, libraries: str | None) -> NewAdapterVersion:
    declaration = parse_declaration(view.declaration)
    assert view.declaration is not None
    return NewAdapterVersion.model_validate(
        {
            "adapter_name": declaration.name,
            "adapter_version": declaration.version,
            "sha256": sha256,
            "declaration": json.loads(view.declaration),
            "sync_versions": declaration.sync_versions,
            "libraries": stored_libraries(view) if libraries is None else libraries,
            "origin": "api",
            "adapter_source_name": SAMPLE_SOURCE.details["adapter_source"],
            "adapter_source_address": SAMPLE_SOURCE.details["address"],
            "git_reference": SAMPLE_SOURCE.details["reference"],
            "directory": SAMPLE_DIRECTORY,
            "git_commit": SAMPLE_SOURCE.details["commit"],
            # A stand-in: an adapter file of a test has no lock of its own.
            "lock_sha256": sha256,
        }
    )


def register_adapter_file(
    projection: ProductProjection, content: bytes | Path, *, libraries: str | None = None
) -> AdapterVersion:
    """Record the row of the version that an adapter file holds, as a registration does, and return the row.

    The row holds the checksum of a stored source that holds the file, the declaration and the
    libraries of ``content``. No source is stored: a registration writes no stored source. No event
    is written. ``libraries`` replaces the stored libraries of the row: see
    :func:`libraries_requiring`.
    """
    stored, view = _stored_file(content)
    change = projection.register_adapter_version(_new_version(view, stored.sha256, libraries), actor=ADMIN, now=T0)
    return change.version


def _stored_file(content: bytes | Path) -> tuple[StoredSource, ArchiveView]:
    """Return the stored source that stands for an adapter file, and the archive view of the file.

    The stored source holds the adapter file. The version records its checksum, and a run installs the
    directory with :func:`recover_sample_directory` and checks it against its manifest (spec 031, T241, T243).
    """
    data, view, _digest = _staged(content)
    stored = pack_source({"adapter-file.zip": data})
    _STAGED[stored.sha256] = data
    return stored, view


def install_adapter_file(  # noqa: PLR0913 - one argument for each fact of an install that a case changes.
    projection: ProductProjection,
    content: bytes | Path,
    *,
    now: datetime = T0,
    reason: str = "a test install",
    libraries: str | None = None,
    actor: str = ADMIN,
) -> AdapterAction:
    """Install the version that an adapter file holds as a Git install records it, and return the action.

    The version becomes active. Its source is an adapter source with the runtime ``git-directory``,
    so a run loads it from the directory that :func:`recover_sample_directory` gives. The stored
    source holds the file. No event is written. ``libraries`` replaces the stored libraries of the row: see
    :func:`libraries_requiring`.
    """
    stored, view = _stored_file(content)
    return projection.install_adapter_version(
        _new_version(view, stored.sha256, libraries),
        stored_source=stored,
        actor=actor,
        reason=reason,
        source=SAMPLE_GIT_SOURCE,
        now=now,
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
