"""Read the requirements of each locked wheel from the package index during an install (spec 031, T235, R33).

The checks of an install (FR-015) and of a run (FR-027, ``service.adapter_health.version_causes``) compare the
ranges that each carried library requires with the libraries that Sync provides. ``uv.lock`` records the names of
the dependencies of a library from an index, not their ranges, and the Sync API stores no wheel (FR-091). So,
during the install request, the Sync API reads the metadata of each locked wheel from the index, for each
processor type of the Sync image (``linux/amd64`` and ``linux/arm64``) at the Python version of the image:

1. It reads the page of the library on the index (PEP 503) and finds the file that the lock names.
2. When the page names the PEP 658 metadata file of that wheel with a SHA-256 (``data-core-metadata``, or
   ``data-dist-info-metadata`` of PEP 714), it reads that file and checks it against that SHA-256.
3. Otherwise, as on a mirror that does not serve that file, it downloads the wheel, checks it against the
   SHA-256 of the lock, and reads its ``METADATA`` from memory. No wheel is written to a disk or kept.

No code of a library runs: a wheel is read as a zip archive, never installed or imported (FR-064).

The result is the JSON text of the column ``adapter_versions.libraries``
(``adapter_files.libraries.stored_libraries_of``): each library with its version, its requirements and its tags,
and the adapter project with the requirements that the lock records for it.

The caller passes the package index settings, the certificate bundle and the proxy variables; this module reads
no environment variable (T239 reads the settings). A user name or a password of an index goes only to the
address of that index, and no refusal holds one.
"""

from __future__ import annotations

import hashlib
import io
import ssl
import zipfile
from dataclasses import dataclass
from email.parser import BytesParser
from email.policy import compat32
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Final
from urllib.parse import unquote, urldefrag, urljoin, urlsplit

import httpx
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from infrahub_sync.adapter_files.build_network import index_address_key
from infrahub_sync.adapter_files.libraries import stored_libraries_of, target_of
from infrahub_sync.adapter_files.worker_download import HASH_MISMATCH, INDEX_UNAVAILABLE, NO_HASH, NO_WHEEL

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence
    from pathlib import Path

    from infrahub_sync.adapter_files.libraries import ProvidedLibraries, Target
    from infrahub_sync.adapter_files.lock import LockedPackage, LockedWheel, ProjectLock
    from infrahub_sync.adapter_files.process_group import Deadline
    from infrahub_sync.adapter_files.worker_download import PackageIndex, PackageIndexSetting

__all__ = [
    "DEFAULT_TIMEOUT_SECONDS",
    "IMAGE_MACHINES",
    "METADATA_UNREADABLE",
    "WheelMetadataError",
    "image_targets",
    "read_locked_libraries",
]

DEFAULT_TIMEOUT_SECONDS: Final = 30.0
"""The time limit of one request to a package index, in seconds."""
IMAGE_MACHINES: Final = ("x86_64", "aarch64")
"""The processor types that the Sync image is published for: ``linux/amd64`` and ``linux/arm64``."""
METADATA_UNREADABLE: Final = "adapter-library-metadata-unreadable"
"""The cause of a metadata file or a wheel whose ``METADATA`` cannot be read or names another library."""

_PROCESSOR_NAMES: Final = {"x86_64": "linux/amd64", "aarch64": "linux/arm64"}
_METADATA_ATTRIBUTES: Final = ("data-core-metadata", "data-dist-info-metadata")
_SHA256_PREFIX: Final = "sha256="
_METADATA_SUFFIX: Final = ".metadata"
_DIST_INFO_METADATA: Final = ".dist-info/METADATA"
_NOT_FOUND: Final = 404
_FIRST_ERROR: Final = 400


class WheelMetadataError(Exception):
    """The requirements of a locked library could not be read. Nothing is stored.

    ``code`` is ``adapter-library-no-wheel``, ``adapter-library-no-hash``, ``adapter-library-hash-mismatch``,
    ``adapter-package-index-unavailable`` (the codes of ``worker_download.py``) or
    ``adapter-library-metadata-unreadable``. ``library`` and ``version`` name the library, ``processor`` the
    processor type (``linux/amd64`` or ``linux/arm64``) and ``address`` the index. The message is a fixed text
    with these names, never a user name, a password or the content of a file.
    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        code: str,
        message: str,
        *,
        library: str | None = None,
        version: str | None = None,
        processor: str | None = None,
        address: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.library = library
        self.version = version
        self.processor = processor
        self.address = address


@dataclass(frozen=True)
class _Read:
    """What the metadata of one wheel states."""

    name: str
    version: str
    requires: tuple[str, ...]


class _Links(HTMLParser):
    """Collect the address and the attributes of each link of a simple index page (PEP 503)."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self.links.append({name: value or "" for name, value in attrs})


def image_targets(provided: ProvidedLibraries) -> tuple[Target, ...]:
    """Return the targets of the Sync image: ``linux/amd64`` and ``linux/arm64`` at the Python version of the image."""
    return tuple(target_of(provided, machine) for machine in IMAGE_MACHINES)


def _processor(target: Target) -> str:
    return _PROCESSOR_NAMES.get(target.machine, f"linux/{target.machine}")


def _requirement_text(entry: Mapping[str, object]) -> str:
    """Return a requirement of the lock (``[package.metadata] requires-dist``) as the text of ``Requires-Dist``."""
    text = str(entry.get("name", ""))
    extras = entry.get("extras")
    if isinstance(extras, list) and extras:
        text += "[" + ",".join(str(extra) for extra in extras) + "]"
    specifier = entry.get("specifier")
    if isinstance(specifier, str) and specifier:
        text += specifier
    marker = entry.get("marker")
    if isinstance(marker, str) and marker:
        text += f"; {marker}"
    return text


def _parse_metadata(content: bytes) -> _Read | None:
    message = BytesParser(policy=compat32).parsebytes(content)
    name, version = message.get("Name"), message.get("Version")
    if not name or not version:
        return None
    return _Read(
        name=str(name),
        version=str(version),
        requires=tuple(str(text) for text in message.get_all("Requires-Dist") or ()),
    )


def _same_origin(first: str, second: str) -> bool:
    one, other = urlsplit(first), urlsplit(second)
    return (one.scheme, one.hostname, one.port) == (other.scheme, other.hostname, other.port)


def _no_proxy(host: str, proxy: Mapping[str, str]) -> bool:
    text = proxy.get("NO_PROXY") or proxy.get("no_proxy") or ""
    for entry in (item.strip().lower() for item in text.split(",")):
        if entry == "*":
            return True
        if entry and (host == entry.lstrip(".") or host.endswith("." + entry.lstrip("."))):
            return True
    return False


class _DeadlinePassedError(Exception):
    """The deadline of the install passed before or during a read of a package index."""


@dataclass(frozen=True)
class _Answer:
    """The answer of an index to one GET, read whole: its status, its final address and its body."""

    status_code: int
    url: str
    content: bytes
    encoding: str

    @property
    def text(self) -> str:
        """The body as text, in the encoding that the answer states."""
        return self.content.decode(self.encoding, errors="replace")


class _Reader:
    """Read pages and files from the package indexes of the setting, with the bundle, the proxy and a time limit.

    ``timeout`` bounds each read of the connection. ``deadline``, when given, bounds every request
    together: a request gets at most the time left, none starts once it has passed, and the body of
    an answer is read in parts, so that an index that sends it slowly stops at the deadline too.
    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        setting: PackageIndexSetting,
        *,
        ca_bundle: Path | None,
        proxy: Mapping[str, str],
        timeout: float,
        deadline: Deadline | None = None,
    ) -> None:
        self._setting = setting
        self._proxy = proxy
        self._timeout = timeout
        self._deadline = deadline
        verify: ssl.SSLContext | bool = True
        if ca_bundle is not None:
            verify = ssl.create_default_context(cafile=str(ca_bundle))
        address = proxy.get("HTTPS_PROXY") or proxy.get("https_proxy") or None
        # The environment of this process is not read (trust_env): the caller passes the proxy variables.
        self._proxied = httpx.Client(verify=verify, timeout=timeout, trust_env=False, proxy=address)
        self._direct = httpx.Client(verify=verify, timeout=timeout, trust_env=False)
        self._pages: dict[tuple[str, str], list[dict[str, str]] | None] = {}

    def close(self) -> None:
        self._proxied.close()
        self._direct.close()

    def get(self, url: str, index: PackageIndex) -> _Answer:
        """Return the answer to a GET of ``url``; the user name and the password go to the index address only.

        Raises:
            httpx.HTTPError: the index cannot be reached.
            _DeadlinePassedError: the deadline passed before or while the answer was read.
        """
        auth = None
        if index.username is not None and _same_origin(url, index.address):
            auth = httpx.BasicAuth(index.username, index.password or "")
        timeout = self._timeout
        if self._deadline is not None:
            remaining = self._deadline.remaining()
            if remaining <= 0:
                raise _DeadlinePassedError
            timeout = min(timeout, remaining)
        client = self._direct if _no_proxy(urlsplit(url).hostname or "", self._proxy) else self._proxied
        parts: list[bytes] = []
        with client.stream(
            "GET", url, auth=auth, follow_redirects=True, headers={"Accept": "text/html"}, timeout=timeout
        ) as response:
            for part in response.iter_bytes():
                if self._deadline is not None and self._deadline.remaining() <= 0:
                    raise _DeadlinePassedError
                parts.append(part)
            return _Answer(response.status_code, str(response.url), b"".join(parts), response.encoding or "utf-8")

    def page(self, index: PackageIndex, name: str) -> list[dict[str, str]] | None:
        """Return the links of the page of a project on an index, or ``None`` when the index has no such page.

        Raises:
            httpx.HTTPError: the index cannot be reached.
            _UnavailableError: the index answers with an error other than "not found".
        """
        key = (index.key, name)
        if key not in self._pages:
            url = index.address.rstrip("/") + f"/{name}/"
            answer = self.get(url, index)
            if answer.status_code == _NOT_FOUND:
                self._pages[key] = None
            elif answer.status_code >= _FIRST_ERROR:
                raise _UnavailableError
            else:
                parser = _Links()
                parser.feed(answer.text)
                self._pages[key] = [
                    {**link, "href": urljoin(str(answer.url), link.get("href", ""))} for link in parser.links
                ]
        return self._pages[key]


class _UnavailableError(Exception):
    """An index answered with an error other than "not found"."""


def _file_link(links: Sequence[Mapping[str, str]], file_name: str) -> Mapping[str, str] | None:
    for link in links:
        address, _fragment = urldefrag(link.get("href", ""))
        # An index writes the `+` of a local version as `%2B`; the lock names the decoded file.
        if unquote(address.rsplit("/", 1)[-1]) == file_name:
            return link
    return None


def _metadata_hash(link: Mapping[str, str]) -> str | None:
    for attribute in _METADATA_ATTRIBUTES:
        value = link.get(attribute, "")
        if value.startswith(_SHA256_PREFIX):
            return value.removeprefix(_SHA256_PREFIX).lower()
    return None


def _metadata_of_wheel(content: bytes) -> bytes | None:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            members = [
                name for name in archive.namelist() if name.endswith(_DIST_INFO_METADATA) and name.count("/") == 1
            ]
            if len(members) != 1:
                return None
            return archive.read(members[0])
    except (zipfile.BadZipFile, KeyError, OSError):
        return None


def _checked_get(reader: _Reader, url: str, index: PackageIndex) -> bytes:
    """Return the bytes at ``url``.

    Raises:
        httpx.HTTPError: the index cannot be reached.
        _UnavailableError: the index answers with an error.
    """
    answer = reader.get(url, index)
    if answer.status_code >= _FIRST_ERROR:
        raise _UnavailableError
    return answer.content


def _fetch_metadata(
    reader: _Reader, index: PackageIndex, link: Mapping[str, str], package: LockedPackage, wheel: LockedWheel
) -> bytes | None:
    """Return the ``METADATA`` of one wheel: its PEP 658 file when the page gives its SHA-256, or the one in the wheel.

    Raises:
        WheelMetadataError: ``adapter-library-hash-mismatch``.
        httpx.HTTPError: the index cannot be reached.
        _UnavailableError: the index answers with an error.
    """
    name, version = package.name, package.version
    address, _fragment = urldefrag(link["href"])
    expected = _metadata_hash(link)
    if expected is not None:
        content = _checked_get(reader, address + _METADATA_SUFFIX, index)
        if hashlib.sha256(content).hexdigest() != expected:
            msg = f"the metadata file of {name} {version} differs from the SHA-256 that the index gives for it"
            raise WheelMetadataError(HASH_MISMATCH, msg, library=name, version=version)
        return content
    # A mirror that does not serve the metadata file: the wheel is read in memory and not kept.
    content = _checked_get(reader, address, index)
    if hashlib.sha256(content).hexdigest() != wheel.sha256:
        msg = f"the wheel {wheel.file_name} of {name} {version} differs from the SHA-256 of the lock"
        raise WheelMetadataError(HASH_MISMATCH, msg, library=name, version=version)
    return _metadata_of_wheel(content)


def _same_version(stated: str, locked: str | None) -> bool:
    """Whether the version of a ``METADATA`` file and the version of the lock are one version.

    ``uv.lock`` records the normalized version (``1.0.post1``); the ``METADATA`` file may state another
    spelling of it (``1.0-1``). A version that cannot be read, or a lock with no version, is no match.
    """
    if locked is None:
        return False
    try:
        return Version(stated) == Version(locked)
    except InvalidVersion:
        return False


def _read_wheel(
    reader: _Reader,
    package: LockedPackage,
    wheel: LockedWheel,
    indexes: Sequence[PackageIndex],
    target: Target,
) -> _Read:
    """Read the metadata of one locked wheel from the first index that holds it.

    Raises:
        WheelMetadataError: the cause of the refusal.
    """
    name, version = package.name, package.version
    unavailable: str | None = None
    for index in indexes:
        try:
            links = reader.page(index, name)
            link = None if links is None else _file_link(links, wheel.file_name)
            if link is None:
                continue
            metadata = _fetch_metadata(reader, index, link, package, wheel)
        except (httpx.HTTPError, _UnavailableError):
            unavailable = unavailable or index.address
            continue
        read = None if metadata is None else _parse_metadata(metadata)
        if (
            read is None
            or canonicalize_name(read.name) != canonicalize_name(name)
            or not _same_version(read.version, version)
        ):
            msg = f"the metadata of {name} {version} cannot be read, or names another library"
            raise WheelMetadataError(METADATA_UNREADABLE, msg, library=name, version=version)
        return read
    if unavailable is not None:
        msg = f"the package index {unavailable} cannot be reached, or refuses the user name and the password"
        raise WheelMetadataError(INDEX_UNAVAILABLE, msg, library=name, version=version, address=unavailable)
    msg = f"no package index holds the wheel {wheel.file_name} of {name} {version} for {_processor(target)}"
    raise WheelMetadataError(NO_WHEEL, msg, library=name, version=version, processor=_processor(target))


def _indexes(package: LockedPackage, setting: PackageIndexSetting) -> tuple[PackageIndex, ...]:
    """Return the indexes to read for one library: the index that the lock names when the setting has it, else all."""
    locked = package.index
    if locked is not None:
        named = next((index for index in setting.indexes if index.key == index_address_key(locked)), None)
        if named is not None:
            return (named,)
    return setting.indexes


def _locked_wheel(package: LockedPackage, target: Target) -> LockedWheel:
    wheels = package.wheels_for(target)
    if not wheels:
        msg = f"the lock records no wheel of {package.name} {package.version} for {_processor(target)}"
        raise WheelMetadataError(
            NO_WHEEL, msg, library=package.name, version=package.version, processor=_processor(target)
        )
    wheel = wheels[0]
    if wheel.sha256 is None:
        msg = f"the lock records a wheel of {package.name} {package.version} with no SHA-256; run `uv lock` again"
        raise WheelMetadataError(NO_HASH, msg, library=package.name, version=package.version)
    return wheel


def read_locked_libraries(  # pylint: disable=too-many-arguments,too-many-locals
    lock: ProjectLock,
    *,
    provided: Collection[str],
    targets: Sequence[Target],
    setting: PackageIndexSetting,
    ca_bundle: Path | None = None,
    proxy: Mapping[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    deadline: Deadline | None = None,
) -> str:
    """Return the stored libraries of an adapter version, read from the metadata of each locked wheel.

    ``provided`` holds the names of the libraries that Sync provides, which the adapter does not carry.
    ``targets`` are the targets of the Sync image (:func:`image_targets`). ``setting`` holds the package
    indexes; ``ca_bundle`` and ``proxy`` (the proxy variables, as ``build_network.proxy_environment``
    gives them) go to each request. Every locked file must exist for every target. ``timeout`` bounds
    each request; ``deadline``, the deadline of the install, bounds them all together.

    Raises:
        WheelMetadataError: a refusal of the install; nothing is stored.
        LockError: the lock names a package that it does not record, or has a marker that cannot be read.
    """
    reader = _Reader(setting, ca_bundle=ca_bundle, proxy=proxy or {}, timeout=timeout, deadline=deadline)
    entries: dict[tuple[str, str], tuple[str, str, list[str], set[str]]] = {}
    read_files: dict[str, _Read] = {}
    try:
        for target in targets:
            for package in lock.libraries(provided, target):
                wheel = _locked_wheel(package, target)
                if wheel.file_name not in read_files:
                    read_files[wheel.file_name] = _read_wheel(
                        reader, package, wheel, _indexes(package, setting), target
                    )
                read = read_files[wheel.file_name]
                key = (package.name, read.version)
                name, version, requires, tags = entries.setdefault(key, (read.name, read.version, [], set()))
                requires.extend(text for text in read.requires if text not in requires)
                tags.update(str(tag) for tag in wheel.tags)
                entries[key] = (name, version, requires, tags)
    except _DeadlinePassedError:
        msg = "the reads of the package index passed the time limit of the install"
        raise WheelMetadataError(INDEX_UNAVAILABLE, msg) from None
    finally:
        reader.close()
    rows = [(name, version, requires, sorted(tags)) for name, version, requires, tags in entries.values()]
    # The project and each directory of the lock (ADR 0073) have no wheel: Sync writes their
    # `*.dist-info` from their files, and the lock records their requirements.
    unbuilt = (lock.project, *(member.package for member in lock.members(provided)))
    rows.extend(
        (package.name, package.version or "0", [_requirement_text(entry) for entry in package.requires_dist or ()], [])
        for package in unbuilt
    )
    return stored_libraries_of(rows)
