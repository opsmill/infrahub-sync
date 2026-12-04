"""The checks of an adapter file against the provided libraries (`contracts/adapter-file.md`, SC-006)."""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING, Any

import pytest
from packaging.requirements import Requirement
from packaging.tags import Tag

from infrahub_sync.adapter_files.archive import read_archive
from infrahub_sync.adapter_files.declaration import parse_declaration
from infrahub_sync.adapter_files.libraries import (
    LibraryFinding,
    ProvidedLibraries,
    ProvidedLibrariesError,
    Target,
    check_libraries,
    check_stored_libraries,
    check_sync_versions,
    derived_tags,
    libraries_not_required,
    packaged_provided_libraries,
    parse_provided_libraries,
    stored_libraries,
    target_of,
    top_level_name,
)
from tests.adapter_files.archives import (
    LIMITS,
    adapter_members,
    declaration_bytes,
    dist_info,
    record_digest,
    same_crc32,
    zip_bytes,
)

if TYPE_CHECKING:
    from collections.abc import Callable

Members = dict[str, "bytes | str"]

PROVIDED_DOCUMENT: dict[str, Any] = {
    "sync_version": "3.0.0",
    "python_tag": "cp313",
    "python_version": "3.13",
    "glibc_version": "2.36",
    "libraries": [
        {"name": "httpx", "version": "0.28.1", "modules": [{"name": "httpx", "namespace": False}]},
        {"name": "six", "version": "1.17.0", "modules": [{"name": "six", "namespace": False}]},
        {
            "name": "opentelemetry-api",
            "version": "1.30.0",
            "modules": [{"name": "opentelemetry", "namespace": True, "paths": ["opentelemetry/trace/__init__.py"]}],
        },
    ],
}
COMPILED = {"python_tag": "cp313", "platform": "linux_x86_64"}
MANYLINUX_X86 = "cp313-cp313-manylinux_2_17_x86_64.manylinux2014_x86_64"


@pytest.fixture(scope="module")
def provided() -> ProvidedLibraries:
    return parse_provided_libraries(json.dumps(PROVIDED_DOCUMENT))


@pytest.fixture(scope="module")
def target(provided: ProvidedLibraries) -> Target:
    return target_of(provided, "x86_64")


def _vendor(files: Members | None = None, **options: Any) -> Members:  # noqa: ANN401 - the options of `dist_info`
    """Return the members of the carried library `vendor-client`."""
    members: Members = {"vendor_client/__init__.py": ""} if files is None else files
    return dist_info("vendor-client", "2.0.0", members, **options)


def _vendor_with_record(content: bytes, recorded: bytes) -> Members:
    """Return `vendor-client`, whose `RECORD` states the SHA-256 of `recorded` for a module of `content`."""
    members = _vendor({"vendor_client/__init__.py": content})
    record = "vendor_client-2.0.0.dist-info/RECORD"
    members[record] = "".join(
        f"vendor_client/__init__.py,{record_digest(recorded)},{len(recorded)}\n"
        if line.startswith("vendor_client/__init__.py,")
        else f"{line}\n"
        for line in str(members[record]).splitlines()
    )
    return members


_HONEST_MODULE = b"VALUE = 'reviewed'\n"


def _file(*libraries: Members, **declaration: object) -> Members:
    """Return the members of an adapter file of `sample` that carries `libraries`."""
    members = adapter_members(**declaration)
    for library in libraries:
        members.update(library)
    return members


def _findings(members: Members, provided: ProvidedLibraries, target: Target) -> tuple[LibraryFinding, ...]:
    view = read_archive(zip_bytes(members), LIMITS)
    return check_libraries(view, parse_declaration(view.declaration), provided, target)


def _codes(findings: tuple[LibraryFinding, ...]) -> set[str]:
    return {finding.code for finding in findings}


ACCEPTED: dict[str, Callable[[], Members]] = {
    "no-carried-library": _file,
    "pure-library-with-a-met-requirement": lambda: _file(_vendor(requires=("httpx>=0.27,<1", "six"))),
    "requirement-on-sync-itself": lambda: _file(_vendor(requires=("infrahub-sync>=3.0.0a1,<4",))),
    "requirement-on-a-carried-library": lambda: _file(
        _vendor(requires=("Other_Lib>=1.0",)), dist_info("other-lib", "1.2.0", {"other_lib.py": ""})
    ),
    "requirement-for-another-python": lambda: _file(_vendor(requires=('tomli>=2; python_version < "3.11"',))),
    "requirement-for-another-system": lambda: _file(_vendor(requires=('pywin32; sys_platform == "win32"',))),
    "requirement-of-an-extra-that-nothing-asks-for": lambda: _file(_vendor(requires=('absent; extra == "aio"',))),
    "universal-tag": lambda: _file(_vendor(tags=("py2-none-any", "py3-none-any"))),
    "addition-to-a-provided-namespace": lambda: _file(
        dist_info("opentelemetry-sdk", "1.30.0", {"opentelemetry/sdk/__init__.py": ""})
    ),
    "a-namespace-of-its-own": lambda: _file(
        dist_info("azure-core", "1.0.0", {"azure/core/__init__.py": ""}),
        dist_info("azure-identity", "1.0.0", {"azure/identity/__init__.py": ""}),
    ),
    "a-record-that-lists-an-absent-file": lambda: _file(
        {
            **_vendor(),
            "vendor_client-2.0.0.dist-info/RECORD": (
                "vendor_client/__init__.py,,\n../../bin/vendor,,\nvendor_client-2.0.0.dist-info/METADATA,,\n"
            ),
        }
    ),
    "a-record-whose-hashes-match-the-members": lambda: _file(_vendor_with_record(_HONEST_MODULE, _HONEST_MODULE)),
    "compiled-libraries-with-three-interpreter-tags": lambda: _file(
        dist_info(
            "cachebox", "5.0", {"cachebox/__init__.py": "", "cachebox/_core.so": b"\x7fELF"}, tags=(MANYLINUX_X86,)
        ),
        dist_info("jh2", "5.0", {"jh2/__init__.py": ""}, tags=("cp311-abi3-manylinux_2_28_x86_64",)),
        dist_info("qh3", "1.0", {"qh3/__init__.py": ""}, tags=("cp37-abi3-manylinux_2_34_x86_64",)),
        _vendor(),
        **COMPILED,
    ),
}


@pytest.mark.parametrize("case", sorted(ACCEPTED))
def test_a_file_that_follows_the_rules_has_no_finding(case: str, provided: ProvidedLibraries, target: Target) -> None:
    assert _findings(ACCEPTED[case](), provided, target) == ()


REFUSED: dict[str, tuple[str, Callable[[], Members]]] = {
    "carries-a-provided-library": (
        "adapter-library-provided",
        lambda: _file(dist_info("HTTPX", "0.28.1", {"httpx_copy/__init__.py": ""})),
    ),
    "carries-sync": (
        "adapter-library-provided",
        lambda: _file(dist_info("infrahub-sync", "3.0.0", {"sync_copy/__init__.py": ""})),
    ),
    "requirement-above-the-provided-version": (
        "adapter-library-version",
        lambda: _file(_vendor(requires=("httpx>=1.0",))),
    ),
    "requirement-above-the-carried-version": (
        "adapter-library-version",
        lambda: _file(_vendor(requires=("other-lib>=2",)), dist_info("other-lib", "1.2.0", {"other_lib.py": ""})),
    ),
    "requirement-above-the-sync-version": (
        "adapter-library-version",
        lambda: _file(_vendor(requires=("infrahub-sync>=4",))),
    ),
    "requirement-neither-provided-nor-carried": (
        "adapter-library-missing",
        lambda: _file(_vendor(requires=("absent-lib>=1",))),
    ),
    "requirement-for-linux-only": (
        "adapter-library-missing",
        lambda: _file(_vendor(requires=('absent-lib; sys_platform == "linux" and python_version >= "3.13"',))),
    ),
    "requirement-of-an-extra-that-a-library-asks-for": (
        "adapter-library-missing",
        lambda: _file(
            _vendor(requires=('absent-lib; extra == "aio"',)),
            dist_info("other-lib", "1.2.0", {"other_lib.py": ""}, requires=("vendor-client[aio]",)),
        ),
    ),
    "module-of-a-provided-library": (
        "adapter-module-collision",
        lambda: _file(_vendor({"httpx/__init__.py": ""})),
    ),
    "single-file-module-of-a-provided-library": (
        "adapter-module-collision",
        lambda: _file(_vendor({"six.py": ""})),
    ),
    "compiled-module-of-a-provided-library": (
        "adapter-module-collision",
        lambda: _file(_vendor({"six.cpython-313-x86_64-linux-gnu.so": b""}, tags=(MANYLINUX_X86,)), **COMPILED),
    ),
    "module-named-json": (
        "adapter-module-collision",
        lambda: _file(_vendor({"json.py": ""})),
    ),
    "package-of-the-standard-library": (
        "adapter-module-collision",
        lambda: _file(_vendor({"email/__init__.py": ""})),
    ),
    "module-infrahub-sync": (
        "adapter-module-collision",
        lambda: _file(_vendor({"infrahub_sync/adapters/extra.py": ""})),
    ),
    "path-of-a-provided-namespace": (
        "adapter-module-collision",
        lambda: _file(_vendor({"opentelemetry/trace/__init__.py": ""})),
    ),
    "provided-namespace-made-a-regular-package": (
        "adapter-module-collision",
        lambda: _file(_vendor({"opentelemetry/__init__.py": "", "opentelemetry/sdk/__init__.py": ""})),
    ),
    "root-module-file-named-as-a-provided-namespace": (
        "adapter-module-collision",
        lambda: _file(_vendor({"vendor_client/__init__.py": "", "opentelemetry.py": ""})),
    ),
    "root-compiled-module-named-as-a-provided-namespace": (
        "adapter-module-collision",
        lambda: _file(
            _vendor(
                {"vendor_client/__init__.py": "", "opentelemetry.cpython-313-x86_64-linux-gnu.so": b""},
                tags=(MANYLINUX_X86,),
            ),
            **COMPILED,
        ),
    ),
    "root-byte-code-file-named-as-a-provided-namespace": (
        "adapter-module-collision",
        lambda: _file(_vendor({"vendor_client/__init__.py": "", "opentelemetry.pyc": b""})),
    ),
    "byte-code-file-in-the-adapter-package": (
        "adapter-file-unexpected-member",
        lambda: _file({"infrahub_sync_sample/hidden.pyc": b""}),
    ),
    "optimized-byte-code-file-in-a-carried-library": (
        "adapter-file-unexpected-member",
        lambda: _file(_vendor({"vendor_client/__init__.py": "", "vendor_client/speed.pyo": b""})),
    ),
    "byte-code-cache-directory": (
        "adapter-file-unexpected-member",
        lambda: _file({"infrahub_sync_sample/__pycache__/adapter.cpython-313.pyc": b""}),
    ),
    "file-in-a-byte-code-cache-directory": (
        "adapter-file-unexpected-member",
        lambda: _file(_vendor({"vendor_client/__init__.py": "", "vendor_client/__pycache__/notes.txt": ""})),
    ),
    "record-hash-of-other-content-with-the-same-size-and-crc-32": (
        "adapter-file-record-mismatch",
        lambda: _file(_vendor_with_record(_HONEST_MODULE, same_crc32(_HONEST_MODULE, len(_HONEST_MODULE)))),
    ),
    "pth-file": (
        "adapter-file-unexpected-member",
        lambda: _file(_vendor({"vendor_client/__init__.py": "", "vendor_client.pth": "import os\n"})),
    ),
    "pth-file-in-a-package": (
        "adapter-file-unexpected-member",
        lambda: _file(_vendor({"vendor_client/__init__.py": "", "vendor_client/data/x.pth": ""})),
    ),
    "sitecustomize": (
        "adapter-file-unexpected-member",
        lambda: _file(_vendor({"vendor_client/__init__.py": "", "sitecustomize.py": ""})),
    ),
    "usercustomize-package": (
        "adapter-file-unexpected-member",
        lambda: _file(_vendor({"vendor_client/__init__.py": "", "usercustomize/__init__.py": ""})),
    ),
    "sitecustomize-in-a-package": (
        "adapter-file-unexpected-member",
        lambda: _file(_vendor({"vendor_client/__init__.py": "", "vendor_client/sitecustomize.py": ""})),
    ),
    "member-in-no-record": (
        "adapter-file-unexpected-member",
        lambda: _file(_vendor(), {"vendor_client/added_later.py": ""}),
    ),
    "member-at-the-root-in-no-record": (
        "adapter-file-unexpected-member",
        lambda: _file({"notes.txt": ""}),
    ),
    "carried-library-with-no-dist-info": (
        "adapter-file-unexpected-member",
        lambda: _file({"loose_library/__init__.py": "", "loose_library/client.py": ""}),
    ),
    "dist-info-with-no-metadata": (
        "adapter-file-unexpected-member",
        lambda: _file({"vendor-1.0.dist-info/WHEEL": "Tag: py3-none-any\n", "vendor-1.0.dist-info/RECORD": ""}),
    ),
    "dist-info-with-no-record": (
        "adapter-file-unexpected-member",
        lambda: _file(_vendor(record=False)),
    ),
    "library-carried-twice": (
        "adapter-file-unexpected-member",
        lambda: _file(_vendor(), dist_info("Vendor_Client", "2.1.0", {"vendor_client_2/__init__.py": ""})),
    ),
    "requirement-that-cannot-be-read": (
        "adapter-file-unexpected-member",
        lambda: _file(_vendor(requires=("not a requirement !!",))),
    ),
    "adapter-entry-point": (
        "adapter-file-unexpected-member",
        lambda: _file(_vendor(entry_points="[infrahub_sync.adapters]\nother = vendor_client:Adapter\n")),
    ),
    "compiled-library-in-a-file-declared-pure": (
        "adapter-platform-mismatch",
        lambda: _file(_vendor(tags=(MANYLINUX_X86,))),
    ),
    "pure-libraries-in-a-file-declared-compiled": (
        "adapter-platform-mismatch",
        lambda: _file(_vendor(), **COMPILED),
    ),
    "compiled-for-another-processor": (
        "adapter-platform-mismatch",
        lambda: _file(
            _vendor(tags=("cp313-cp313-manylinux_2_28_aarch64",)), python_tag="cp313", platform="linux_aarch64"
        ),
    ),
    "compiled-for-two-processors": (
        "adapter-platform-mismatch",
        lambda: _file(
            _vendor(tags=(MANYLINUX_X86,)),
            dist_info("other-lib", "1.0", {"other_lib/__init__.py": ""}, tags=("cp313-cp313-manylinux_2_28_aarch64",)),
            **COMPILED,
        ),
    ),
    "compiled-for-macos": (
        "adapter-platform-mismatch",
        lambda: _file(_vendor(tags=("cp313-cp313-macosx_11_0_arm64",)), **COMPILED),
    ),
    "compiled-for-a-newer-c-library": (
        "adapter-platform-mismatch",
        lambda: _file(_vendor(tags=("cp313-cp313-manylinux_2_39_x86_64",)), **COMPILED),
    ),
    "compiled-for-musl": (
        "adapter-platform-mismatch",
        lambda: _file(_vendor(tags=("cp313-cp313-musllinux_1_2_x86_64",)), **COMPILED),
    ),
    "compiled-for-another-interpreter": (
        "adapter-platform-mismatch",
        lambda: _file(_vendor(tags=("cp312-cp312-manylinux_2_28_x86_64",)), **COMPILED),
    ),
    "stable-interface-of-a-later-interpreter": (
        "adapter-platform-mismatch",
        lambda: _file(_vendor(tags=("cp314-abi3-manylinux_2_28_x86_64",)), **COMPILED),
    ),
    "pure-library-for-python-2": (
        "adapter-platform-mismatch",
        lambda: _file(_vendor(tags=("py2-none-any",))),
    ),
    "library-with-no-wheel-file": (
        "adapter-platform-mismatch",
        lambda: {name: content for name, content in _file(_vendor()).items() if not name.endswith(".dist-info/WHEEL")},
    ),
    "compiled-code-that-no-tag-accounts-for": (
        "adapter-platform-mismatch",
        lambda: _file(_vendor({"vendor_client/__init__.py": "", "vendor_client/_speed.so": b"\x7fELF"})),
    ),
    "entry-module-not-in-the-file": (
        "adapter-entry-outside-file",
        lambda: _file(
            entry={"adapter": "infrahub_sync_sample.absent:SampleAdapter", "model": "infrahub_sync_sample.adapter:M"}
        ),
    ),
    "entry-module-in-sync": (
        "adapter-entry-outside-file",
        lambda: _file(
            entry={"adapter": "infrahub_sync_sample.adapter:SampleAdapter", "model": "diffsync:DiffSyncModel"}
        ),
    ),
    "compiled-code-in-the-adapter-package-of-a-compiled-adapter-project": (
        "adapter-compiled-code-not-supported",
        lambda: _compiled_adapter_project("infrahub_sync_sample/_speedups.cpython-313-x86_64-linux-gnu.so"),
    ),
    "compiled-code-in-the-adapter-package-of-a-pure-adapter-project": (
        "adapter-compiled-code-not-supported",
        lambda: _file({"infrahub_sync_sample/_speedups.so": b"\x7fELF"}),
    ),
}

_ADAPTER_PROJECT_COMPILED_MEMBERS = (
    "infrahub_sync_sample/_speedups.cpython-313-x86_64-linux-gnu.so",
    "infrahub_sync_sample/vendored/libfast.so",
    "infrahub_sync_sample/_native.pyd",
    "infrahub_sync_sample/libfast.dylib",
    "infrahub_sync_sample/fast.dll",
    "infrahub_sync_sample.cpython-313-x86_64-linux-gnu.so",
)


def _compiled_adapter_project(member: str) -> Members:
    """Return a file whose adapter project states the platform of the target and holds ``member``.

    Every other check accepts it: the tag of the project is one that the target supports, and the
    declaration states the platform that the carried libraries give.
    """
    project = dist_info("infrahub-sync-sample", "1.0.0", {member: b"\x7fELF"}, tags=(MANYLINUX_X86,))
    return _file(project, **COMPILED)


@pytest.mark.parametrize("member", _ADAPTER_PROJECT_COMPILED_MEMBERS)
def test_compiled_code_in_the_adapter_package_is_the_only_finding_of_a_file_that_passes_every_other_check(
    member: str, provided: ProvidedLibraries, target: Target
) -> None:
    (finding,) = _findings(_compiled_adapter_project(member), provided, target)

    assert finding.code == "adapter-compiled-code-not-supported"
    assert repr(member) in finding.message


def test_compiled_code_in_a_pure_adapter_package_is_refused_with_its_own_code_first(
    provided: ProvidedLibraries, target: Target
) -> None:
    """A pure file with compiled code also gives a platform finding; the refusal takes the first code."""
    findings = _findings(_file({"infrahub_sync_sample/_speedups.so": b"\x7fELF"}), provided, target)

    assert [finding.code for finding in findings] == [
        "adapter-compiled-code-not-supported",
        "adapter-platform-mismatch",
    ]


def test_compiled_code_in_a_carried_library_beside_the_adapter_package_is_accepted(
    provided: ProvidedLibraries, target: Target
) -> None:
    members = _file(
        _vendor({"vendor_client/__init__.py": "", "vendor_client/_speed.so": b"\x7fELF"}, tags=(MANYLINUX_X86,)),
        **COMPILED,
    )

    assert _findings(members, provided, target) == ()


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_a_file_that_breaks_a_rule_is_refused_with_its_code(
    case: str, provided: ProvidedLibraries, target: Target
) -> None:
    code, members = REFUSED[case]

    findings = _findings(members(), provided, target)

    assert code in _codes(findings), findings
    assert all(finding.message for finding in findings)


def test_every_code_of_the_contract_has_a_case() -> None:
    assert {code for code, _ in REFUSED.values()} == {
        "adapter-library-provided",
        "adapter-library-version",
        "adapter-library-missing",
        "adapter-module-collision",
        "adapter-file-unexpected-member",
        "adapter-file-record-mismatch",
        "adapter-platform-mismatch",
        "adapter-entry-outside-file",
        "adapter-compiled-code-not-supported",
    }


def test_a_version_refusal_names_the_library_the_specifier_and_the_provided_version(
    provided: ProvidedLibraries, target: Target
) -> None:
    (finding,) = _findings(_file(_vendor(requires=("httpx>=1.0",))), provided, target)

    assert finding.code == "adapter-library-version"
    assert "'httpx'" in finding.message
    assert ">=1.0" in finding.message
    assert "0.28.1" in finding.message


def test_each_cause_is_reported_in_one_result(provided: ProvidedLibraries, target: Target) -> None:
    members = _file(_vendor({"json.py": "", "vendor_client.pth": ""}, requires=("absent-lib", "httpx>=1")))

    assert _codes(_findings(members, provided, target)) == {
        "adapter-file-unexpected-member",
        "adapter-library-missing",
        "adapter-library-version",
        "adapter-module-collision",
    }


def test_a_message_bounds_the_names_it_takes_from_the_file(provided: ProvidedLibraries, target: Target) -> None:
    members = _file({f"loose_{'x' * 240}_{number}/__init__.py": "" for number in range(50)})

    (finding,) = _findings(members, provided, target)

    assert "and 45 more" in finding.message
    assert len(finding.message) < 1200


def test_the_answer_is_the_one_of_the_target_and_not_of_this_computer(provided: ProvidedLibraries) -> None:
    """The same compiled file is accepted for its processor type and refused for the other one."""
    members = _file(_vendor(tags=("cp313-cp313-manylinux_2_28_aarch64",)), python_tag="cp313", platform="linux_aarch64")

    assert _findings(members, provided, target_of(provided, "arm64")) == ()
    assert _codes(_findings(members, provided, target_of(provided, "amd64"))) == {"adapter-platform-mismatch"}


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ((), ("py3", "any")),
        (("py3-none-any",), ("py3", "any")),
        ((MANYLINUX_X86,), ("cp313", "linux_x86_64")),
        (("cp37-abi3-manylinux_2_28_aarch64",), ("cp313", "linux_aarch64")),
        (("cp313-cp313-macosx_11_0_arm64",), None),
    ],
)
def test_the_tag_of_a_file_is_derived_from_its_wheel_files(
    tags: tuple[str, ...], expected: tuple[str, str] | None, target: Target
) -> None:
    members = _file(_vendor(tags=tags)) if tags else _file()

    assert derived_tags(read_archive(zip_bytes(members), LIMITS), target) == expected


def test_a_file_with_two_compiled_platforms_has_no_derived_tag(target: Target) -> None:
    members = REFUSED["compiled-for-two-processors"][1]()

    assert derived_tags(read_archive(zip_bytes(members), LIMITS), target) is None


def test_the_supported_tags_are_those_of_the_image(target: Target) -> None:
    supported = target.supported_tags

    assert Tag("cp313", "cp313", "manylinux_2_36_x86_64") in supported
    assert Tag("cp313", "cp313", "manylinux1_x86_64") in supported
    assert Tag("cp37", "abi3", "manylinux2014_x86_64") in supported
    assert Tag("py3", "none", "any") in supported
    assert Tag("cp313", "cp313", "manylinux_2_37_x86_64") not in supported
    assert Tag("cp313", "cp313", "manylinux_2_36_aarch64") not in supported
    assert not any("macosx" in tag.platform or "win" in tag.platform for tag in supported)


def test_the_marker_environment_is_the_one_of_the_image(target: Target) -> None:
    environment = target.marker_environment()

    assert environment["sys_platform"] == "linux"
    assert environment["python_version"] == "3.13"
    assert environment["platform_machine"] == "x86_64"


def test_a_processor_type_that_the_image_is_not_published_for_is_refused(provided: ProvidedLibraries) -> None:
    with pytest.raises(ValueError, match="processor type"):
        target_of(provided, "riscv64")


def _not_required(*libraries: Members, target: Target, **options: Any) -> tuple[str, ...]:  # noqa: ANN401
    view = read_archive(zip_bytes(_file(*libraries)), LIMITS)
    return libraries_not_required(view, "infrahub-sync-sample", target, **options)


def _library(name: str, *requires: str) -> Members:
    return dist_info(name, "1.0", {f"{name.replace('-', '_')}.py": ""}, requires=requires)


def test_a_library_is_required_when_the_requirements_lead_to_it_from_the_project(target: Target) -> None:
    """`sample` requires `one`, which requires `two`. Nothing requires `three`."""
    libraries = (
        _library("infrahub-sync-sample", "one>=1", "httpx"),
        _library("one", "Two"),
        _library("two", "infrahub-sync-sample"),
        _library("three", "one"),
    )

    assert _not_required(*libraries, target=target) == ("three",)


def test_a_requirement_whose_marker_does_not_hold_on_the_target_requires_nothing(target: Target) -> None:
    libraries = (
        _library("infrahub-sync-sample", "one ; sys_platform == 'win32'", "two ; sys_platform == 'linux'"),
        _library("one"),
        _library("two"),
    )

    assert _not_required(*libraries, target=target) == ("one",)


def test_a_requirement_of_an_extra_counts_when_a_requirement_asks_for_that_extra(target: Target) -> None:
    """`one[more]` is required, so `two` is; nothing asks for the extra `other`, so `three` is not."""
    libraries = (
        _library("infrahub-sync-sample", "one[more]"),
        _library("one", "two ; extra == 'more'", "three ; extra == 'other'"),
        _library("two"),
        _library("three"),
    )

    assert _not_required(*libraries, target=target) == ("three",)


def test_the_requirements_that_the_caller_gives_for_a_library_that_is_not_carried_count(target: Target) -> None:
    """The file does not carry `httpx`. The caller states that it requires `one[more]`."""
    libraries = (
        _library("infrahub-sync-sample", "httpx[http2]"),
        _library("one", "two ; extra == 'more'"),
        _library("two"),
        _library("three"),
    )
    also_required = {"httpx": [Requirement("one[more]")], "requests": [Requirement("three")]}

    assert _not_required(*libraries, target=target) == ("one", "three", "two")
    assert _not_required(*libraries, target=target, also_required=also_required) == ("three",)


def test_stored_libraries_hold_what_the_version_check_needs(provided: ProvidedLibraries, target: Target) -> None:
    view = read_archive(zip_bytes(_file(_vendor(requires=("httpx>=0.27",), tags=("py3-none-any",)))), LIMITS)

    stored = stored_libraries(view)

    assert json.loads(stored) == {
        "libraries": [
            {"name": "vendor-client", "version": "2.0.0", "requires": ["httpx>=0.27"], "tags": ["py3-none-any"]}
        ]
    }
    assert check_stored_libraries(stored, provided, target) == ()


def test_stored_libraries_are_checked_against_another_sync_release(target: Target) -> None:
    """The file was accepted with httpx 0.28.1. A release that provides 0.26, vendor-client or no six refuses it."""
    members = _file(_vendor(requires=("httpx>=0.27", "six")))
    stored = stored_libraries(read_archive(zip_bytes(members), LIMITS))
    later = json.loads(json.dumps(PROVIDED_DOCUMENT))
    later["libraries"] = [
        {"name": "httpx", "version": "0.26.0", "modules": []},
        {"name": "vendor-client", "version": "9.0", "modules": []},
    ]

    findings = check_stored_libraries(stored, parse_provided_libraries(json.dumps(later)), target)

    assert [finding.code for finding in findings] == [
        "adapter-library-provided",
        "adapter-library-version",
        "adapter-library-missing",
    ]


@pytest.mark.parametrize(
    "stored",
    ["", "[]", "{}", '{"libraries": [{"name": "x"}]}', '{"libraries": [{"name": 1, "version": "1", "requires": []}]}'],
)
def test_stored_libraries_that_cannot_be_read_are_an_error(
    stored: str, provided: ProvidedLibraries, target: Target
) -> None:
    with pytest.raises(ValueError, match="stored libraries"):
        check_stored_libraries(stored, provided, target)


def test_no_code_of_the_file_runs_when_it_is_checked(provided: ProvidedLibraries, target: Target) -> None:
    """Every module of the file raises when it is imported, and the checks finish."""
    bomb = "raise SystemExit('the adapter file was imported')\n"
    members = _file(_vendor({"vendor_client/__init__.py": bomb}, requires=("httpx",)))
    members["infrahub_sync_sample/__init__.py"] = bomb
    members["infrahub_sync_sample/adapter.py"] = bomb
    before = set(sys.modules)

    view = read_archive(zip_bytes(members), LIMITS)
    findings = check_libraries(view, parse_declaration(view.declaration), provided, target)
    stored_libraries(view)

    assert findings == ()
    assert not {
        name for name in set(sys.modules) - before if name.startswith(("vendor_client", "infrahub_sync_sample"))
    }


@pytest.mark.parametrize(
    ("path", "name"),
    [
        ("httpx/_client.py", "httpx"),
        ("six.py", "six"),
        ("ujson.cpython-313-x86_64-linux-gnu.so", "ujson"),
        ("_cffi_backend.abi3.so", "_cffi_backend"),
        ("opentelemetry/trace/__init__.py", "opentelemetry"),
        ("httpx-0.28.1.dist-info/METADATA", None),
        ("../../bin/httpx", None),
        ("__pycache__/six.cpython-313.pyc", None),
        ("README.txt", None),
        ("vendor.pth", None),
    ],
)
def test_the_top_level_name_of_an_installed_path(path: str, name: str | None) -> None:
    assert top_level_name(path) == name


def _changed(**changes: object) -> str:
    return json.dumps({**PROVIDED_DOCUMENT, **changes})


@pytest.mark.parametrize(
    "document",
    [
        "not json",
        "[]",
        _changed(libraries="httpx"),
        _changed(sync_version=""),
        _changed(python_tag="py3"),
        _changed(python_version="3.12"),
        _changed(glibc_version="bookworm"),
        _changed(libraries=[{"name": "httpx", "version": "0.28.1"}]),
        _changed(libraries=[{"name": "httpx", "version": "not a version", "modules": []}]),
        _changed(libraries=[{"name": "httpx", "version": "1", "modules": [{"name": "httpx"}]}]),
        _changed(
            libraries=[{"name": "httpx", "version": "1", "modules": [{"name": "h", "namespace": True, "paths": 1}]}]
        ),
        _changed(
            libraries=[{"name": "A_b", "version": "1", "modules": []}, {"name": "a-b", "version": "2", "modules": []}]
        ),
    ],
)
def test_a_provided_libraries_document_of_another_shape_is_refused(document: str) -> None:
    with pytest.raises(ProvidedLibrariesError):
        parse_provided_libraries(document)


def test_the_packaged_provided_libraries_are_read_from_the_sync_package() -> None:
    provided = packaged_provided_libraries()

    assert provided.python_tag == "cp313"
    assert "httpx" in provided.versions
    assert "infrahub-sync" in provided.versions
    assert {"infrahub_sync", "opsmill_prefect_extras", "httpx", "pydantic"} <= provided.regular_modules
    assert "opentelemetry/trace/__init__.py" in provided.namespace_paths["opentelemetry"]
    assert "opentelemetry" not in provided.regular_modules


@pytest.mark.parametrize(
    ("sync_versions", "sync_version", "codes"),
    [
        pytest.param(">=3.0.0a6,<4", "3.0.0a6", [], id="first-pre-release"),
        pytest.param(">=3.0.0a6,<4", "3.2.0", [], id="release"),
        pytest.param(">=3.0.0a6,<4", "3.0.0a5", ["adapter-sync-version-unsupported"], id="earlier-pre-release"),
        pytest.param(">=3.0.0a6,<4", "4.0.0", ["adapter-sync-version-unsupported"], id="next-major"),
        pytest.param(">=3.0.0a6,<4", "not a version", ["adapter-sync-version-unsupported"], id="no-version"),
    ],
)
def test_sync_versions_must_include_the_sync_version(sync_versions: str, sync_version: str, codes: list[str]) -> None:
    declaration = parse_declaration(declaration_bytes(sync_versions=sync_versions))

    findings = check_sync_versions(declaration, sync_version)

    assert [finding.code for finding in findings] == codes
    for finding in findings:
        assert sync_versions in finding.message
        assert sync_version in finding.message
