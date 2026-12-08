"""Declaration sources and adapter code for tests (spec 031).

A reader of adapter facts takes a ``DeclarationSource`` from its caller. A test that needs other
facts than the ones of the Sync package gives the reader an :class:`InMemoryDeclarationSource`.

A declaration is data and carries no code. The accessors and the check of an adapter are code that
Sync selects by the adapter name (``capabilities.ADAPTER_CODE``), so a test that needs another
accessor or another check replaces that code with :func:`use_adapter_code`.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from infrahub_sync.adapter_files.declaration import (
    DECLARATION_FILE_NAME,
    PackagedDeclaration,
    parse_declaration,
    parse_packaged_declaration,
)
from infrahub_sync.adapter_files.libraries import PURE_PLATFORM, PURE_PYTHON_TAG
from infrahub_sync.configuration import capabilities
from infrahub_sync.configuration.capabilities import (
    PACKAGED_DECLARATIONS,
    AdapterCode,
    PackagedDeclarationSource,
    get_adapter_capabilities,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    import pytest

    from infrahub_sync.adapter_files.declaration import AdapterDeclaration, AdapterFileDeclaration

_KEEP: Final = object()

_SYNC_PACKAGE: Final = PackagedDeclarationSource()
PACKAGED_CAPABILITIES: Final = {
    name: get_adapter_capabilities(name, declarations=_SYNC_PACKAGE) for name in _SYNC_PACKAGE.names()
}
"""The configuration facts of each packaged declaration, by adapter name, as validation reads them.

Read from the Sync package as it is: the Infrahub declaration only, without the declarations of
the adapter projects that `tests/conftest.py` adds to `PACKAGED_DECLARATIONS` for each test.
"""

ADAPTER_PROJECTS: Final = Path(__file__).parent / "fixtures" / "maintained_adapters"
PROJECT_ADAPTER_NAMES: Final = tuple(
    sorted(path.parent.name for path in ADAPTER_PROJECTS.glob(f"*/{DECLARATION_FILE_NAME}"))
)
"""The name of each maintained source adapter whose declaration the tests hold (spec 031).

The adapter projects are in `opsmill/infrahub-sync-adapters`. `tests/fixtures/maintained_adapters/` holds a
copy of the declaration of each one, and the module of the NetBox adapter, for the tests of Sync that use them
as example sources.
"""


def project_declaration(name: str) -> AdapterFileDeclaration:
    """The declaration of the maintained adapter `<name>`, as registration reads it.

    The declaration of a source adapter is in its project only (spec 031, T063 to T073).
    """
    document = json.loads((ADAPTER_PROJECTS / name / DECLARATION_FILE_NAME).read_bytes())
    document.setdefault("python_tag", PURE_PYTHON_TAG)
    document.setdefault("platform", PURE_PLATFORM)
    return parse_declaration(json.dumps(document).encode())


def reference_rest_declaration() -> PackagedDeclaration:
    """Load the declaration of the generic REST API adapter that the conversion tests use."""
    return parse_packaged_declaration((ADAPTER_PROJECTS / "genericrestapi.adapter.json").read_bytes())


def project_declarations() -> dict[str, AdapterFileDeclaration]:
    """The declaration of each maintained adapter of the tests, by adapter name."""
    return {name: project_declaration(name) for name in PROJECT_ADAPTER_NAMES}


def capabilities_with_projects() -> dict[str, Any]:
    """The configuration facts of the packaged declarations and of the maintained adapters, by adapter name."""
    projects = InMemoryDeclarationSource([*project_declarations().values(), reference_rest_declaration()])
    return {
        **PACKAGED_CAPABILITIES,
        **{name: get_adapter_capabilities(name, declarations=projects) for name in projects.names()},
    }


class InMemoryDeclarationSource:
    """A source that holds the declarations it was given."""

    def __init__(self, declarations: Iterable[AdapterDeclaration] = ()) -> None:
        self._declarations = {declaration.name: declaration for declaration in declarations}

    def get(self, name: str) -> AdapterDeclaration | None:
        """Return the declaration with exactly this name, or ``None``."""
        return self._declarations.get(name)

    def names(self) -> tuple[str, ...]:
        """Return the name of each declaration, sorted."""
        return tuple(sorted(self._declarations))


def packaged_declaration(name: str) -> AdapterDeclaration:
    """Return the declaration of a packaged adapter."""
    declaration = PACKAGED_DECLARATIONS.get(name)
    if declaration is None:
        msg = f"the Sync package has no declaration named {name!r}"
        raise LookupError(msg)
    return declaration


def packaged_with(*changed: AdapterDeclaration, without: Iterable[str] = ()) -> InMemoryDeclarationSource:
    """Return the packaged declarations, with each of ``changed`` in place of the one of its name.

    ``without`` names the packaged declarations to leave out.
    """
    left_out = set(without)
    by_name = {name: packaged_declaration(name) for name in PACKAGED_DECLARATIONS.names() if name not in left_out}
    by_name.update({declaration.name: declaration for declaration in changed})
    return InMemoryDeclarationSource(by_name.values())


def changed_declaration(name: str, /, **fields: object) -> AdapterDeclaration:
    """Return the packaged declaration ``name`` with ``fields`` replaced. The result is not validated again."""
    return packaged_declaration(name).model_copy(update=fields)


def use_adapter_code(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    *,
    destination_schema_accessor: object = _KEEP,
    destination_access_accessor: object = _KEEP,
    validator: object = _KEEP,
) -> None:
    """Replace, for one test, the code that Sync selects for the adapter ``name``.

    An argument that is not given keeps the code that the adapter has. ``None`` removes it.
    """
    table = dict(capabilities.ADAPTER_CODE)
    code = table.get(name, AdapterCode())
    given = {
        "destination_schema_accessor": destination_schema_accessor,
        "destination_access_accessor": destination_access_accessor,
        "validator": validator,
    }
    changed: dict[str, Any] = {key: value for key, value in given.items() if value is not _KEEP}
    table[name] = replace(code, **changed)
    monkeypatch.setattr(capabilities, "ADAPTER_CODE", table)
