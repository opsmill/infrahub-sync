"""The read of the ``uv.lock`` of an adapter project and the walk of its requirements (spec 031, T152).

The cases are small locks that each show one rule: markers, two versions of one library, provided
libraries and their extras, the groups and extras of the project, the sources of the lock and the
agreement with ``pyproject.toml``. The locks of the maintained projects are tested in
``opsmill/infrahub-sync-adapters`` (T284).
"""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import replace

import pytest

from infrahub_sync.adapter_files import lock as lock_module
from infrahub_sync.adapter_files.libraries import Target, packaged_provided_libraries, target_of
from infrahub_sync.adapter_files.lock import LockError, ProjectLock, read_lock

pytestmark = pytest.mark.skipif(
    sys.version_info < (3, 11) and importlib.util.find_spec("tomli") is None,
    reason="reading a lock needs tomllib (Python 3.11) or tomli",
)

_PYPI = "https://pypi.org/simple"
_PROVIDED = packaged_provided_libraries()
_TARGET = target_of(_PROVIDED, "x86_64")


# --- Small locks, one rule each -------------------------------------------------------------------

_PROJECT = """
[[package]]
name = "demo-adapter"
version = "1.0.0"
source = {{ editable = "." }}
dependencies = [
{dependencies}
]

[package.optional-dependencies]
docs = [{{ name = "sphinx" }}]

[package.dev-dependencies]
dev = [{{ name = "pytest" }}]

[package.metadata]
requires-dist = [
{requires_dist}
]
"""


def _wheel(name: str, version: str, tag: str = "py3-none-any", digest: str = "1" * 64) -> str:
    file_name = f"{name.replace('-', '_')}-{version}-{tag}.whl"
    return f'{{ url = "https://files.example/{file_name}", hash = "sha256:{digest}" }}'


def _package(  # noqa: PLR0913 - each part of a [[package]] table is given once
    name: str,
    version: str = "1.0.0",
    *,
    source: str = f'{{ registry = "{_PYPI}" }}',
    dependencies: str = "",
    extras: dict[str, str] | None = None,
    wheels: tuple[str, ...] | None = None,
    sdist: bool = False,
    resolution_markers: tuple[str, ...] = (),
) -> str:
    listed = ", ".join(wheels if wheels is not None else (_wheel(name, version),))
    lines = [
        "[[package]]",
        f'name = "{name}"',
        f'version = "{version}"',
        f"source = {source}",
        f"dependencies = [{dependencies}]",
    ]
    if resolution_markers:
        lines.append("resolution-markers = [" + ", ".join(f'"{marker}"' for marker in resolution_markers) + "]")
    if sdist:
        lines.append(f'sdist = {{ url = "https://files.example/{name}-{version}.tar.gz", hash = "sha256:{"2" * 64}" }}')
    lines.append(f"wheels = [{listed}]")
    if extras:
        lines.extend(["", "[package.optional-dependencies]"])
        lines.extend(f"{extra} = [{requirements}]" for extra, requirements in extras.items())
    return "\n".join(lines) + "\n"


def _lock(dependencies: list[str], *packages: str, requires_dist: list[str] | None = None) -> ProjectLock:
    project = _PROJECT.format(
        dependencies=",\n".join(f"    {item}" for item in dependencies),
        requires_dist=",\n".join(f"    {item}" for item in (requires_dist or [])),
    )
    common = "".join(_package(name) for name in ("sphinx", "pytest"))
    text = 'version = 1\nrevision = 3\nrequires-python = ">=3.11"\n\n' + project + "\n" + common + "\n".join(packages)
    return read_lock(text, "Demo_Adapter")


def _carried(lock: ProjectLock, target: Target | None = _TARGET, provided: tuple[str, ...] = ("httpx",)) -> list[str]:
    return [f"{package.name}=={package.version}" for package in lock.libraries(provided, target)]


def test_a_requirement_whose_marker_does_not_hold_on_the_target_is_left_out() -> None:
    lock = _lock(
        ['{ name = "colorama", marker = "sys_platform == \'win32\'" }', '{ name = "requests" }'],
        _package("colorama"),
        _package("requests", dependencies='{ name = "idna", marker = "python_full_version < \'3.12\'" }'),
        _package("idna"),
    )

    assert _carried(lock) == ["requests==1.0.0"]
    assert _carried(lock, replace(_TARGET, python_version="3.11", python_tag="cp311")) == [
        "idna==1.0.0",
        "requests==1.0.0",
    ]
    assert _carried(lock, None) == ["colorama==1.0.0", "idna==1.0.0", "requests==1.0.0"]


def test_a_requirement_with_a_version_takes_that_package() -> None:
    lock = _lock(
        [
            '{ name = "pynetbox", version = "7.8.0", source = { registry = "' + _PYPI + '" }, '
            "marker = \"python_full_version < '3.12'\" }",
            '{ name = "pynetbox", version = "7.9.0", source = { registry = "' + _PYPI + '" }, '
            "marker = \"python_full_version >= '3.12'\" }",
        ],
        _package("pynetbox", "7.8.0", resolution_markers=("python_full_version < '3.12'",)),
        _package("pynetbox", "7.9.0", resolution_markers=("python_full_version >= '3.12'",)),
    )

    assert _carried(lock) == ["pynetbox==7.9.0"]
    assert _carried(lock, replace(_TARGET, python_version="3.11", python_tag="cp311")) == ["pynetbox==7.8.0"]


def test_a_requirement_without_a_version_takes_the_package_whose_resolution_markers_hold() -> None:
    lock = _lock(
        ['{ name = "requests" }'],
        _package("requests", dependencies='{ name = "idna" }'),
        _package("idna", "3.0", resolution_markers=("python_full_version < '3.12'",)),
        _package("idna", "3.1", resolution_markers=("python_full_version >= '3.12'",)),
    )

    assert _carried(lock) == ["idna==3.1", "requests==1.0.0"]


def test_the_groups_and_the_extras_of_the_project_are_not_followed() -> None:
    lock = _lock(['{ name = "requests" }'], _package("requests"))

    assert _carried(lock) == ["requests==1.0.0"]


def test_a_provided_library_and_sync_are_left_out_with_their_requirements() -> None:
    lock = _lock(
        ['{ name = "infrahub-sync" }', '{ name = "httpx" }', '{ name = "requests" }'],
        _package("infrahub-sync", "3.0.0", source='{ editable = "../../" }', dependencies='{ name = "rich" }'),
        _package("httpx", source='{ git = "https://github.com/encode/httpx" }', dependencies='{ name = "anyio" }'),
        _package("rich"),
        _package("anyio"),
        _package("requests"),
    )

    assert _carried(lock) == ["requests==1.0.0"]
    lock.check_sources(("httpx",))


def test_a_provided_library_with_an_extra_brings_the_requirements_of_the_extra_only() -> None:
    lock = _lock(
        ['{ name = "httpx", extra = ["http2"] }'],
        _package(
            "httpx",
            dependencies='{ name = "anyio" }',
            extras={"http2": '{ name = "h2" }'},
        ),
        _package("anyio"),
        _package("h2", dependencies='{ name = "hpack" }'),
        _package("hpack"),
    )

    assert _carried(lock, provided=("httpx", "anyio")) == ["h2==1.0.0", "hpack==1.0.0"]


def test_a_carried_library_with_an_extra_brings_the_requirements_of_the_extra() -> None:
    lock = _lock(
        ['{ name = "requests", extra = ["socks"] }'],
        _package("requests", extras={"socks": '{ name = "pysocks" }', "other": '{ name = "chardet" }'}),
        _package("pysocks"),
        _package("chardet"),
    )

    assert _carried(lock) == ["pysocks==1.0.0", "requests==1.0.0"]


@pytest.mark.parametrize(
    ("source", "place"),
    [
        pytest.param('{ editable = "../genericrestapi" }', "the local path '../genericrestapi'", id="editable"),
        pytest.param('{ virtual = "../shared" }', "the local path '../shared'", id="virtual"),
        pytest.param('{ path = "wheels/shared-1.0.0-py3-none-any.whl" }', "the local path", id="path"),
        pytest.param('{ git = "https://github.com/example/shared?rev=1#abc" }', "the Git repository", id="git"),
        pytest.param('{ url = "https://example.org/shared-1.0.0-py3-none-any.whl" }', "the address", id="url"),
        pytest.param('{ registry = "../index" }', "the package index '../index'", id="local-index"),
    ],
)
def test_a_library_that_the_file_would_carry_from_a_local_path_is_refused(source: str, place: str) -> None:
    lock = _lock(['{ name = "shared" }'], _package("shared", source=source))

    with pytest.raises(LockError) as refused:
        lock.check_sources(())

    assert (refused.value.code, refused.value.library) == ("adapter-source-local-path", "shared")
    assert place in str(refused.value)
    assert "publish it to the package index" in str(refused.value)


def test_an_editable_source_names_the_directory_source_that_a_lock_may_hold_instead() -> None:
    """FR-009 of the adapters repository: a uv workspace member is locked as `editable`, and stays refused."""
    lock = _lock(['{ name = "shared" }'], _package("shared", source='{ editable = "../shared" }'))

    with pytest.raises(LockError) as refused:
        lock.check_sources(())

    assert "local source of the kind 'editable'" in str(refused.value)
    assert "a 'directory' source" in str(refused.value)


def test_a_local_path_behind_a_marker_of_another_target_is_refused_too() -> None:
    lock = _lock(
        ['{ name = "shared", marker = "platform_machine == \'aarch64\'" }'],
        _package("shared", source='{ editable = "../shared" }'),
    )

    assert _carried(lock) == []
    with pytest.raises(LockError, match="shared"):
        lock.check_sources(())


# --- Directory sources: another adapter of the same repository (FR-008 to FR-011) -----------------


def _directory(name: str, path: str, dependencies: str = "", requires_dist: str = "") -> str:
    """Return a [[package]] that a lock takes from a directory, as `uv` writes it: no wheel, no sdist."""
    lines = [
        "[[package]]",
        f'name = "{name}"',
        'version = "1.0.0"',
        f'source = {{ directory = "{path}" }}',
        f"dependencies = [{dependencies}]",
        "",
        "[package.metadata]",
        f"requires-dist = [{requires_dist}]",
    ]
    return "\n".join(lines) + "\n"


def _chain_lock() -> ProjectLock:
    """The lock of `peeringmanager`: `djangorestapi` and `genericrestapi`, both by a path from the adapter directory."""
    return _lock(
        ['{ name = "infrahub-sync" }', '{ name = "djangorestapi" }'],
        _package("infrahub-sync", "3.0.0", source='{ directory = "../../" }'),
        _directory(
            "djangorestapi",
            "../djangorestapi",
            '{ name = "infrahub-sync" }, { name = "genericrestapi" }, { name = "requests" }',
            '{ name = "genericrestapi", directory = "../genericrestapi" }, { name = "requests" }',
        ),
        _directory("genericrestapi", "../genericrestapi", '{ name = "infrahub-sync" }'),
        _directory("unused", "../unused"),
        _package("requests"),
    )


def test_a_directory_source_outside_the_adapter_directory_is_accepted_and_is_no_library_to_download() -> None:
    lock = _chain_lock()

    lock.check_sources(("httpx",))

    assert _carried(lock) == ["requests==1.0.0"]
    assert [(member.package.name, member.path) for member in lock.members(("httpx",))] == [
        ("djangorestapi", "../djangorestapi"),
        ("genericrestapi", "../genericrestapi"),
    ]


def test_the_members_are_only_the_directories_that_the_project_reaches() -> None:
    """FR-010: `unused` is a directory of the lock that no requirement of the project names."""
    assert "unused" not in {member.package.name for member in _chain_lock().members(())}


def test_a_lock_with_no_directory_source_has_no_member() -> None:
    """FR-011: a lock where no adapter depends on another installs as before."""
    lock = _lock(['{ name = "requests" }'], _package("requests"))

    assert not lock.members(())


def test_the_path_of_a_member_is_normalized() -> None:
    lock = _lock(['{ name = "shared" }'], _directory("shared", "../other/../shared/"))

    (member,) = lock.members(())

    assert member.path == "../shared"


@pytest.mark.parametrize(
    ("path", "condition"),
    [
        pytest.param("vendor/shared", "inside the adapter directory", id="inside-the-adapter-directory"),
        pytest.param(".", "inside the adapter directory", id="the-adapter-directory"),
        pytest.param("/srv/shared", "not a relative path", id="absolute"),
        pytest.param("C:/shared", "not a relative path", id="drive"),
        pytest.param("..\\\\shared", "not a relative path", id="backslash"),
    ],
)
def test_a_directory_source_that_is_not_another_directory_of_the_repository_is_refused(
    path: str, condition: str
) -> None:
    lock = _lock(['{ name = "shared" }'], _directory("shared", path))

    with pytest.raises(LockError) as refused:
        lock.check_sources(())

    assert (refused.value.code, refused.value.library) == ("adapter-source-local-path", "shared")
    assert condition in str(refused.value)


@pytest.mark.parametrize(
    "other",
    [
        pytest.param(f'registry = "{_PYPI}"', id="registry"),
        pytest.param('editable = "../shared"', id="editable"),
        pytest.param('git = "https://github.com/example/shared?rev=1#abc"', id="git"),
    ],
)
def test_a_directory_source_that_names_another_place_too_is_refused(other: str) -> None:
    with pytest.raises(LockError) as refused:
        _lock(['{ name = "shared" }'], _package("shared", source=f'{{ directory = "../shared", {other} }}'))

    assert refused.value.code == "adapter-source-lock-unreadable"
    assert "names a 'directory' and another place" in str(refused.value)


@pytest.mark.parametrize(
    ("directory", "path", "expected"),
    [
        pytest.param("adapters/peeringmanager", "../genericrestapi", "adapters/genericrestapi", id="sibling"),
        pytest.param("adapters/peeringmanager", "../../vendor/x", "vendor/x", id="from-the-root"),
        pytest.param("adapters/peeringmanager", "../..", "", id="the-root"),
        pytest.param(None, "../x", None, id="root-adapter-outside"),
        pytest.param("adapters/peeringmanager", "../../../x", None, id="outside"),
    ],
)
def test_a_member_path_resolves_from_the_adapter_directory_inside_the_fetched_repository(
    directory: str | None, path: str, expected: str | None
) -> None:
    lock = _lock(['{ name = "shared" }'], _directory("shared", path))
    (member,) = lock.members(())

    if expected is None:
        with pytest.raises(LockError) as refused:
            member.repository_path(directory)
        assert (refused.value.code, refused.value.library) == ("adapter-source-local-path", "shared")
        assert "outside the fetched repository" in str(refused.value)
    else:
        assert member.repository_path(directory) == expected


def test_the_wheels_for_a_target_are_the_wheels_whose_tags_it_supports() -> None:
    package = _package(
        "pydantic-core",
        "2.0.0",
        wheels=(
            _wheel("pydantic-core", "2.0.0", "cp313-cp313-manylinux_2_17_x86_64.manylinux2014_x86_64", "3" * 64),
            _wheel("pydantic-core", "2.0.0", "cp313-cp313-manylinux_2_17_aarch64.manylinux2014_aarch64", "4" * 64),
            _wheel("pydantic-core", "2.0.0", "cp313-cp313-win_amd64", "5" * 64),
            '{ url = "https://files.example/pydantic_core-2.0.0-cp312-cp312-manylinux_2_17_x86_64.whl" }',
        ),
    )
    lock = _lock(['{ name = "pydantic-core" }'], package)
    (carried,) = lock.libraries((), _TARGET)

    assert [wheel.sha256 for wheel in carried.wheels_for(_TARGET)] == ["3" * 64]
    assert [wheel.sha256 for wheel in carried.wheels_for(target_of(_PROVIDED, "aarch64"))] == ["4" * 64]
    assert carried.index == _PYPI
    assert carried.wheels[3].sha256 is None


def test_a_library_with_a_source_distribution_only_has_no_wheel_for_the_target() -> None:
    lock = _lock(['{ name = "legacy" }'], _package("legacy", wheels=(), sdist=True))
    (carried,) = lock.libraries((), _TARGET)

    assert (carried.wheels_for(_TARGET), carried.has_source_distribution) == ((), True)


# --- A lock that cannot be read -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "detail"),
    [
        pytest.param("[[package]\nname = ", "not TOML", id="not-toml"),
        pytest.param('package = "x"\n', "no list of packages", id="no-list"),
        pytest.param(_package("other"), "no package 'demo-adapter'", id="no-project"),
        pytest.param(_package("demo-adapter"), "no package 'demo-adapter'", id="project-from-an-index"),
        pytest.param('[[package]]\nname = "demo-adapter"\n', "source", id="package-without-source"),
    ],
)
def test_a_lock_that_cannot_be_read_is_refused(text: str, detail: str) -> None:
    with pytest.raises(LockError) as refused:
        read_lock(text, "demo-adapter")

    assert refused.value.code == "adapter-source-lock-unreadable"
    assert detail in str(refused.value)
    assert "run `uv lock`" in str(refused.value)


def test_a_requirement_that_names_no_package_of_the_lock_is_refused() -> None:
    lock = _lock(['{ name = "requests" }'])

    with pytest.raises(LockError, match="'requests', which the lock does not record") as refused:
        lock.libraries((), _TARGET)
    assert refused.value.code == "adapter-source-lock-unreadable"


def test_a_marker_that_cannot_be_evaluated_is_refused() -> None:
    lock = _lock(['{ name = "requests", marker = "python_version >< \'3\'" }'], _package("requests"))

    with pytest.raises(LockError, match="marker that cannot be evaluated"):
        lock.libraries((), _TARGET)


def test_a_lock_needs_a_reader_of_toml(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lock_module, "_toml_reader", lambda: None)

    with pytest.raises(LockError, match=r"needs Python 3\.11 or later"):
        read_lock("", "demo-adapter")


# --- The agreement with pyproject.toml ------------------------------------------------------------


def test_a_lock_that_agrees_with_pyproject_passes() -> None:
    lock = _lock(
        ['{ name = "requests", extra = ["socks"] }'],
        _package("requests", extras={"socks": '{ name = "pysocks" }'}),
        _package("pysocks"),
        requires_dist=[
            '{ name = "infrahub-sync", editable = "../../" }',
            '{ name = "requests", extras = ["socks"], specifier = ">=2" }',
            # uv writes the requirements of an extra of the project here too.
            '{ name = "sphinx", marker = "extra == \'docs\'", specifier = ">=7" }',
        ],
    )

    lock.check_agreement(version="1.0", dependencies=["infrahub-sync>=3,<4", "Requests[SOCKS]>=2"])


@pytest.mark.parametrize(
    ("version", "dependencies", "detail"),
    [
        pytest.param("1.0.1", ["requests>=2"], "records the version 1.0.0 of the project", id="version"),
        pytest.param("1.0.0", ["requests>=2", "pynetbox"], "only one of them requires 'pynetbox'", id="added"),
        pytest.param("1.0.0", [], "only one of them requires 'requests'", id="removed"),
        pytest.param("1.0.0", ["requests[socks]>=2"], "requires 'requests', 'requests[socks]'", id="extra"),
        pytest.param("1.0.0", ["requests>=2 ;;"], "cannot be read", id="unreadable-requirement"),
    ],
)
def test_a_lock_that_does_not_agree_with_pyproject_is_refused(
    version: str, dependencies: list[str], detail: str
) -> None:
    lock = _lock(
        ['{ name = "requests" }'],
        _package("requests"),
        requires_dist=['{ name = "requests", specifier = ">=2" }'],
    )

    with pytest.raises(LockError) as refused:
        lock.check_agreement(version=version, dependencies=dependencies)

    assert refused.value.code == "adapter-source-lock-unreadable"
    assert detail in str(refused.value)


_NO_REQUIREMENT_LOCK = """version = 1
revision = 3
requires-python = ">=3.10, <3.14"

[[package]]
name = "infrahub-sync-sample"
version = "1.0.0"
source = { editable = "." }
"""


def test_a_lock_of_a_project_with_no_requirement_agrees_with_an_empty_dependency_list() -> None:
    """`uv` writes no `requires-dist` when `[project] dependencies` is empty, as for the test adapter (T174)."""
    lock = read_lock(_NO_REQUIREMENT_LOCK, "infrahub-sync-sample")

    lock.check_agreement(version="1.0.0", dependencies=[])
    assert lock.libraries(("diffsync",), _TARGET) == ()


def test_a_lock_with_no_requirement_does_not_agree_with_a_stated_requirement() -> None:
    lock = read_lock(_NO_REQUIREMENT_LOCK, "infrahub-sync-sample")

    with pytest.raises(LockError) as refused:
        lock.check_agreement(version="1.0.0", dependencies=["requests>=2"])

    assert refused.value.code == "adapter-source-lock-unreadable"
    assert "only one of them requires 'requests'" in str(refused.value)
