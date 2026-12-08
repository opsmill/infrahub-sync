"""Install a version of the test destination adapter `peeringmanager` in a product store (spec 036).

The row of an adapter version holds the declaration of its project and the checksum of its stored
source; no code of the adapter is read or imported. :func:`install_peeringmanager` writes such a row
from a declaration document and makes it the active version, as an install by an administrator does::

    install_peeringmanager(projection)  # the declaration that states the role `destination`
    install_peeringmanager(projection, source_only_declaration())  # the declaration of the project today

The destination declaration is `tests/fixtures/declarations/peeringmanager-destination.json`; the
declaration with the role `source` only is the copy of the project in
`tests/fixtures/maintained_adapters/peeringmanager/`.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from infrahub_sync.adapter_files.declaration import parse_declaration
from infrahub_sync.adapter_files.libraries import PURE_PLATFORM, PURE_PYTHON_TAG
from infrahub_sync.product_store import InstallSource, NewAdapterVersion
from infrahub_sync.product_store.adapter_sources_stored import pack_source

if TYPE_CHECKING:
    from infrahub_sync.adapter_files.declaration import AdapterFileDeclaration
    from infrahub_sync.product_store import AdapterAction, ProductProjection

PEERINGMANAGER = "peeringmanager"
# The top-level package of the adapter project. No test imports it: a check of `sys.modules` looks
# for this name to prove that nothing loaded the adapter.
PEERINGMANAGER_MODULE = "infrahub_sync_peeringmanager"
INSTALLED_BY = "acct_" + "b" * 32
_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
DESTINATION_DECLARATION = _FIXTURES / "declarations" / "peeringmanager-destination.json"
SOURCE_ONLY_DECLARATION = _FIXTURES / "maintained_adapters" / "peeringmanager" / "infrahub-sync-adapter.json"
_SOURCE = InstallSource(
    kind="adapter-source",
    details={
        "adapter_source": "opsmill",
        "address": "https://git.example.com/opsmill/infrahub-sync-adapters.git",
        "reference": "v2.0.0",
        "commit": "e" * 40,
    },
)
_LOCK = b'version = 1\nrequires-python = ">=3.10"\n'


def _read(path: Path) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    # A declaration that registration parses names the wheel tags; the fixtures leave them out.
    document.setdefault("python_tag", PURE_PYTHON_TAG)
    document.setdefault("platform", PURE_PLATFORM)
    return document


def destination_declaration() -> dict[str, Any]:
    """Return the declaration that states the role `destination`, `create` and `update`, and the schema read."""
    return _read(DESTINATION_DECLARATION)


def parsed_destination_declaration() -> AdapterFileDeclaration:
    """Return the destination declaration as registration parses it, for a test that gives declarations directly."""
    return parse_declaration(json.dumps(destination_declaration()).encode())


def source_only_declaration() -> dict[str, Any]:
    """Return the declaration of the project with the role `source` only, at another version."""
    document = _read(SOURCE_ONLY_DECLARATION)
    document["version"] = "1.0.0"
    return document


def install_peeringmanager(projection: ProductProjection, declaration: dict[str, Any] | None = None) -> AdapterAction:
    """Install a version of `peeringmanager` with ``declaration`` and make it active; no event is written."""
    document = destination_declaration() if declaration is None else declaration
    files = {
        "infrahub-sync-adapter.json": json.dumps(document, sort_keys=True, indent=2).encode(),
        "uv.lock": _LOCK,
    }
    stored = pack_source(files)
    new = NewAdapterVersion.model_validate(
        {
            "adapter_name": document["name"],
            "adapter_version": document["version"],
            "sha256": stored.sha256,
            "declaration": document,
            "sync_versions": document["sync_versions"],
            "libraries": '{"libraries":[]}',
            "origin": "api",
            "adapter_source_name": _SOURCE.details["adapter_source"],
            "adapter_source_address": _SOURCE.details["address"],
            "git_reference": _SOURCE.details["reference"],
            "directory": f"adapters/{PEERINGMANAGER}",
            "git_commit": _SOURCE.details["commit"],
            "lock_sha256": hashlib.sha256(_LOCK).hexdigest(),
        }
    )
    return projection.install_adapter_version(
        new, stored_source=stored, actor=INSTALLED_BY, reason="a test install", source=_SOURCE
    )
