"""A stage of a run reads the settings of an installed destination adapter with its declaration (spec 036, FR-010).

`_declarations_of_run` gives the declarations that `resolve_runtime_instance` reads the destination
settings and credential fields with. A destination adapter that is not part of Sync gets the
declaration of its active version, as the source adapter does.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

pytest.importorskip("prefect")

from infrahub_sync.adapter_files.loading import AdapterLoadError
from infrahub_sync.product_store.store import local_product_projection
from infrahub_sync.service import flow as service_flow
from tests.helpers.installed_destination import PEERINGMANAGER, install_peeringmanager

if TYPE_CHECKING:
    from pathlib import Path

# The declarations of the Sync package as it is: without the declarations of the adapter projects that
# `project_declarations_for_examples` in tests/conftest.py gives the other tests.
pytestmark = pytest.mark.registered_declarations_only


def test_the_declarations_of_a_run_hold_the_active_version_of_an_installed_destination(tmp_path: Path) -> None:
    projection = local_product_projection(tmp_path.resolve())
    install_peeringmanager(projection)

    declarations = service_flow._declarations_of_run(projection, "infrahub", PEERINGMANAGER, "run-to-peering")

    declaration = declarations.get(PEERINGMANAGER)
    assert declaration is not None
    assert "destination" in declaration.roles


def test_the_declarations_of_a_run_hold_no_destination_that_has_no_active_version(tmp_path: Path) -> None:
    projection = local_product_projection(tmp_path.resolve())

    declarations = service_flow._declarations_of_run(projection, "infrahub", PEERINGMANAGER, "run-to-peering")

    assert declarations.get(PEERINGMANAGER) is None


class _UnreadableDestination:
    """A store whose active version of `peeringmanager` holds a document that is not a declaration."""

    @staticmethod
    def read_run_adapter_use(run_id: str, role: str = "source") -> None:
        """The run recorded no adapter version, for its source or its destination."""
        del run_id, role

    @staticmethod
    def read_active_version(adapter_name: str) -> object | None:
        if adapter_name != PEERINGMANAGER:
            return None
        return SimpleNamespace(adapter_name=PEERINGMANAGER, adapter_version="2.0.0")

    @staticmethod
    def read_adapter_version(adapter_name: str, adapter_version: str) -> object:
        del adapter_name, adapter_version
        return SimpleNamespace(declaration={"format_version": 1})


def test_an_unreadable_destination_declaration_is_refused_with_the_destination_adapter() -> None:
    projection = cast("Any", _UnreadableDestination())

    with pytest.raises(AdapterLoadError) as raised:
        service_flow._declarations_of_run(projection, "infrahub", PEERINGMANAGER, "run-to-peering")

    assert raised.value.code == "adapter-declaration-unreadable"
    assert (raised.value.adapter_name, raised.value.adapter_version) == (PEERINGMANAGER, "2.0.0")
    # The failure record of the run names the destination as the system that failed.
    assert raised.value.role == "destination"
