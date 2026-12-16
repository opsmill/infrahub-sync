"""The list of maintained adapters in the Sync package (spec 031, T272; FR-032a, FR-098).

``infrahub_sync/maintained_adapters.json`` names, for each adapter that OpsMill maintains, the
version that this Sync release installs: its ``name``, the ``repository`` address, the
``directory`` of the adapter in that repository, the ``tag`` (``<name>/v<version>``, FR-047) and
the full ``commit`` SHA (decision of T265). The document is ``{"adapters": [...]}``.

A start fetches by commit SHA; the tag is recorded for display only, so a tag moved to another
commit does not change what a start installs (record 0068). The list replaces the list of adapter
files that the Sync image carried. The file is a data file of the Python package, so Sync installed
with ``pip`` carries it too.

The list names the tagged adapters of ``opsmill/infrahub-sync-adapters`` that pass the release check
(:func:`listed_version_causes`) with the default package index. ``ipfabricsync`` is left out: one of
its libraries comes from another package index, so the check gives ``adapter-library-no-wheel`` for
it. The unit tier checks the shape of the shipped list; ``invoke tests.tests-maintained-adapters``
runs the check over it, and CI runs that task (``RELEASING.md``, step 3 of a release).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib import resources
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import urlsplit

from infrahub_sync.adapter_files.git_references import directory_refusal
from infrahub_sync.product_store.models import ADAPTER_NAME_PATTERN, normalized_adapter_version

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from .adapter_actions import AdapterRegistrationSettings

__all__ = [
    "MAINTAINED_ADAPTERS_FILE_NAME",
    "MaintainedAdapter",
    "MaintainedAdaptersListError",
    "listed_version_causes",
    "normalized_address",
    "packaged_maintained_adapters",
    "parse_maintained_adapters",
]

MAINTAINED_ADAPTERS_FILE_NAME: Final = "maintained_adapters.json"
_FIELDS: Final = frozenset({"name", "repository", "directory", "tag", "commit"})
_NAME: Final = re.compile(ADAPTER_NAME_PATTERN)
_COMMIT: Final = re.compile(r"[0-9a-f]{40}")


class MaintainedAdaptersListError(ValueError):
    """The list of maintained adapters does not have the shape of the contract. The message names the rule."""


@dataclass(frozen=True)
class MaintainedAdapter:
    """One entry of the list: the version of an adapter that this Sync release installs."""

    name: str
    repository: str
    directory: str
    tag: str
    commit: str

    @property
    def version(self) -> str:
        """Return the version that the tag names, after ``<name>/v``, in the normalized form of the store.

        An install records the normalized version (``1.2.0-rc1`` becomes ``1.2.0rc1``), so the
        listed version compares with the version of an install and of a pending install.
        """
        return normalized_adapter_version(self.tag.removeprefix(f"{self.name}/v"))


def normalized_address(address: str) -> str:
    """Return the address of a repository in the spelling that compares two addresses.

    The scheme and the host are in lower case; one trailing ``/`` and one trailing ``.git`` (also
    ``.git/``) are removed. The path keeps its letter case. The Adapters page applies the same rule
    to the OpsMill repository (``frontend/src/domain/adapters.ts``).
    """
    parts = urlsplit(address.strip())
    path = parts.path.removesuffix("/").removesuffix(".git")
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}{path}"


def _repository_refused(address: str) -> bool:
    try:
        parts = urlsplit(address)
    except ValueError:
        return True
    return (
        parts.scheme != "https"
        or not parts.hostname
        or "@" in parts.netloc
        or bool(parts.query or parts.fragment)
        or "?" in address
        or "#" in address
        or not parts.path.strip("/")
        or not address.isprintable()
        or any(character.isspace() for character in address)
    )


def _entry(item: Any, position: int) -> MaintainedAdapter:
    where = f"entry {position} of {MAINTAINED_ADAPTERS_FILE_NAME}"
    if not isinstance(item, dict) or set(item) != _FIELDS or not all(isinstance(value, str) for value in item.values()):
        msg = f"{where} must be an object with the text fields {', '.join(sorted(_FIELDS))} and no other field"
        raise MaintainedAdaptersListError(msg)
    name, repository, directory, tag, commit = (
        item["name"],
        item["repository"],
        item["directory"],
        item["tag"],
        item["commit"],
    )
    if not _NAME.fullmatch(name):
        msg = f"{where}: the name {name!r} is not an adapter name"
        raise MaintainedAdaptersListError(msg)
    if _repository_refused(repository):
        msg = f"{where}: the repository of {name!r} must be an https:// address with a host and a path"
        raise MaintainedAdaptersListError(msg)
    if directory_refusal(directory) is not None:
        msg = f"{where}: the directory of {name!r} must be a relative path of the repository"
        raise MaintainedAdaptersListError(msg)
    if not tag.startswith(f"{name}/v") or tag == f"{name}/v":
        msg = f"{where}: the tag of {name!r} must have the form {name}/v<version>"
        raise MaintainedAdaptersListError(msg)
    try:
        normalized_adapter_version(tag.removeprefix(f"{name}/v"))
    except ValueError:
        msg = f"{where}: the tag of {name!r} must have the form {name}/v<version>, with a version that can be ordered"
        raise MaintainedAdaptersListError(msg) from None
    if not _COMMIT.fullmatch(commit):
        msg = f"{where}: the commit of {name!r} must be a full commit SHA of 40 lower-case hexadecimal characters"
        raise MaintainedAdaptersListError(msg)
    return MaintainedAdapter(name=name, repository=repository, directory=directory, tag=tag, commit=commit)


def parse_maintained_adapters(document: bytes) -> tuple[MaintainedAdapter, ...]:
    """Return the entries of a list of maintained adapters, in the order of the document.

    Raises:
        MaintainedAdaptersListError: the document is not JSON, is not ``{"adapters": [...]}``, holds
            an entry outside the rules, or names an adapter twice.
    """
    try:
        parsed = json.loads(document)
    except ValueError:
        msg = f"{MAINTAINED_ADAPTERS_FILE_NAME} is not a JSON document"
        raise MaintainedAdaptersListError(msg) from None
    if not isinstance(parsed, dict) or set(parsed) != {"adapters"} or not isinstance(parsed["adapters"], list):
        msg = f'{MAINTAINED_ADAPTERS_FILE_NAME} must be an object {{"adapters": [...]}} with no other key'
        raise MaintainedAdaptersListError(msg)
    adapters = tuple(_entry(item, position) for position, item in enumerate(parsed["adapters"], start=1))
    seen: set[str] = set()
    for adapter in adapters:
        if adapter.name in seen:
            msg = f"{MAINTAINED_ADAPTERS_FILE_NAME} names the adapter {adapter.name!r} more than once"
            raise MaintainedAdaptersListError(msg)
        seen.add(adapter.name)
    return adapters


def packaged_maintained_adapters() -> tuple[MaintainedAdapter, ...]:
    """Return the list of maintained adapters of this Sync release, read from the Sync package.

    Raises:
        MaintainedAdaptersListError: the file of the package does not have the shape of the contract.
    """
    document = resources.files("infrahub_sync").joinpath(MAINTAINED_ADAPTERS_FILE_NAME).read_bytes()
    return parse_maintained_adapters(document)


# The reserved actor of the version rows that the release check builds; they are never stored.
_RELEASE_CHECK_ACTOR: Final = "sync:release-check"


def listed_version_causes(
    listed: Sequence[MaintainedAdapter],
    *,
    settings: AdapterRegistrationSettings,
    read: Callable[..., Any] | None = None,
) -> dict[str, tuple[str, ...]]:
    """Return the causes for which this Sync release would refuse a run of each listed version (FR-098, T274).

    For each entry, the check reads the adapter at the listed commit with no token, runs every check of
    an install (``fetch_and_check``), reads the requirements of each locked wheel from the package
    index of ``settings`` (T235), and runs ``version_causes`` under the libraries of
    ``provided_libraries.json`` for each processor type of the Sync image. Step 3 of a Sync release
    runs it (``RELEASING.md``). The result holds only the adapters that have a cause; an empty list
    reads nothing. ``read`` replaces the reader of the repository in a test.

    The caller binds a redaction registry: the read of a repository registers the values of the
    package index settings in it.
    """
    # Imported here: the reads and the checks belong to the service, which the reader of the list
    # does not need.
    # pylint: disable=import-outside-toplevel
    from infrahub_sync.adapter_files.git_source import read_repository
    from infrahub_sync.adapter_files.wheel_metadata import image_targets
    from infrahub_sync.product_store.models import AdapterVersion

    from .adapter_health import version_causes
    from .adapter_source_install import SourceInstallRefusedError, fetch_and_check

    # pylint: enable=import-outside-toplevel
    causes: dict[str, tuple[str, ...]] = {}
    for entry in listed:
        try:
            fetched = fetch_and_check(
                address=entry.repository,
                reference=entry.commit,
                directory=entry.directory,
                token=None,
                provided=settings.provided,
                network=settings.network,
                max_source_bytes=settings.source_max_bytes,
                read=read_repository if read is None else read,
            )
        except SourceInstallRefusedError as error:
            causes[entry.name] = (error.code,)
            continue
        if (fetched.name, fetched.version) != (entry.name, entry.version):
            causes[entry.name] = ("adapter-declaration-invalid",)
            continue
        version = AdapterVersion(
            adapter_name=fetched.name,
            adapter_version=fetched.version,
            sha256=fetched.stored.sha256,
            declaration=fetched.source.declaration.model_dump(mode="json"),
            sync_versions=fetched.source.declaration.sync_versions,
            libraries=fetched.libraries,
            origin="api",
            adapter_source_name="release-check",
            adapter_source_address=entry.repository,
            git_reference=entry.tag,
            directory=entry.directory,
            git_commit=fetched.commit,
            lock_sha256=fetched.lock_sha256,
            state="registered",
            registered_by=_RELEASE_CHECK_ACTOR,
            registered_at=datetime.now(UTC),
        )
        found = tuple(
            dict.fromkeys(
                cause
                for target in image_targets(settings.provided)
                for cause in version_causes(version, settings.provided, target)
            )
        )
        if found:
            causes[entry.name] = found
    return causes
