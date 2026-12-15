"""A destination adapter installed from Git, written by a test (spec 031, T280).

:func:`destination_adapter_file` writes a small adapter project below a directory of the test and
returns its adapter file, which :func:`tests.product_store.sample_adapters.install_adapter_file`
installs as a Git install records it. The project has one module with an adapter class and a model
base, and no library.

By default the declaration states the role ``source`` only, as these tests were written before
spec 036 step 1 let a declaration state the role ``destination``. The loading step does not read
the roles. The validation of a configuration version with the destination adapter version does:
:func:`declare_destination_role` gives the stored declaration of the test adapter the role
``destination`` too. With ``schema_read``, the declaration states the role ``destination`` itself,
with ``destination_schema_read``, and the adapter class reads its schema with the class method
``read_destination_schema`` (spec 036, FR-003): the method appends the branch it was given to the
file that the variable ``TARGET_SCHEMA_READ_LOG`` names, and fails with the reason that the variable
``TARGET_SCHEMA_READ_REASON`` holds, when it is set.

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
# The settings of the destination block of `tests.configuration.validation_configurations.configuration_data`.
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

SCHEMA_READ_LOG = "TARGET_SCHEMA_READ_LOG"
"""The variable that names the file where `read_destination_schema` appends each branch it was given."""
SCHEMA_READ_REASON = "TARGET_SCHEMA_READ_REASON"
"""The variable that holds the reason `read_destination_schema` fails with, when it is set."""

_SCHEMA_READ_METHOD = '''
    @classmethod
    def read_destination_schema(cls, sync_configuration: object, branch: str | None) -> dict[str, object]:
        """Record the branch and answer with an empty schema, or fail with the reason of the test."""
        import os
        from pathlib import Path

        from infrahub_sync.configuration.capabilities import DestinationSchemaReadError

        del sync_configuration
        log = os.environ.get("TARGET_SCHEMA_READ_LOG")
        if log:
            with Path(log).open("a", encoding="utf-8") as recorded:
                recorded.write(f"{branch!r}\\n")
        reason = os.environ.get("TARGET_SCHEMA_READ_REASON")
        if reason:
            raise DestinationSchemaReadError("the destination schema read failed", reason=reason)
        return {}
'''


def destination_adapter_file(  # noqa: PLR0913 - the project, its name and version, and what it declares
    root: Path,
    *,
    name: str = TARGET,
    version: str = "1.0.0",
    module: str | None = None,
    allowed_settings: tuple[str, ...] = DESTINATION_SETTINGS,
    schema_read: bool = False,
) -> bytes:
    """Write the project of a destination adapter below ``root`` and return its adapter file.

    ``module`` is the name of its top-level package, ``infrahub_sync_<name>`` by default. Two
    projects with the same ``module`` stand for two adapters whose import paths clash. With
    ``schema_read``, the declaration states the role ``destination`` and the class reads its schema.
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
    if schema_read:
        declaration.update(
            {
                "roles": ["source", "destination"],
                "destination_schema_read": True,
                "destination_write_operations": ["create", "update"],
            }
        )
    (project / "infrahub-sync-adapter.json").write_text(json.dumps(declaration, indent=2), encoding="utf-8")
    (project / package / "__init__.py").write_text(f'"""The test adapter {name}."""\n', encoding="utf-8")
    module_text = _ADAPTER_MODULE.format(version=version, prefix=prefix)
    if schema_read:
        # The method belongs to the adapter class, which the model base follows in the module.
        adapter_end = module_text.index(f"\n\nclass {prefix}Model")
        module_text = module_text[:adapter_end] + _SCHEMA_READ_METHOD.rstrip("\n") + "\n" + module_text[adapter_end:]
    (project / package / "adapter.py").write_text(module_text, encoding="utf-8")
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

    Registration validates the destination with the active version of an installed destination
    adapter when there is one (spec 036, FR-010), so a test that installs the adapter before it
    registers is validated with that version. These declarations give a copy of the Infrahub
    declaration under the name of the test adapter for the other names; the run reads and validates
    with the installed declaration.
    """

    def get(self, name: str) -> AdapterDeclaration | None:  # noqa: PLR6301 - the method of the protocol
        """Return the copy for the test adapter, and the declaration of the Sync package otherwise."""
        if name == TARGET:
            infrahub = PACKAGED_DECLARATIONS.get("infrahub")
            assert infrahub is not None
            return infrahub.model_copy(update={"name": TARGET})
        return PACKAGED_DECLARATIONS.get(name)
