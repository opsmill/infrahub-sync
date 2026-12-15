"""A run failure is classified with the declaration of the adapter version that the run loaded (spec 031, T063).

The request error modules of NetBox (`pynetbox.`) and Nautobot (`pynautobot.`) are in their adapter
files only: their declarations left the Sync package (T063, T064). A refused request of the vendor
client of a run that loaded the adapter file is still a refused token or a missing permission.

The declaration of the active version of an installed destination adapter classifies a failed write
too, and the read of the destination of a failed run gives no destination when the store cannot
answer (spec 036).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

pytest.importorskip("prefect")

from infrahub_sync.adapter_files.libraries import PURE_PLATFORM, PURE_PYTHON_TAG
from infrahub_sync.configuration import SyncConfigurationParseError
from infrahub_sync.plan.errors import PlanArtifactError
from infrahub_sync.product_store import ProductRun, ProductStoreProviderError
from infrahub_sync.product_store.run_adapter_uses import DESTINATION_ROLE, SOURCE_ROLE
from infrahub_sync.product_store.store import local_product_projection
from infrahub_sync.service import flow as service_flow
from infrahub_sync.service.failure_cause import failure_class
from tests.declaration_sources import ADAPTER_PROJECTS
from tests.helpers.installed_destination import PEERINGMANAGER, destination_declaration, install_peeringmanager
from tests.service.failure_cases import _apply_failed, _nautobot_status, _netbox_status

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from infrahub_sync.product_store import ProductProjection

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

    def read_run_adapter_use(self, run_id: str, role: str = SOURCE_ROLE) -> object | None:
        del run_id
        if role != SOURCE_ROLE:
            return None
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


# --- The destination adapter (spec 036) ---------------------------------------------------------


class _WriteRefusedError(PlanArtifactError):
    """An exception that a destination adapter raises from the refused request of its vendor client."""

    next_action = "Correct the destination, then plan again."


def _refused_write() -> Exception:
    """A failed write: the adapter's own exception, raised from a 422 `RequestError` of pynetbox."""
    refused = _WriteRefusedError("the destination refused the write")
    refused.__cause__ = _netbox_status(422, "refused")
    return _apply_failed(refused, "the destination refused the write")


@pytest.fixture(name="destination_projection")
def _destination_projection(tmp_path: Path) -> ProductProjection:
    """A store whose active version of `peeringmanager` declares the request errors of pynetbox."""
    projection = local_product_projection(tmp_path.resolve())
    declaration = destination_declaration()
    declaration["request_error_modules"] = ["pynetbox."]
    install_peeringmanager(projection, declaration)
    return projection


def test_a_refused_write_is_classified_with_the_request_errors_of_the_destination_adapter(
    destination_projection: ProductProjection,
) -> None:
    declarations = service_flow._failure_declarations(destination_projection, "run-to-peering", PEERINGMANAGER)

    assert PEERINGMANAGER in declarations.names()
    assert failure_class(_refused_write(), declarations=declarations) == "destination_rejected_write"


def test_without_the_destination_adapter_the_refused_write_has_no_status(
    destination_projection: ProductProjection,
) -> None:
    declarations = service_flow._failure_declarations(destination_projection, "run-to-peering")

    assert declarations is service_flow._DECLARATIONS
    assert failure_class(_refused_write(), declarations=declarations) == "internal_error"


def test_a_refused_write_is_classified_with_the_destination_version_that_the_run_recorded(tmp_path: Path) -> None:
    """After a newer install, the failure of an apply is classified with the version that the plan recorded.

    Spec 036 T029 with spec 031 T281: an apply loads the destination version that its plan recorded
    with the role `destination`, so its failure is classified with the request errors of that version
    and not with those of the active one.
    """
    projection = local_product_projection(tmp_path.resolve())
    recorded = destination_declaration()
    recorded["request_error_modules"] = ["pynetbox."]
    installed = install_peeringmanager(projection, recorded).version
    assert installed is not None
    projection.create_run(
        ProductRun(
            run_id="run-to-peering",
            operation="apply",
            configuration_reference="sha256:configuration",
            actor="owner",
            started_at=datetime(2026, 12, 8, 9, 0, tzinfo=UTC),
            phase="accepted",
        )
    )
    projection.record_run_adapter_use(
        "run-to-peering",
        adapter_name=PEERINGMANAGER,
        adapter_version=installed.adapter_version,
        sha256_hex=installed.sha256,
        role=DESTINATION_ROLE,
    )
    newer = destination_declaration()
    newer.update(version="9.0.0", request_error_modules=[])
    install_peeringmanager(projection, newer)

    declarations = service_flow._failure_declarations(projection, "run-to-peering", PEERINGMANAGER)

    assert failure_class(_refused_write(), declarations=declarations) == "destination_rejected_write"


class _RecordedSourceAndDestination(_Projection):
    """The adapter version that the run recorded for `netbox`, and an active version of `peeringmanager`.

    `destination` is the stored document of the destination version, or the error that the read of
    its active version raises.
    """

    def __init__(self, destination: object) -> None:
        super().__init__("netbox", recorded=True)
        self._destination = destination

    def read_active_version(self, adapter_name: str) -> object:
        if isinstance(self._destination, Exception):
            raise self._destination
        return SimpleNamespace(adapter_name=adapter_name, adapter_version="2.0.0")

    def read_adapter_version(self, adapter_name: str, adapter_version: str) -> object:
        if adapter_name == PEERINGMANAGER:
            return SimpleNamespace(declaration=self._destination)
        return super().read_adapter_version(adapter_name, adapter_version)


@pytest.mark.parametrize(
    "destination",
    [
        pytest.param("not a mapping", id="document-not-a-mapping"),
        pytest.param({"format_version": 1}, id="document-not-a-declaration"),
        pytest.param(RuntimeError("the active version of an adapter has no row"), id="missing-row"),
        pytest.param(ProductStoreProviderError(sqlstate="08006"), id="provider-error"),
        pytest.param(sqlite3.OperationalError("database is locked"), id="local-store-error"),
    ],
)
def test_an_unreadable_destination_keeps_the_declaration_of_the_source(destination: object) -> None:
    declarations = service_flow._failure_declarations(
        cast("Any", _RecordedSourceAndDestination(destination)), "run-to-peering", PEERINGMANAGER
    )

    assert "netbox" in declarations.names()
    assert PEERINGMANAGER not in declarations.names()
    assert failure_class(_netbox_status(401, "refused"), declarations=declarations) == "token_rejected"


class _FailingLookup:
    """A store whose read of a configuration version raises `error`."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    def lookup_configuration_version(self, config_id: str, registry_version: int) -> object:
        del config_id, registry_version
        raise self._error


_FAILED_RUN = SimpleNamespace(config_id="cfg_" + "a" * 32, registry_version=1)


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(ProductStoreProviderError(sqlstate="08006"), id="provider-error"),
        pytest.param(sqlite3.OperationalError("database is locked"), id="local-store-error"),
        pytest.param(LookupError("no version"), id="lookup-error"),
        pytest.param(SyncConfigurationParseError("not a sync configuration"), id="not-a-configuration"),
    ],
)
def test_a_failed_read_of_the_destination_gives_no_destination(error: Exception) -> None:
    projection = cast("Any", _FailingLookup(error))

    assert service_flow._failure_destination(projection, cast("Any", _FAILED_RUN)) is None


def test_a_defect_in_the_read_of_the_destination_is_not_hidden() -> None:
    projection = cast("Any", _FailingLookup(TypeError("a defect")))

    with pytest.raises(TypeError, match="a defect"):
        service_flow._failure_destination(projection, cast("Any", _FAILED_RUN))
