"""The checks of an install on the files of the real Peering Manager adapter (ADR 0072, ADR 0073).

``adapters/peeringmanager`` of ``opsmill/infrahub-sync-adapters`` has the roles ``source`` and
``destination``, and its lock takes ``adapters/djangorestapi`` and ``adapters/genericrestapi`` as
``directory`` sources. This test selects its files as the Git read of an install does, from the
commit that ``HEAD`` of a checkout names, and runs the checks that need no package index: the rules
of a source, the reserved name, the Sync versions and the module names.

Set ``INFRAHUB_SYNC_ADAPTERS_CHECKOUT`` to the path of a checkout of that repository. The test skips
when the variable is not set or when the checkout holds no ``adapters/peeringmanager``.
"""

from __future__ import annotations

import os
import subprocess  # noqa: S404
from pathlib import Path
from typing import TYPE_CHECKING, Final

import pytest

from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME
from infrahub_sync.adapter_files.libraries import (
    check_sync_versions,
    packaged_provided_libraries,
    source_module_findings,
)
from infrahub_sync.adapter_files.source_archive import (
    MEMBER_BUILD_SCRIPT,
    MEMBER_ROOT_FILE_NAMES,
    ROOT_FILE_NAMES,
    check_source,
    is_package_file,
    lock_members,
    member_package,
    project_package,
)
from infrahub_sync.service.adapter_checks import check_sync_adapter_name

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

_CHECKOUT_VARIABLE: Final = "INFRAHUB_SYNC_ADAPTERS_CHECKOUT"
_DIRECTORY: Final = "adapters/peeringmanager"


def _checkout() -> Path | None:
    value = os.environ.get(_CHECKOUT_VARIABLE, "")
    if not value:
        return None
    checkout = Path(value)
    return checkout if (checkout / _DIRECTORY / DECLARATION_FILE_NAME).is_file() else None


_CHECKOUT: Final = _checkout()

pytestmark = pytest.mark.skipif(
    _CHECKOUT is None, reason=f"{_CHECKOUT_VARIABLE} names no checkout that holds {_DIRECTORY}"
)


def _git(checkout: Path, *arguments: str) -> bytes:
    return subprocess.run(  # noqa: S603
        ["git", "-C", str(checkout), *arguments],  # noqa: S607
        check=True,
        capture_output=True,
    ).stdout


def _committed(checkout: Path, directory: str) -> dict[str, bytes]:
    """Return the files of ``directory`` at ``HEAD``, keyed by their path from ``directory``."""
    listed = _git(checkout, "ls-tree", "-r", "-z", "--name-only", "HEAD", "--", f"{directory}/")
    paths = [path for path in listed.decode().split("\0") if path]
    return {path.removeprefix(f"{directory}/"): _git(checkout, "show", f"HEAD:{path}") for path in paths}


def _selected(files: Mapping[str, bytes], root_names: Collection[str], package: str | None) -> dict[str, bytes]:
    return {
        path: content
        for path, content in files.items()
        if path in root_names or (package is not None and is_package_file(path, package))
    }


def _source_files(checkout: Path, provided: Collection[str]) -> dict[str, bytes]:
    """Select the files of the adapter and of each member as ``read_repository`` of ``git_source`` does."""
    committed = _committed(checkout, _DIRECTORY)
    root = _selected(committed, ROOT_FILE_NAMES, None)
    files = _selected(committed, ROOT_FILE_NAMES, project_package(root))
    for member in lock_members(root, provided):
        member_files = _committed(checkout, member.repository_path(_DIRECTORY))
        names = (*MEMBER_ROOT_FILE_NAMES, MEMBER_BUILD_SCRIPT)
        package = member_package(member_files.get(DECLARATION_FILE_NAME, b""))
        selected = _selected(member_files, names, package)
        files.update((f"{member.path}/{path}", content) for path, content in selected.items())
    return dict(sorted(files.items()))


def test_the_real_peering_manager_adapter_passes_the_checks_of_an_install_with_both_roles() -> None:
    assert _CHECKOUT is not None
    provided = packaged_provided_libraries()

    source = check_source(
        _source_files(_CHECKOUT, provided.versions), provided=provided.versions, reserved=check_sync_adapter_name
    )

    assert source.declaration.name == "peeringmanager"
    assert source.declaration.roles == ("source", "destination")
    assert source.declaration.destination_schema_read is True
    assert [(member.path, member.project_name) for member in source.members] == [
        ("../djangorestapi", "infrahub-sync-djangorestapi"),
        ("../genericrestapi", "infrahub-sync-genericrestapi"),
    ]
    assert not check_sync_versions(source.declaration, provided.sync_version)
    assert not source_module_findings(source.installed_paths, provided)
