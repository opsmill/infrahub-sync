"""The read of an adapter source: the tree of one commit of a Git repository, with the ``git`` program (spec 031, T162).

``dev/specs/031-registered-adapters/contracts/adapter-file.md`` ("The build", the read of the source)
and FR-061, FR-069 and FR-079 state the rules. The worker of a build job reads the repository of the
adapter source of the job at the tag or commit of the request, below its directory, and records the
commit SHA. Sync depends on no Git library in Python: it runs ``git`` (FR-079).

**The token goes to the stored address only.** It is sent as the header ``Authorization: Basic`` of
the user ``x-access-token``, through the configuration ``http.<address>.extraHeader``, which ``git``
applies to the requests below that address only. The configuration is given in the environment of each
``git`` process (``GIT_CONFIG_COUNT``), never on its command line, never in the address and never in a
file: the configuration file of the repository holds no address and no header. Each process gets an
environment of its own, built from nothing: the certificates of the worker (``GIT_SSL_CAINFO``), the
proxy variables that the worker's environment sets (``HTTPS_PROXY``, ``HTTP_PROXY``, ``NO_PROXY`` and
their lower-case forms, FR-073a), and nothing else of the environment of the worker, so no credential
helper and no global or system configuration applies; ``GIT_TERMINAL_PROMPT=0``, so a refused token
ends the read rather than waiting for a prompt. The token goes through the proxy inside the TLS of
the request only: the proxy sees the host and the port of the repository.

**What ``git`` may do.** The ``https`` protocol only (``protocol.allow=never``,
``protocol.https.allow=always``); no redirect (``http.followRedirects=false``), so a request never
leaves the stored address for another host; no submodule; no hook (``core.hooksPath`` is the null
device, and the repository is made with no template). The repository is bare and nothing is checked
out: the files are read from the objects with ``git cat-file``, so no symbolic link, no filter and no
attribute of the repository acts on the work directory.

**The steps.** ``git ls-remote`` reads the tags of the repository: a reference of 40 hexadecimal
characters is a commit, any other reference must be a tag (``refs/tags/<reference>``, never a branch).
``git fetch --depth=1`` takes that tag or that commit only, and ``git rev-parse`` gives the commit and
the tree of the directory. ``git ls-tree`` lists the tree, and the reader takes the files that
:func:`infrahub_sync.adapter_files.source_archive.project_files` takes from a directory: the three root
files and the regular files of the package that ``entry`` names, with no byte code, no symbolic link and
no submodule. The other files of the directory (tests, a changelog) are not read.

**The directories that the lock names** (ADR 0073). When the lock of the project takes a library from a
``directory`` source that the project reaches, the reader reads that directory from the tree of the
same commit: its ``pyproject.toml``, its ``infrahub-sync-adapter.json``, a ``setup.py`` when it holds
one (so that the check refuses it), and the regular files of the package that ``entry`` of that
declaration names. The files are keyed by the path of the directory from the adapter directory, as
the lock writes it, for example ``../genericrestapi/pyproject.toml``. Its own ``uv.lock``, its tests
and every directory that the project does not reach are not read (FR-010). A path that leaves the
repository, or that is not a directory of the commit (a file, a symbolic link or a submodule), is
refused with ``adapter-source-local-path``, which names the library. The files of the directories
count in the limits of a source.

The causes: ``adapter-git-unavailable`` when the repository cannot be read or refuses the token,
``adapter-git-reference-not-found`` when the tag or commit does not exist, and
``adapter-source-directory-not-found`` when the directory is not a directory of the commit. A source
that breaks a rule of a source raises :class:`~infrahub_sync.adapter_files.source_archive.SourceArchiveError`.
No message and no log line holds the token, a proxy address or its password, or the output of a
process that could quote them: the last line of the output of ``git`` that the log keeps is redacted
of each.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

import structlog

from infrahub_sync.adapter_files.build_network import PROXY_VARIABLES, proxy_secret_values
from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME
from infrahub_sync.adapter_files.git_references import COMMIT_PATTERN, directory_refusal, reference_refusal
from infrahub_sync.adapter_files.lock import LockError
from infrahub_sync.adapter_files.process_group import ProgramNotStartedError, run_in_process_group
from infrahub_sync.adapter_files.source_archive import (
    MEMBER_BUILD_SCRIPT,
    MEMBER_ROOT_FILE_NAMES,
    ROOT_FILE_NAMES,
    SourceArchiveError,
    is_package_file,
    lock_members,
    member_package,
    project_package,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from infrahub_sync.adapter_files.archive import ArchiveLimits
    from infrahub_sync.adapter_files.lock import DirectoryMember
    from infrahub_sync.adapter_files.process_group import Deadline, Finished

__all__ = [
    "DIRECTORY_NOT_FOUND",
    "GIT_UNAVAILABLE",
    "REFERENCE_NOT_FOUND",
    "GitReadError",
    "GitTree",
    "directory_refusal",
    "git_environment",
    "read_repository",
    "reference_refusal",
]

logger = structlog.get_logger(__name__)

GIT_UNAVAILABLE: Final = "adapter-git-unavailable"
REFERENCE_NOT_FOUND: Final = "adapter-git-reference-not-found"
DIRECTORY_NOT_FOUND: Final = "adapter-source-directory-not-found"
_FAILED: Final = "adapter-build-failed"
_INVALID: Final = "adapter-source-invalid"
_LOCAL_PATH: Final = "adapter-source-local-path"
# The user name of the header. GitHub reads the token as the password of any user; so do GitLab and Gitea.
_TOKEN_USER: Final = "x-access-token"
_COMMIT: Final = re.compile(COMMIT_PATTERN)
_REGULAR_MODES: Final = frozenset({"100644", "100755"})
_SHOWN_DETAIL: Final = 300
_REDACTED: Final = "***"
_UNAVAILABLE_MESSAGE: Final = "the repository of the adapter source cannot be read, or it refuses the token"
_NOT_FOUND_MESSAGE: Final = "the tag or commit {reference!r} does not exist in the repository of the adapter source"
_DIRECTORY_MESSAGE: Final = "the directory {directory!r} is not a directory of the commit {commit}"


class GitReadError(Exception):
    """The read of an adapter source failed with a cause of contracts/http-api.md ("Build job causes")."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class GitTree:
    """The files of the project at one commit, keyed by their path below the directory.

    ``tag`` is the reference of the request when it is a tag of the repository, and ``None`` for a
    commit identifier: the rule of a reserved name reads it (FR-020).
    """

    files: Mapping[str, bytes] = field(repr=False)
    commit: str
    tag: str | None


def _address_refused(address: str) -> bool:
    try:
        parts = urlsplit(address)
    except ValueError:
        return True
    return (
        parts.scheme != "https"
        or not parts.hostname
        or "@" in parts.netloc
        or bool(parts.query or parts.fragment)
        or not address.isprintable()
        or any(character.isspace() for character in address)
    )


def _header(token: str) -> str:
    credentials = base64.b64encode(f"{_TOKEN_USER}:{token}".encode()).decode("ascii")
    return f"Authorization: Basic {credentials}"


def git_environment(  # pylint: disable=too-many-arguments
    address: str,
    token: str | None,
    *,
    program: str,
    home: Path,
    ca_bundle: Path | None = None,
    proxy: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Return the whole environment of one ``git`` process that reads ``address``.

    The environment is built from nothing. ``proxy`` holds the proxy variables of the worker
    (:func:`~infrahub_sync.adapter_files.build_network.proxy_environment`); only the six standard
    names are copied from it, with their values unchanged. Nothing else of the environment of this
    process is copied. The token, when given, is the header of the requests below ``address`` only,
    in the configuration that the environment gives.
    """
    settings: list[tuple[str, str]] = [
        ("protocol.allow", "never"),
        ("protocol.https.allow", "always"),
        ("http.followRedirects", "false"),
        ("credential.helper", ""),
        ("core.askPass", ""),
        ("core.hooksPath", os.devnull),
        ("submodule.recurse", "false"),
        ("fetch.recurseSubmodules", "false"),
        ("transfer.fsckObjects", "true"),
    ]
    if token:
        settings.append((f"http.{address}.extraHeader", _header(token)))
    environment = {
        "PATH": os.pathsep.join((str(Path(program).parent), "/usr/bin", "/bin")),
        "HOME": str(home),
        "LC_ALL": "C",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_COUNT": str(len(settings)),
    }
    for position, (key, value) in enumerate(settings):
        environment[f"GIT_CONFIG_KEY_{position}"] = key
        environment[f"GIT_CONFIG_VALUE_{position}"] = value
    if ca_bundle is not None:
        environment["GIT_SSL_CAINFO"] = str(ca_bundle)
    environment.update((name, value) for name, value in (proxy or {}).items() if name in PROXY_VARIABLES)
    return environment


@dataclass(frozen=True)
class _Entry:
    """One line of ``git ls-tree -r -l``: a file of the tree."""

    mode: str
    kind: str
    object_id: str
    size: int
    path: str

    @property
    def regular(self) -> bool:
        return self.kind == "blob" and self.mode in _REGULAR_MODES


@dataclass(frozen=True)
class _Git:
    """Runs ``git`` in the bare repository of one read, with the environment of the read."""

    program: str
    environment: Mapping[str, str] = field(repr=False)
    repository: Path
    deadline: Deadline
    secrets: tuple[str, ...] = field(repr=False)

    def run(self, *arguments: str, stdin_path: Path | None = None, stdout_path: Path | None = None) -> Finished:
        """Run ``git`` with ``arguments`` in the repository.

        Raises:
            GitReadError: ``adapter-build-failed`` when ``git`` cannot be started.
            TimeLimitPassedError: the time limit of the build passed.
        """
        try:
            return run_in_process_group(
                [self.program, *arguments],
                env=self.environment,
                cwd=self.repository,
                deadline=self.deadline,
                stdin_path=stdin_path,
                stdout_path=stdout_path,
            )
        except ProgramNotStartedError as error:
            raise GitReadError(_FAILED, str(error)) from None

    def detail(self, finished: Finished) -> str:
        """Return the last line of the error output of ``git``, with no access value, for the log of the worker."""
        lines = [line for line in finished.stderr.splitlines() if line.strip()]
        text: str = lines[-1] if lines else ""
        for secret in self.secrets:
            text = text.replace(secret, _REDACTED)
        return text[:_SHOWN_DETAIL]


def _failed(git: _Git, step: str, finished: Finished, code: str, message: str) -> GitReadError:
    logger.warning(
        "adapter source read failed", step=step, cause=code, exit_code=finished.returncode, detail=git.detail(finished)
    )
    return GitReadError(code, message)


def _tag_exists(git: _Git, address: str, reference: str) -> bool:
    """Return whether ``refs/tags/<reference>`` exists in the repository.

    Raises:
        GitReadError: ``adapter-git-unavailable`` when the repository cannot be read.
    """
    tag = f"refs/tags/{reference}"
    finished = git.run("ls-remote", "--exit-code", address, tag)
    # `--exit-code` answers 2 when the repository answered and no reference matched.
    if finished.returncode not in {0, 2}:
        raise _failed(git, "ls-remote", finished, GIT_UNAVAILABLE, _UNAVAILABLE_MESSAGE)
    # A pattern matches the end of a reference name, so only an exact name counts.
    return any(line.split("\t", 1)[-1] == tag for line in finished.stdout.splitlines())


def _fetch(git: _Git, address: str, reference: str, *, tag: bool) -> str:
    """Fetch the tag or the commit, at depth one, and return the commit SHA.

    Raises:
        GitReadError: ``adapter-git-unavailable`` or ``adapter-git-reference-not-found``.
    """
    source = f"+refs/tags/{reference}:refs/tags/{reference}" if tag else reference
    finished = git.run("fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "--depth=1", address, source)
    not_found = _NOT_FOUND_MESSAGE.format(reference=reference)
    if finished.returncode != 0:
        # The repository answered `ls-remote`: a commit that it does not serve does not exist there.
        code, message = (GIT_UNAVAILABLE, _UNAVAILABLE_MESSAGE) if tag else (REFERENCE_NOT_FOUND, not_found)
        raise _failed(git, "fetch", finished, code, message)
    peeled = f"refs/tags/{reference}^{{commit}}" if tag else f"{reference}^{{commit}}"
    resolved = git.run("rev-parse", "--verify", "--quiet", "--end-of-options", peeled)
    if resolved.returncode != 0:
        raise _failed(git, "rev-parse", resolved, REFERENCE_NOT_FOUND, not_found)
    return resolved.stdout.strip()


def _tree(git: _Git, commit: str, directory: str | None) -> str:
    """Return the tree of the directory at the commit.

    Raises:
        GitReadError: ``adapter-source-directory-not-found``.
    """
    # In `<commit>:<path>`, a suffix such as `^{tree}` would be read as part of the path, so the
    # kind of the object is asked for apart.
    spec = f"{commit}:{directory}" if directory else f"{commit}^{{tree}}"
    message = _DIRECTORY_MESSAGE.format(directory=directory or "", commit=commit)
    finished = git.run("rev-parse", "--verify", "--quiet", "--end-of-options", spec)
    if finished.returncode != 0:
        raise _failed(git, "rev-parse", finished, DIRECTORY_NOT_FOUND, message)
    tree = finished.stdout.strip()
    kind = git.run("cat-file", "-t", tree)
    if kind.returncode != 0 or kind.stdout.strip() != "tree":
        raise _failed(git, "cat-file", kind, DIRECTORY_NOT_FOUND, message)
    return tree


def _entries(git: _Git, tree: str, work: Path) -> list[_Entry]:
    """Return every file of the tree, with its path relative to the tree.

    Raises:
        GitReadError: ``adapter-git-unavailable`` when the tree cannot be listed.
    """
    listing = work / "tree.list"
    finished = git.run("ls-tree", "-r", "-z", "-l", "--end-of-options", tree, stdout_path=listing)
    if finished.returncode != 0:
        raise _failed(git, "ls-tree", finished, GIT_UNAVAILABLE, _UNAVAILABLE_MESSAGE)
    entries = []
    for record in listing.read_bytes().split(b"\0"):
        if not record:
            continue
        head, _, path = record.partition(b"\t")
        mode, kind, object_id, size = head.decode("ascii").split()
        entries.append(
            _Entry(
                mode=mode,
                kind=kind,
                object_id=object_id,
                size=int(size) if size.isdigit() else 0,
                path=path.decode("utf-8", errors="surrogateescape"),
            )
        )
    listing.unlink()
    return entries


def _contents(git: _Git, entries: Sequence[_Entry], work: Path) -> dict[str, bytes]:
    """Return the bytes of each entry, read with one ``git cat-file --batch``.

    Raises:
        GitReadError: ``adapter-git-unavailable`` when an object cannot be read.
    """
    if not entries:
        return {}
    request, answer = work / "objects.list", work / "objects.data"
    request.write_text("".join(f"{entry.object_id}\n" for entry in entries), encoding="ascii")
    finished = git.run("cat-file", "--batch", stdin_path=request, stdout_path=answer)
    if finished.returncode != 0:
        raise _failed(git, "cat-file", finished, GIT_UNAVAILABLE, _UNAVAILABLE_MESSAGE)
    data = answer.read_bytes()
    request.unlink()
    answer.unlink()
    files: dict[str, bytes] = {}
    position = 0
    for entry in entries:
        end = data.index(b"\n", position)
        header = data[position:end].decode("ascii").split()
        if len(header) != 3 or header[1] != "blob":
            raise GitReadError(GIT_UNAVAILABLE, _UNAVAILABLE_MESSAGE)
        size = int(header[2])
        files[entry.path] = data[end + 1 : end + 1 + size]
        position = end + 1 + size + 1
    return files


def _require_limits(selected: Sequence[_Entry], limits: ArchiveLimits) -> None:
    """Refuse files that pass the limits of a source, from their listed sizes, before their content is read.

    Raises:
        SourceArchiveError: ``adapter-source-invalid``, the code of a Git tree above the limits.
    """
    if len(selected) > limits.max_members or sum(entry.size for entry in selected) > limits.max_unpacked_bytes:
        msg = (
            f"the files of the source pass the limits of a source: at most {limits.max_members} files and "
            f"{limits.max_unpacked_bytes} bytes"
        )
        raise SourceArchiveError(_INVALID, msg, details={"field": "tree"})


def _selected(
    git: _Git, entries: Sequence[_Entry], work: Path, limits: ArchiveLimits
) -> tuple[dict[str, bytes], list[_Entry]]:
    """Return the root files and the files of the package that ``entry`` names, as ``project_files`` does.

    The entries of the files are returned too: the files of the members count in the same limits.

    Raises:
        SourceArchiveError: a root file is missing, the declaration cannot be read, a selected path is
            not UTF-8, or the files pass the limits of a source.
    """
    regular = [entry for entry in entries if entry.regular]
    root = [entry for entry in regular if entry.path in ROOT_FILE_NAMES]
    # The sizes come from `git ls-tree -l`: the limits apply before any content is read.
    _require_limits(root, limits)
    files = _contents(git, root, work)
    package = project_package(files)
    members = _package_entries(regular, package)
    _require_limits([*root, *members], limits)
    files.update(_contents(git, members, work))
    return dict(sorted(files.items())), [*root, *members]


def _package_entries(regular: Sequence[_Entry], package: str) -> list[_Entry]:
    """Return the entries of the files of ``package``, whose names must be UTF-8.

    Raises:
        SourceArchiveError: a file of the package has a name that is not UTF-8.
    """
    selected = [entry for entry in regular if is_package_file(entry.path, package)]
    for entry in selected:
        try:
            entry.path.encode("utf-8")
        except UnicodeEncodeError:
            msg = f"a file of the package {package!r} has a name that is not UTF-8"
            raise SourceArchiveError(_INVALID, msg, details={"field": package}) from None
    return selected


def _member_refusal(member: DirectoryMember, condition: str) -> SourceArchiveError:
    name = member.package.name
    msg = f"the directory {member.path!r} of the library {name!r} {condition}"
    return SourceArchiveError(_LOCAL_PATH, msg, details={"library": name})


def _member_tree(git: _Git, commit: str, directory: str | None, member: DirectoryMember) -> str:
    """Return the tree of a member at the commit, from its path in the lock and the adapter directory.

    Raises:
        SourceArchiveError: ``adapter-source-local-path``, when the path leaves the repository or is not
            a directory of the commit.
    """
    try:
        path = member.repository_path(directory)
    except LockError as error:
        raise SourceArchiveError(_LOCAL_PATH, str(error), details={"library": member.package.name}) from None
    try:
        return _tree(git, commit, path or None)
    except GitReadError:
        condition = f"is not a directory of the commit {commit}: Sync reads it from the commit of the adapter"
        raise _member_refusal(member, condition) from None


def _member_files(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    git: _Git,
    commit: str,
    directory: str | None,
    root_files: Mapping[str, bytes],
    selected: list[_Entry],
    work: Path,
    limits: ArchiveLimits,
    provided: Collection[str],
) -> dict[str, bytes]:
    """Return the files of each member that the lock names, keyed by the path of the member (ADR 0073).

    ``selected`` holds the entries of the files read so far; the entries of each member join it,
    and the limits apply to all of them before the content of a member is read.

    Raises:
        SourceArchiveError: a member is not a directory of the commit, or the files pass the limits.
    """
    files: dict[str, bytes] = {}
    for member in lock_members(root_files, provided):
        tree = _member_tree(git, commit, directory, member)
        regular = [entry for entry in _entries(git, tree, work) if entry.regular]
        names = (*MEMBER_ROOT_FILE_NAMES, MEMBER_BUILD_SCRIPT)
        root = [entry for entry in regular if entry.path in names]
        selected.extend(root)
        _require_limits(selected, limits)
        read = _contents(git, root, work)
        package = member_package(read.get(DECLARATION_FILE_NAME, b""))
        if package is not None:
            package_entries = _package_entries(regular, package)
            selected.extend(package_entries)
            _require_limits(selected, limits)
            read.update(_contents(git, package_entries, work))
        files.update((f"{member.path}/{path}", content) for path, content in read.items())
    return files


def read_repository(  # pylint: disable=too-many-arguments
    address: str,
    reference: str,
    directory: str | None,
    *,
    token: str | None,
    work: Path,
    deadline: Deadline,
    limits: ArchiveLimits,
    ca_bundle: Path | None = None,
    program: str | None = None,
    proxy: Mapping[str, str] | None = None,
    provided: Collection[str] = (),
) -> GitTree:
    """Read the project of an adapter source at ``reference``, below ``directory``, into memory.

    ``address`` is the address stored with the adapter source, and ``token`` its token, which goes to
    that address only. ``work`` is a new directory of the build job, removed after the job; it holds
    a bare repository and no token. ``limits`` are the limits of a source archive: the count and the
    size of the files that the source holds. ``program`` is the ``git`` program, by default the one
    on the ``PATH`` of the worker. ``proxy`` holds the proxy variables of the worker, which each
    ``git`` process takes (FR-073a). ``provided`` holds the names of the libraries that Sync provides,
    which the walk of the lock leaves out when it looks for the directories that the project reaches.

    Raises:
        GitReadError: ``adapter-git-unavailable``, ``adapter-git-reference-not-found``,
            ``adapter-source-directory-not-found``, or ``adapter-build-failed`` when ``git`` cannot
            be started.
        SourceArchiveError: the files break a rule of a source that the selection applies.
        TimeLimitPassedError: the time limit of the build passed; every process was ended.
    """
    if _address_refused(address):
        raise GitReadError(GIT_UNAVAILABLE, "the address of the adapter source is not an https address")
    if reference_refusal(reference) is not None:
        raise GitReadError(REFERENCE_NOT_FOUND, _NOT_FOUND_MESSAGE.format(reference=reference))
    if directory is not None and directory_refusal(directory) is not None:
        raise GitReadError(DIRECTORY_NOT_FOUND, "the directory of the request is not a relative path")
    git_program = program or shutil.which("git")
    if git_program is None:
        raise GitReadError(_FAILED, "this worker has no git program")
    repository, home = work / "repository", work / "home"
    home.mkdir(parents=True)
    token_values = (token, _header(token).removeprefix("Authorization: Basic ")) if token else ()
    secrets = tuple(
        sorted(
            {*token_values, *proxy_secret_values(proxy or {})},
            key=lambda value: (len(value), value),
            reverse=True,
        )
    )
    environment = git_environment(address, token, program=git_program, home=home, ca_bundle=ca_bundle, proxy=proxy)
    git = _Git(git_program, environment, work, deadline, secrets)
    created = git.run("init", "--quiet", "--bare", "--template=", str(repository))
    if created.returncode != 0:
        raise _failed(git, "init", created, _FAILED, "the worker could not make the repository of the read")
    git = _Git(git_program, environment, repository, deadline, secrets)
    is_commit = _COMMIT.fullmatch(reference) is not None
    # `ls-remote` runs for a commit too: it reports a repository that cannot be read or refuses the token
    # as unavailable, so a failed fetch of a commit afterwards means that the commit does not exist.
    tagged = _tag_exists(git, address, reference) and not is_commit
    if not tagged and not is_commit:
        raise GitReadError(REFERENCE_NOT_FOUND, _NOT_FOUND_MESSAGE.format(reference=reference))
    commit = _fetch(git, address, reference, tag=tagged)
    tree = _tree(git, commit, directory)
    files, selected = _selected(git, _entries(git, tree, work), work, limits)
    files.update(_member_files(git, commit, directory, files, selected, work, limits, provided))
    files = dict(sorted(files.items()))
    logger.info("adapter source read", commit=commit, tag=tagged, files=len(files))
    return GitTree(files=files, commit=commit, tag=reference if tagged else None)
