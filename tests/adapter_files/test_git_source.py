"""The read of an adapter source with the ``git`` program (spec 031, T162; FR-061, FR-069, FR-079).

A repository of the test is served over HTTPS by ``git http-backend`` in a thread of the test, with a
certificate of a test authority. The reader takes a tag or a commit, below a directory, and returns the
files that a source archive of the project would hold. The token reaches the server as a header and
nothing else: no command line, no file of the work directory, no message and no log line (critique E7).
"""

from __future__ import annotations

import base64
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("cryptography")

from infrahub_sync.adapter_files import git_source
from infrahub_sync.adapter_files.archive import ArchiveLimits
from infrahub_sync.adapter_files.build_network import proxy_environment
from infrahub_sync.adapter_files.git_source import (
    DIRECTORY_NOT_FOUND,
    GIT_UNAVAILABLE,
    REFERENCE_NOT_FOUND,
    GitReadError,
    directory_refusal,
    read_repository,
    reference_refusal,
)
from infrahub_sync.adapter_files.process_group import Deadline
from infrahub_sync.adapter_files.source_archive import SourceArchiveError, project_files, source_archive_limits
from tests.adapter_files.chain_projects import CHAIN_DIRECTORY, CHAIN_LOCK, chain_repository, chain_source
from tests.adapter_files.connect_proxy import ConnectProxy
from tests.adapter_files.git_server import GIT, GitServer, TestRepository
from tests.adapter_files.package_index import TestAuthority

if TYPE_CHECKING:
    from collections.abc import Iterator

    from infrahub_sync.adapter_files.git_source import GitTree

pytestmark = pytest.mark.skipif(GIT is None, reason="the reader of an adapter source runs the program git")

_MARKER_PROJECT = Path(__file__).resolve().parents[1] / "fixtures" / "adapter_projects" / "marker"
TOKEN = "git-token-marker-4c9e"  # noqa: S105 - a value of the test
_LIMITS = source_archive_limits()


def _project(prefix: str = "adapters/marker/") -> dict[str, bytes]:
    """Return the files of the marker project below ``prefix``, with the files that a source does not hold."""
    files = {f"{prefix}{path}": content for path, content in project_files(_MARKER_PROJECT).items()}
    files[f"{prefix}README.md"] = b"not a file of the source\n"
    files[f"{prefix}tests/test_marker.py"] = b"def test_nothing() -> None: ...\n"
    files[f"{prefix}infrahub_sync_marker/__pycache__/adapter.cpython-312.pyc"] = b"byte code"
    files["README.md"] = b"the root of the repository\n"
    return files


@pytest.fixture(name="authority", scope="module")
def _authority(tmp_path_factory: pytest.TempPathFactory) -> TestAuthority:
    return TestAuthority(tmp_path_factory.mktemp("authority"))


@pytest.fixture(name="repository")
def _repository(tmp_path: Path) -> TestRepository:
    return TestRepository(tmp_path / "repositories")


@pytest.fixture(name="bundle")
def _bundle(authority: TestAuthority, tmp_path: Path) -> Path:
    return authority.bundle(tmp_path / "bundle.pem")


@pytest.fixture(name="server")
def _server(authority: TestAuthority, repository: TestRepository) -> Iterator[GitServer]:
    with GitServer(authority, repository.root, token=TOKEN) as server:
        yield server


def _read(server: GitServer, bundle: Path, work: Path, reference: str, **changes: Any) -> GitTree:  # noqa: ANN401
    arguments: dict[str, Any] = {
        "directory": "adapters/marker",
        "token": TOKEN,
        "work": work,
        "deadline": Deadline.after(60),
        "limits": _LIMITS,
        "ca_bundle": bundle,
    }
    arguments.update(changes)
    address = arguments.pop("address", server.address())
    return read_repository(address, reference, **arguments)


def _expected() -> dict[str, bytes]:
    return dict(sorted(project_files(_MARKER_PROJECT).items()))


@pytest.mark.parametrize("annotated", [True, False], ids=["annotated-tag", "lightweight-tag"])
def test_a_tag_gives_the_files_of_the_project_below_the_directory_and_its_commit(
    repository: TestRepository,
    server: GitServer,
    bundle: Path,
    tmp_path: Path,
    annotated: bool,  # noqa: FBT001
) -> None:
    commit = repository.commit(_project(), links={"adapters/marker/infrahub_sync_marker/link.py": "../../../README.md"})
    repository.tag("adapter-marker/1.0.0", annotated=annotated)
    repository.commit({**_project(), "adapters/marker/README.md": b"a later commit\n"})

    tree = _read(server, bundle, tmp_path / "work", "adapter-marker/1.0.0")

    assert (tree.commit, tree.tag) == (commit, "adapter-marker/1.0.0")
    # The root files and the package only: no test, no README, no byte code and no symbolic link.
    assert dict(tree.files) == _expected()


def test_the_tag_and_the_commit_come_from_the_repository_and_the_tree_is_the_one_of_that_commit(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path
) -> None:
    adapter = "adapters/marker/infrahub_sync_marker/adapter.py"
    first_files = _project()
    first = repository.commit(first_files)
    repository.tag("v1.0.0")  # annotated: the reference names a tag object, which points to the commit
    second_files = {**_project(), adapter: first_files[adapter] + b"# the second commit\n"}
    second = repository.commit(second_files)
    # A branch whose name looks like a tag: the text of the reference does not make it a tag.
    repository.branch("v2.0.0")
    tag_object = repository.object_id("refs/tags/v1.0.0")
    assert tag_object != first

    tagged = _read(server, bundle, tmp_path / "tagged", "v1.0.0")
    by_commit = _read(server, bundle, tmp_path / "commit", second)
    with pytest.raises(GitReadError) as branch:
        _read(server, bundle, tmp_path / "branch", "v2.0.0")

    # The tag is the one that the repository holds; the commit recorded is the peeled commit, whose tree was read.
    assert (tagged.tag, tagged.commit) == ("v1.0.0", first)
    assert tagged.files["infrahub_sync_marker/adapter.py"] == first_files[adapter]
    assert (by_commit.tag, by_commit.commit) == (None, second)
    assert by_commit.files["infrahub_sync_marker/adapter.py"] == second_files[adapter]
    assert branch.value.code == REFERENCE_NOT_FOUND


def test_a_commit_identifier_gives_that_commit_and_no_tag(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path
) -> None:
    first = repository.commit(_project())
    repository.tag("adapter-marker/1.0.0")
    repository.commit({**_project(), "adapters/marker/README.md": b"a later commit\n"})

    tree = _read(server, bundle, tmp_path / "work", first)

    # A tag points to the commit, but the request named the commit: it is not a tag (FR-020).
    assert (tree.commit, tree.tag) == (first, None)
    assert dict(tree.files) == _expected()


def test_the_root_of_the_repository_is_read_without_a_directory(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path
) -> None:
    commit = repository.commit(_project(prefix=""))

    tree = _read(server, bundle, tmp_path / "work", commit, directory=None)

    assert dict(tree.files) == _expected()


@pytest.mark.parametrize("directory", ["adapters/missing", "README.md"], ids=["missing", "a-file"])
def test_a_directory_that_the_commit_does_not_hold_is_not_found(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path, directory: str
) -> None:
    repository.commit(_project(prefix=""))
    repository.tag("v1.0.0")

    with pytest.raises(GitReadError) as raised:
        _read(server, bundle, tmp_path / "work", "v1.0.0", directory=directory)

    assert raised.value.code == DIRECTORY_NOT_FOUND


@pytest.mark.parametrize(
    "reference", ["v9.9.9", "main", "0" * 40], ids=["missing-tag", "a-branch-is-not-a-tag", "missing-commit"]
)
def test_a_reference_that_the_repository_does_not_hold_is_not_found(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path, reference: str
) -> None:
    repository.commit(_project())
    repository.tag("v1.0.0")

    with pytest.raises(GitReadError) as raised:
        _read(server, bundle, tmp_path / "work", reference)

    assert raised.value.code == REFERENCE_NOT_FOUND


@pytest.mark.parametrize("by_commit", [False, True], ids=["tag", "commit"])
@pytest.mark.parametrize("token", ["another-token-1d2f", None], ids=["refused-token", "no-token"])
def test_a_refused_token_makes_the_repository_unavailable_and_no_message_holds_it(  # noqa: PLR0913, PLR0917
    repository: TestRepository,
    server: GitServer,
    bundle: Path,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    token: str | None,
    by_commit: bool,  # noqa: FBT001
) -> None:
    commit = repository.commit(_project())
    repository.tag("v1.0.0")

    # A commit reference is not a tag, yet a refused token still makes the repository unavailable, not the commit unknown.
    with caplog.at_level(logging.DEBUG), pytest.raises(GitReadError) as raised:
        _read(server, bundle, tmp_path / "work", commit if by_commit else "v1.0.0", token=token)

    assert raised.value.code == GIT_UNAVAILABLE
    for value in (TOKEN, "another-token-1d2f"):
        assert value not in str(raised.value)
        assert value not in caplog.text


def test_the_token_reaches_the_server_as_a_header_and_no_command_line_and_no_file(  # noqa: PLR0913, PLR0917
    repository: TestRepository,
    server: GitServer,
    bundle: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    repository.commit(_project())
    repository.tag("v1.0.0")
    commands: list[list[str]] = []
    run = git_source.run_in_process_group

    def recording(arguments: list[str], **keywords: Any) -> Any:  # noqa: ANN401
        commands.append(list(arguments))
        return run(arguments, **keywords)

    monkeypatch.setattr(git_source, "run_in_process_group", recording)
    work = tmp_path / "work"

    with caplog.at_level(logging.DEBUG):
        _read(server, bundle, work, "v1.0.0")

    encoded = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
    # The token reached the server, as the password of the header.
    assert f"Basic {encoded}" in server.authorizations
    # No command line, no file of the work directory (the configuration of the repository among them)
    # and no log line holds the token or its header.
    assert commands
    for value in (TOKEN, encoded):
        assert not any(value in argument for command in commands for argument in command)
        assert value not in caplog.text
        for path in work.rglob("*"):
            if path.is_file():
                assert value.encode() not in path.read_bytes(), path
    config = (work / "repository" / "config").read_text()
    assert "extraHeader" not in config
    assert "127.0.0.1" not in config
    # The repository holds no hook.
    assert not any((work / "repository" / "hooks").glob("*"))


def test_the_environment_of_git_is_built_for_it_and_holds_the_token_only_as_its_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The token may be in the environment of the git process that reads the adapter source, and
    # nothing of the environment of the worker is copied there (FR-073, session of 2026-12-02).
    monkeypatch.setenv("INFRAHUB_SYNC_API_TOKEN", "marker-worker-token-3b8d")
    monkeypatch.setenv("GIT_ASKPASS", "/usr/local/bin/askpass-of-the-worker")
    address = "https://git.example.com/adapters.git"

    environment = git_source.git_environment(address, TOKEN, program="/usr/bin/git", home=tmp_path)

    assert "INFRAHUB_SYNC_API_TOKEN" not in environment
    assert "GIT_ASKPASS" not in environment
    assert not any("marker-worker-token-3b8d" in value for value in environment.values())
    encoded = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
    holding = [name for name, value in environment.items() if TOKEN in value or encoded in value]
    assert len(holding) == 1
    assert holding[0].startswith("GIT_CONFIG_VALUE_")
    assert environment[holding[0].replace("VALUE", "KEY")] == f"http.{address}.extraHeader"
    assert not any(
        TOKEN in value or encoded in value
        for value in git_source.git_environment(address, None, program="/usr/bin/git", home=tmp_path).values()
    )


def test_the_environment_of_git_holds_the_proxy_variables_of_the_worker_and_no_other(tmp_path: Path) -> None:
    worker = {
        "HTTPS_PROXY": "http://proxy.example:3128",
        "https_proxy": "http://proxy.example:3128",
        "HTTP_PROXY": "http://proxy.example:3129",
        "NO_PROXY": "sync-api",
        "ALL_PROXY": "socks5://proxy.example:1080",
        "all_proxy": "socks5://proxy.example:1081",
        "INFRAHUB_SYNC_WORKER_TOKEN": "marker-worker-token-3b8d",
    }

    environment = git_source.git_environment(
        "https://git.example.com/adapters.git",
        None,
        program="/usr/bin/git",
        home=tmp_path,
        ca_bundle=tmp_path / "bundle.pem",
        proxy=proxy_environment(worker),
    )

    assert {name: environment[name] for name in environment if "proxy" in name.lower()} == {
        "HTTPS_PROXY": "http://proxy.example:3128",
        "https_proxy": "http://proxy.example:3128",
        "HTTP_PROXY": "http://proxy.example:3129",
        "NO_PROXY": "sync-api",
    }
    assert environment["GIT_SSL_CAINFO"] == str(tmp_path / "bundle.pem")
    assert "marker-worker-token-3b8d" not in environment.values()


def test_git_reads_the_repository_through_the_proxy_and_trusts_it_through_the_bundle_only(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path
) -> None:
    repository.commit(_project())
    repository.tag("v1.0.0")
    host = server.address().split("/")[2]

    with ConnectProxy() as proxy:
        tree = _read(server, bundle, tmp_path / "work", "v1.0.0", proxy={"HTTPS_PROXY": proxy.address})
        assert tree.files == _expected()
        assert set(proxy.hosts) == {host}
        # The token goes inside the TLS of the request, never to the proxy.
        assert set(proxy.proxy_authorizations) == {None}

        with pytest.raises(GitReadError) as raised:
            _read(server, bundle, tmp_path / "other", "v1.0.0", ca_bundle=None, proxy={"HTTPS_PROXY": proxy.address})
    assert raised.value.code == GIT_UNAVAILABLE


def test_a_repository_in_no_proxy_is_read_without_the_proxy(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path
) -> None:
    repository.commit(_project())
    repository.tag("v1.0.0")

    with ConnectProxy() as proxy:
        tree = _read(
            server, bundle, tmp_path / "work", "v1.0.0", proxy={"HTTPS_PROXY": proxy.address, "NO_PROXY": "127.0.0.1"}
        )

    assert tree.files == _expected()
    assert proxy.hosts == []


def test_a_proxy_address_with_a_password_is_in_no_error_and_no_log_line(
    repository: TestRepository, bundle: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    repository.commit(_project())
    repository.tag("v1.0.0")
    with ConnectProxy() as proxy:
        address = proxy.address_with("proxy-user", "proxy-password-5a2c")

        with caplog.at_level(logging.DEBUG), pytest.raises(GitReadError) as raised:
            # Nothing listens on the port of the repository: the proxy answers 502.
            read_repository(
                "https://127.0.0.1:9/adapters.git",
                "v1.0.0",
                None,
                token=None,
                work=tmp_path / "work",
                deadline=Deadline.after(60),
                limits=_LIMITS,
                ca_bundle=bundle,
                proxy={"HTTPS_PROXY": address},
            )

    assert proxy.hosts == ["127.0.0.1:9"]
    assert raised.value.code == GIT_UNAVAILABLE
    for text in (str(raised.value), caplog.text):
        assert "proxy-password-5a2c" not in text
        assert address not in text


def test_a_redirect_to_another_host_is_not_followed(
    authority: TestAuthority, repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path
) -> None:
    repository.commit(_project())
    repository.tag("v1.0.0")
    redirecting = GitServer(authority, repository.root, redirect_to=server.address().rsplit("/", 1)[0])

    with redirecting, pytest.raises(GitReadError) as raised:
        _read(server, bundle, tmp_path / "work", "v1.0.0", address=redirecting.address())

    assert raised.value.code == GIT_UNAVAILABLE
    assert redirecting.paths
    assert server.paths == []


def test_another_protocol_than_https_is_refused(tmp_path: Path, bundle: Path) -> None:
    with pytest.raises(GitReadError) as raised:
        read_repository(
            "file:///tmp/repository",
            "v1.0.0",
            None,
            token=None,
            work=tmp_path / "work",
            deadline=Deadline.after(60),
            limits=_LIMITS,
            ca_bundle=bundle,
        )

    assert raised.value.code == GIT_UNAVAILABLE


def test_a_source_above_the_limits_is_invalid(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path
) -> None:
    repository.commit(_project())
    repository.tag("v1.0.0")
    limits = ArchiveLimits(max_file_bytes=_LIMITS.max_file_bytes, max_unpacked_bytes=1024, max_members=1000)

    with pytest.raises(SourceArchiveError) as raised:
        _read(server, bundle, tmp_path / "work", "v1.0.0", limits=limits)

    assert raised.value.code == "adapter-source-invalid"


def test_a_root_file_above_the_limits_is_refused_before_its_content_is_read(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = _project()
    lock = files["adapters/marker/uv.lock"]
    repository.commit(files)
    repository.tag("v1.0.0")
    # A limit below the size of `uv.lock` alone: the root files pass it before any content is read.
    limits = ArchiveLimits(max_file_bytes=_LIMITS.max_file_bytes, max_unpacked_bytes=len(lock) - 1, max_members=1000)
    read: list[list[str]] = []
    contents = git_source._contents

    def recording(git: Any, entries: Any, work: Path) -> dict[str, bytes]:  # noqa: ANN401
        read.append([entry.path for entry in entries])
        return contents(git, entries, work)

    monkeypatch.setattr(git_source, "_contents", recording)

    with pytest.raises(SourceArchiveError) as raised:
        _read(server, bundle, tmp_path / "work", "v1.0.0", limits=limits)

    assert raised.value.code == "adapter-source-invalid"
    assert read == []


def test_a_project_with_no_lock_is_refused_as_a_source_archive_is(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path
) -> None:
    files = _project()
    del files["adapters/marker/uv.lock"]
    repository.commit(files)
    repository.tag("v1.0.0")

    with pytest.raises(SourceArchiveError) as raised:
        _read(server, bundle, tmp_path / "work", "v1.0.0")

    assert raised.value.code == "adapter-source-lock-missing"


# --- The directories that the lock names (ADR-0072) -------------------------------------------------


def test_the_directories_that_the_lock_names_are_read_from_the_same_commit_and_no_other(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path
) -> None:
    """FR-008, FR-010: `peering` gets `django` and `generic`, below their paths; `unused` and the member locks stay out."""
    commit = repository.commit(chain_repository())
    repository.tag("peering/v1.2.0")
    later = chain_repository()
    later["adapters/generic/infrahub_sync_generic/adapter.py"] += b"# a later commit\n"
    repository.commit(later)

    tree = _read(server, bundle, tmp_path / "work", "peering/v1.2.0", directory=CHAIN_DIRECTORY)

    assert tree.commit == commit
    assert dict(tree.files) == chain_source()


def test_a_lock_with_no_directory_source_reads_the_adapter_directory_only(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path
) -> None:
    """FR-011: the files of the marker project, as before, also when other adapters are in the commit."""
    repository.commit({**_project(), **chain_repository()})
    repository.tag("v1.0.0")

    tree = _read(server, bundle, tmp_path / "work", "v1.0.0")

    assert dict(tree.files) == _expected()


def _with_lock(files: dict[str, bytes], old: str, new: str) -> dict[str, bytes]:
    return {**files, f"{CHAIN_DIRECTORY}/uv.lock": CHAIN_LOCK.replace(old, new).encode()}


@pytest.mark.parametrize(
    ("path", "condition"),
    [
        pytest.param("../../../generic", "outside the fetched repository", id="outside-the-repository"),
        pytest.param("../missing", "is not a directory of the commit", id="missing"),
        pytest.param("../generic/pyproject.toml", "is not a directory of the commit", id="a-file"),
    ],
)
def test_a_directory_that_the_commit_does_not_hold_is_refused_with_the_name_of_its_library(  # noqa: PLR0913, PLR0917
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path, path: str, condition: str
) -> None:
    repository.commit(_with_lock(chain_repository(), 'directory = "../generic"', f'directory = "{path}"'))
    repository.tag("v1.0.0")

    with pytest.raises(SourceArchiveError) as raised:
        _read(server, bundle, tmp_path / "work", "v1.0.0", directory=CHAIN_DIRECTORY)

    assert (raised.value.code, raised.value.details) == (
        "adapter-source-local-path",
        {"library": "infrahub-sync-generic"},
    )
    assert condition in str(raised.value)


def test_a_directory_that_is_a_symbolic_link_is_not_followed(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path
) -> None:
    files = {path: content for path, content in chain_repository().items() if not path.startswith("adapters/generic/")}
    repository.commit(files, links={"adapters/generic": "unused"})
    repository.tag("v1.0.0")

    with pytest.raises(SourceArchiveError) as raised:
        _read(server, bundle, tmp_path / "work", "v1.0.0", directory=CHAIN_DIRECTORY)

    assert raised.value.details == {"library": "infrahub-sync-generic"}
    assert "is not a directory of the commit" in str(raised.value)


def test_a_member_with_a_setup_script_is_read_with_it_so_that_the_check_refuses_it(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path
) -> None:
    repository.commit({**chain_repository(), "adapters/generic/setup.py": b"raise SystemExit\n"})
    repository.tag("v1.0.0")

    tree = _read(server, bundle, tmp_path / "work", "v1.0.0", directory=CHAIN_DIRECTORY)

    assert tree.files["../generic/setup.py"] == b"raise SystemExit\n"


def test_the_files_of_the_members_count_in_the_limits_of_a_source(
    repository: TestRepository, server: GitServer, bundle: Path, tmp_path: Path
) -> None:
    repository.commit(chain_repository())
    repository.tag("v1.0.0")
    own = sum(len(content) for path, content in chain_source().items() if not path.startswith("../"))
    limits = ArchiveLimits(max_file_bytes=_LIMITS.max_file_bytes, max_unpacked_bytes=own + 10, max_members=1000)

    with pytest.raises(SourceArchiveError) as raised:
        _read(server, bundle, tmp_path / "work", "v1.0.0", directory=CHAIN_DIRECTORY, limits=limits)

    assert raised.value.code == "adapter-source-invalid"


@pytest.mark.parametrize(
    ("reference", "refused"),
    [
        ("adapter-netbox/1.5.0", False),
        ("v1.0.0", False),
        ("a" * 40, False),
        ("--upload-pack=x", True),
        ("v1..2", True),
        ("v1/", True),
        ("v1.lock", True),
        ("refs/heads/x:refs/tags/y", True),
        ("v1 2", True),
        ("A" * 40 + "x", False),
        ("", True),
    ],
)
def test_a_reference_is_a_commit_or_a_tag_name(reference: str, refused: bool) -> None:  # noqa: FBT001
    assert (reference_refusal(reference) is not None) is refused


@pytest.mark.parametrize(
    ("directory", "refused"),
    [
        ("adapters/netbox", False),
        ("netbox", False),
        ("../netbox", True),
        ("/adapters", True),
        ("adapters/", True),
        ("adapters/./netbox", True),
        ("-netbox", False),
        ("adapters//netbox", True),
    ],
)
def test_a_directory_is_a_relative_path_with_no_dot_part(directory: str, refused: bool) -> None:  # noqa: FBT001
    assert (directory_refusal(directory) is not None) is refused


def test_a_git_program_that_cannot_start_ends_the_read(tmp_path: Path, bundle: Path) -> None:
    with pytest.raises(GitReadError) as raised:
        read_repository(
            "https://127.0.0.1:9/adapters.git",
            "v1.0.0",
            None,
            token=None,
            work=tmp_path / "work",
            deadline=Deadline.after(60),
            limits=_LIMITS,
            ca_bundle=bundle,
            program=str(tmp_path / "no-git"),
        )

    assert raised.value.code == "adapter-build-failed"
