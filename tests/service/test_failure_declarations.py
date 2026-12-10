"""A run failure is classified with the declaration of the adapter version that the run loaded (spec 031, T063).

The request error modules of NetBox (`pynetbox.`) and Nautobot (`pynautobot.`) are in their adapter
files only: their declarations left the Sync package (T063, T064). A refused request of the vendor
client of a run that loaded the adapter file is still a refused token or a missing permission.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

pytest.importorskip("prefect")

from infrahub_sync.adapter_files.libraries import PURE_PLATFORM, PURE_PYTHON_TAG
from infrahub_sync.service import flow as service_flow
from infrahub_sync.service.failure_cause import failure_class
from tests.declaration_sources import ADAPTER_PROJECTS
from tests.service.failure_cases import _nautobot_status, _netbox_status

if TYPE_CHECKING:
    from collections.abc import Callable

# The declarations of the Sync package as it is, without the declarations of the adapter projects
# that `project_declarations_for_examples` in tests/conftest.py gives the other tests.
pytestmark = pytest.mark.registered_declarations_only

REFUSED_REQUESTS: dict[str, Callable[[int, str], Exception]] = {
    "netbox": _netbox_status,
    "nautobot": _nautobot_status,
}
"""The refused request of the vendor client of each moved adapter."""


def _stored_declaration(name: str) -> dict[str, Any]:
    """The declaration of a project as a registered row holds it: with the tag and the platform of its file."""
    document = json.loads((ADAPTER_PROJECTS / name / "infrahub-sync-adapter.json").read_text())
    document.update(python_tag=PURE_PYTHON_TAG, platform=PURE_PLATFORM)
    return document


class _Projection:
    """The two reads of `_failure_declarations`: the adapter version that the run recorded, and its row."""

    def __init__(self, name: str, *, recorded: bool, declaration: object | None = None) -> None:
        self._name = name
        self._recorded = recorded
        self._declaration = declaration if declaration is not None else _stored_declaration(name)

    def read_run_adapter_use(self, run_id: str) -> object | None:
        del run_id
        return SimpleNamespace(adapter_name=self._name, adapter_version="1.0.0") if self._recorded else None

    def read_adapter_version(self, adapter_name: str, adapter_version: str) -> object:
        del adapter_name, adapter_version
        return SimpleNamespace(declaration=self._declaration)


def _declarations(projection: _Projection) -> Any:  # noqa: ANN401 - the declaration source of the flow
    return service_flow._failure_declarations(cast("Any", projection), "run-moved-adapter")


@pytest.mark.parametrize("name", sorted(REFUSED_REQUESTS))
@pytest.mark.parametrize(("status", "expected"), [(401, "token_rejected"), (403, "permission_missing")])
def test_a_refused_vendor_client_request_of_a_run_that_loaded_the_adapter_file_keeps_its_cause(
    name: str, status: int, expected: str
) -> None:
    declarations = _declarations(_Projection(name, recorded=True))

    assert name in declarations.names()
    assert failure_class(REFUSED_REQUESTS[name](status, "refused"), declarations=declarations) == expected


@pytest.mark.parametrize("name", sorted(REFUSED_REQUESTS))
def test_the_sync_configuration_alone_does_not_know_the_request_errors_of_the_vendor_client(name: str) -> None:
    declarations = _declarations(_Projection(name, recorded=False))

    assert declarations is service_flow._DECLARATIONS
    assert name not in declarations.names()
    assert failure_class(REFUSED_REQUESTS[name](401, "refused"), declarations=declarations) != "token_rejected"


def test_a_stored_declaration_that_cannot_be_read_gives_the_declarations_of_the_sync_configuration() -> None:
    declarations = _declarations(_Projection("netbox", recorded=True, declaration={"format_version": 1}))

    assert declarations is service_flow._DECLARATIONS
