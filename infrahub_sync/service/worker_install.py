"""The install of an adapter version on a sync worker, from its stored source (spec 031, T241; FR-030, FR-030c).

The loading step of a run (:mod:`infrahub_sync.adapter_files.loading`) reads the stored source of the
version from the product store and checks its SHA-256 against the version row. When the directory of
the version is not installed on this worker, it calls :func:`install_version` through the installer
that :func:`stored_source_installer` returns. The install:

1. applies the rules of a source to the files of the stored source, as data;
2. installs the locked wheels with ``uv`` from the package indexes of this worker, each checked with
   ``--require-hashes`` against the lock, binary wheels only (:mod:`infrahub_sync.adapter_files.worker_download`),
   with the ``uv`` cache below the cache directory of the worker;
3. writes the files of the adapter and of its libraries into the scratch directory that the loading
   step gives, with the declaration of the directory stating the ``python_tag`` and the ``platform``
   of this worker (:func:`infrahub_sync.adapter_files.git_runtime.prepare_directory`);
4. checks the content of the directory: no ``.pth`` file, no entry point of the adapter group, and the
   other checks of a file of the alpha (T231).

The loading step then computes the digest of the directory, writes the manifest and publishes both by
atomic rename (:mod:`infrahub_sync.adapter_files.unpacked_copies`). No run reaches Git (FR-030, T244).
"""

from __future__ import annotations

import platform
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from infrahub_sync.adapter_files.archive import DEFAULT_ARCHIVE_LIMITS, ArchiveLimits
from infrahub_sync.adapter_files.declaration import parse_declaration
from infrahub_sync.adapter_files.git_runtime import prepare_directory
from infrahub_sync.adapter_files.libraries import check_libraries, packaged_provided_libraries, target_of
from infrahub_sync.adapter_files.loading import DEFAULT_CACHE_DIRECTORY, AdapterLoadSettings
from infrahub_sync.adapter_files.process_group import Deadline
from infrahub_sync.adapter_files.source_archive import check_source
from infrahub_sync.product_store.adapter_sources_stored import unpack_source

from .adapter_source_install import FETCH_TIME_LIMIT_SECONDS
from .settings import adapter_max_members, adapter_unpack_dir, adapter_unpacked_max_bytes, runtime_network

if TYPE_CHECKING:
    from collections.abc import Callable

    from infrahub_sync.adapter_files.libraries import ProvidedLibraries
    from infrahub_sync.product_store.adapter_sources_stored import StoredSource
    from infrahub_sync.product_store.models import AdapterVersion

    from .settings import RuntimeNetwork

__all__ = [
    "InstalledContentRefusedError",
    "adapter_load_settings",
    "install_version",
    "stored_source_installer",
    "with_stored_source_install",
]


class InstalledContentRefusedError(RuntimeError):
    """The installed directory breaks a check of the content of a file (T231). Nothing is published.

    Not a refusal with a cause code: the install by an administrator ran the same checks as data,
    so this answers a library whose wheel content differs from its metadata. The loading step fails
    as an ordinary failure with the class of this error (FR-030f). ``code`` is the code of the first
    finding.
    """

    def __init__(self, code: str) -> None:
        super().__init__(f"the installed directory breaks the check {code}")
        self.code = code


def install_version(  # pylint: disable=too-many-arguments
    stored: StoredSource,
    work: Path,
    *,
    network: RuntimeNetwork,
    limits: ArchiveLimits,
    cache_directory: Path | None = None,
    provided: ProvidedLibraries | None = None,
    machine: str | None = None,
    uv: str | None = None,
    libraries: str | None = None,
) -> Path:
    """Install the stored source ``stored`` into the scratch directory ``work``, and return the directory.

    The caller checked the SHA-256 of ``stored`` against the version row. ``network`` holds the
    package indexes, the proxy variables and the certificates of this worker; ``cache_directory`` the
    cache of ``uv``, or ``None`` for a cache in ``work``. ``libraries`` is the text of the stored
    libraries of the version: the ``METADATA`` of the installed wheels is compared with it (FR-102).

    Raises:
        SourceArchiveError: the files of the stored source break a rule of a source.
        LockError: the lock cannot be read.
        DownloadError: a library cannot be installed: ``adapter-package-index-unavailable``,
            ``adapter-library-hash-mismatch``, ``adapter-library-no-wheel`` and the other codes of
            the download step.
        BuildProcessError: a carried library installs a file of the package of the adapter.
        InstalledContentRefusedError: the installed directory breaks a check of its content.
        InstalledRequirementsMismatchError: the ``METADATA`` of an installed wheel differs from
            ``libraries`` (``adapter-library-metadata-mismatch``).
    """
    provided = provided or packaged_provided_libraries()
    source = check_source(unpack_source(stored.content), provided=provided.versions)
    target = target_of(provided, machine or platform.machine())
    prepared = prepare_directory(
        source,
        target=target,
        provided=provided.versions,
        setting=network.setting,
        work=work,
        limits=limits,
        deadline=Deadline.after(FETCH_TIME_LIMIT_SECONDS),
        ca_bundle=network.ca_bundle,
        proxy=network.proxy,
        uv=uv,
        cache_directory=cache_directory,
        libraries=libraries,
    )
    declaration = parse_declaration(prepared.view.declaration)
    findings = check_libraries(prepared.view, declaration, provided, target)
    if findings:
        raise InstalledContentRefusedError(findings[0].code)
    return prepared.directory


def stored_source_installer(
    settings: AdapterLoadSettings, *, network: RuntimeNetwork
) -> Callable[[AdapterVersion, StoredSource, Path], Path]:
    """Return the install of the loading step of this worker: :func:`install_version` with its settings.

    The install compares the installed wheels with the stored libraries of the version (FR-102).
    ``install_version`` is read when the installer is called, so a test can replace it.
    """
    cache = None if settings.cache_directory is None else Path(settings.cache_directory) / "uv"

    def install(version: AdapterVersion, stored: StoredSource, work: Path) -> Path:
        return install_version(
            stored,
            work,
            network=network,
            limits=settings.limits,
            cache_directory=cache,
            libraries=version.libraries,
        )

    return install


def adapter_load_settings(fallback_cache: Path | None = DEFAULT_CACHE_DIRECTORY) -> AdapterLoadSettings:
    """Return the loading settings of this worker, read from its environment, with no install.

    The installed versions are below ``INFRAHUB_SYNC_ADAPTER_UNPACK_DIR``. When it is set, the cache
    of ``uv`` is on the same volume, in ``<unpack directory>/uv`` beside ``installed``, so that ``uv``
    links files instead of copying them (FR-030a, T256). When it is unset, the cache is below
    ``fallback_cache``.

    Raises:
        AdapterSettingsError: a variable holds a value that is not accepted.
    """
    unpack = adapter_unpack_dir()
    return AdapterLoadSettings(
        limits=ArchiveLimits(
            max_file_bytes=DEFAULT_ARCHIVE_LIMITS.max_file_bytes,
            max_unpacked_bytes=adapter_unpacked_max_bytes(),
            max_members=adapter_max_members(),
        ),
        cache_directory=fallback_cache if unpack is None else unpack,
        unpack_directory=unpack,
    )


def with_stored_source_install(settings: AdapterLoadSettings) -> AdapterLoadSettings:
    """Return ``settings`` with the install of a version from its stored source and the indexes of this worker.

    The package index settings are read when a version is installed: a setting that is not
    accepted fails that install (``AdapterSettingsError``), and a version that is ready reads none.
    """

    def install(version: AdapterVersion, stored: StoredSource, work: Path) -> Path:
        return stored_source_installer(settings, network=runtime_network())(version, stored, work)

    return replace(settings, install=install)
