"""A destination adapter installed from Git, written by a test (spec 031, T280).

:func:`destination_adapter_file` writes a small adapter project below a directory of the test and
returns its adapter file, which :func:`tests.product_store.sample_adapters.install_adapter_file`
installs as a Git install records it. The project has one module with an adapter class and a model
base, and no library.

The declaration states the role ``source``: an adapter file of this Sync version accepts no other
role. Spec 036 step 1 lets a declaration state the role ``destination``. The loading step does not
read the roles. The validation of a configuration version with the destination adapter version
does: :func:`declare_destination_role` gives the stored declaration of the test adapter the role
``destination`` too, in place of spec 036 step 1.

The name is not the name of a maintained adapter (``tests.declaration_sources.PROJECT_ADAPTER_NAMES``),
so no declaration of the Sync package answers for it.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.product_store import adapter_versions
from tests.adapter_files.archives import project_adapter_file
from tests.conftest import SAMPLE_ADAPTER_PROJECTS

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from infrahub_sync.adapter_files.declaration import AdapterDeclaration

TARGET = "target"
"""The name of the test destination adapter."""
TARGET_MODULE = "infrahub_sync_target"
# The settings of the destination block of `tests.configuration.validation_packages.package_data`.
DESTINATION_SETTINGS = ("url", "branch")

_ADAPTER_MODULE = '''"""A destination adapter of a test, version {version}."""

from __future__ import annotations

from diffsync import Adapter, DiffSyncModel

from infrahub_sync import DiffSyncMixin, DiffSyncModelMixin

VERSION = "{version}"


class {prefix}Adapter(DiffSyncMixin, Adapter):
    """Stands for a destination adapter outside the Sync package."""

    type = "{prefix}"


class {prefix}Model(DiffSyncModelMixin, DiffSyncModel):
    """The model base of the destination adapter."""
'''


def destination_adapter_file(
    root: Path,
    *,
    name: str = TARGET,
    version: str = "1.0.0",
    module: str | None = None,
    allowed_settings: tuple[str, ...] = DESTINATION_SETTINGS,
) -> bytes:
    """Write the project of a destination adapter below ``root`` and return its adapter file.

    ``module`` is the name of its top-level package, ``infrahub_sync_<name>`` by default. Two
    projects with the same ``module`` stand for two adapters whose import paths clash.
    """
    package = module or f"infrahub_sync_{name}"
    prefix = name.title().replace("_", "")
    project = root / f"{name}-{version}"
    (project / package).mkdir(parents=True)
    declaration = json.loads((SAMPLE_ADAPTER_PROJECTS / "1.0.0" / "infrahub-sync-adapter.json").read_text())
    declaration.update(
        {
            "name": name,
            "version": version,
            "allowed_settings": list(allowed_settings),
            "entry": {"adapter": f"{package}.adapter:{prefix}Adapter", "model": f"{package}.adapter:{prefix}Model"},
        }
    )
    (project / "infrahub-sync-adapter.json").write_text(json.dumps(declaration, indent=2), encoding="utf-8")
    (project / package / "__init__.py").write_text(f'"""The test adapter {name}."""\n', encoding="utf-8")
    (project / package / "adapter.py").write_text(
        _ADAPTER_MODULE.format(version=version, prefix=prefix), encoding="utf-8"
    )
    return project_adapter_file(project)


def declare_destination_role(monkeypatch: pytest.MonkeyPatch, name: str = TARGET) -> None:
    """Read the stored declaration of the adapter ``name`` with the roles ``source`` and ``destination``.

    Every reader of a stored declaration goes through ``declaration_of_document``. The copy is not
    validated again, so it holds a role that an adapter file of this Sync version cannot state.
    """
    parse = adapter_versions.declaration_of_document

    def with_destination(document: object) -> object:
        declaration = parse(document)  # ty: ignore[invalid-argument-type] - the stored document
        if declaration.name != name:
            return declaration
        return declaration.model_copy(update={"roles": ("source", "destination")})

    monkeypatch.setattr(adapter_versions, "declaration_of_document", with_destination)


class RegistrationDeclarations:
    """The declarations that register a configuration whose destination is the test adapter.

    Registration reads no installed destination declaration until spec 036 step 3. The test
    registers with a copy of the Infrahub declaration under the name of the test adapter; the run
    reads and validates with the installed declaration.
    """

    def get(self, name: str) -> AdapterDeclaration | None:  # noqa: PLR6301 - the method of the protocol
        """Return the copy for the test adapter, and the declaration of the Sync package otherwise."""
        if name == TARGET:
            infrahub = PACKAGED_DECLARATIONS.get("infrahub")
            assert infrahub is not None
            return infrahub.model_copy(update={"name": TARGET})
        return PACKAGED_DECLARATIONS.get(name)
