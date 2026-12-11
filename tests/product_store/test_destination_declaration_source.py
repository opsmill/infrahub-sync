"""The declaration of an installed destination adapter at registration (spec 036, T008, FR-010, FR-011, SC-003).

Registration and the configuration check read the declaration of the active version of the
destination adapter, as they do for the source adapter. A destination with no active version is
`missing-adapter`. The registration records the validation with the source version only: rows for
the destination version wait for spec 031 T278 (research R3). No module of an adapter is imported.

The source is the test adapter `sample`, installed; the destination is `peeringmanager`. The tests
keep the rules of a deployment (`registered_declarations_only`), so no declaration comes from the
copies of the adapter projects that `tests/conftest.py` otherwise adds.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync.configuration import schema_validation
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.configuration.schema_validation import DestinationSchemaOptions
from infrahub_sync.product_store import RunAdapterUse
from infrahub_sync.product_store import configs as configs_service
from infrahub_sync.product_store.adapter_versions import ValidatedAdapter, declarations_of_configuration
from infrahub_sync.product_store.store import local_product_projection
from tests.helpers.installed_destination import (
    PEERINGMANAGER,
    PEERINGMANAGER_MODULE,
    destination_declaration,
    install_peeringmanager,
    source_only_declaration,
)
from tests.product_store.sample_adapters import (
    ADMIN,
    SAMPLE,
    SAMPLE_SOURCE,
    install_sample,
    install_samples,
    new_sample_version,
    sample_configuration_data,
    sample_stored_source,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from infrahub_sync.adapter_files.declaration import AdapterDeclaration
    from infrahub_sync.product_store import ActiveVersion, AdapterVersion, ProductProjection

pytestmark = pytest.mark.registered_declarations_only

# The module of the adapter project, the in-memory test destination and the test source adapter.
_ADAPTER_MODULES = (PEERINGMANAGER_MODULE, "tests.helpers.external_destination", "infrahub_sync_sample")


def _adapter_modules() -> set[str]:
    return {name for name in sys.modules if any(name == top or name.startswith(f"{top}.") for top in _ADAPTER_MODULES)}


@pytest.fixture
def projection(tmp_path: Path) -> Iterator[ProductProjection]:
    """A local store with the test source adapter installed; each case adds what it needs of `peeringmanager`."""
    before = _adapter_modules()
    store = local_product_projection(tmp_path.resolve())
    install_samples(store, "1.1.0")
    yield store
    # FR-011: neither the registration nor the check imported the code of an adapter.
    assert _adapter_modules() == before


def _sync_configuration(**destination_settings: Any) -> dict[str, Any]:  # noqa: ANN401
    data = sample_configuration_data("to-peering-manager")
    data["configuration"]["destination"] = {
        "name": PEERINGMANAGER,
        "settings": {"url": "https://peering-manager.example", "auth_method": "none", **destination_settings},
    }
    return data


def _refusal(projection: ProductProjection, data: dict[str, Any]) -> list[tuple[str, str]]:
    with pytest.raises(configs_service.ConfigsValidationError) as refused:
        configs_service.register(sync_configuration=data, projection=projection)
    return [(finding.code, finding.location) for finding in refused.value.findings if finding.severity == "error"]


def test_a_destination_that_declares_the_role_registers_without_an_error_finding(
    projection: ProductProjection,
) -> None:
    install_peeringmanager(projection)

    registered = configs_service.register(sync_configuration=_sync_configuration(), projection=projection)
    check = configs_service.check_configuration(
        sync_configuration=_sync_configuration(), projection=projection, destination_schema=DestinationSchemaOptions()
    )

    assert [finding for finding in check.findings if finding.severity == "error"] == []
    # The destination declares the schema read; this process holds no schema read for it.
    assert check.destination_read == configs_service.DESTINATION_READ_NOT_READ
    assert [(ref.name, ref.version) for ref in registered.version.validated_with] == [(SAMPLE, "1.1.0")]


def test_the_declarations_of_a_sync_configuration_validate_with_the_source_version_only(
    projection: ProductProjection,
) -> None:
    install_peeringmanager(projection)

    declarations = projection.new_configuration_declarations(SAMPLE, destination_name=PEERINGMANAGER)

    destination = declarations.get(PEERINGMANAGER)
    assert destination is not None
    assert "destination" in destination.roles
    assert declarations.validated == ValidatedAdapter(SAMPLE, "1.1.0")


class _RunThatLoaded:
    """The registry of ``projection``, with a run that recorded the source version 1.0.0 when it loaded it.

    With ``destination``, the run recorded that version of `peeringmanager` for its destination too
    (spec 031, T281); otherwise it recorded no destination version.
    """

    def __init__(self, projection: ProductProjection, destination: str | None = None) -> None:
        self._projection = projection
        self._destination = destination

    def read_adapter_version(self, adapter_name: str, adapter_version: str) -> AdapterVersion | None:
        return self._projection.read_adapter_version(adapter_name, adapter_version)

    def read_active_version(self, adapter_name: str) -> ActiveVersion | None:
        return self._projection.read_active_version(adapter_name)

    def read_run_adapter_use(self, run_id: str, role: str = "source") -> RunAdapterUse | None:
        if role == "destination":
            if self._destination is None:
                return None
            name, version = PEERINGMANAGER, self._destination
        else:
            name, version = SAMPLE, "1.0.0"
        return RunAdapterUse(
            run_id=run_id,
            role=role,
            adapter_name=name,
            adapter_version=version,
            sha256="0" * 64,
            recorded_at=datetime(2026, 12, 8, tzinfo=UTC),
        )


def test_a_run_reads_the_source_version_it_loaded_and_the_active_destination_version(
    projection: ProductProjection,
) -> None:
    install_samples(projection, "1.0.0", "1.1.0")
    install_peeringmanager(projection)

    declarations = declarations_of_configuration(
        _RunThatLoaded(projection), SAMPLE, destination_name=PEERINGMANAGER, run_id="run-1"
    )

    assert declarations.validated == ValidatedAdapter(SAMPLE, "1.0.0")
    destination = declarations.get(PEERINGMANAGER)
    assert destination is not None
    assert "destination" in destination.roles


def test_a_run_reads_the_destination_version_it_recorded_after_a_newer_install(
    projection: ProductProjection,
) -> None:
    """Spec 036 with spec 031 T281: a run records its destination version, and reads its declaration."""
    install_samples(projection, "1.0.0", "1.1.0")
    install_peeringmanager(projection)
    newer = destination_declaration()
    newer.update(version="3.0.0", allowed_settings=["url", "token", "username", "password", "auth_method"])
    install_peeringmanager(projection, newer)

    declarations = declarations_of_configuration(
        _RunThatLoaded(projection, destination="2.0.0"), SAMPLE, destination_name=PEERINGMANAGER, run_id="run-1"
    )
    before_the_run = declarations_of_configuration(projection, SAMPLE, destination_name=PEERINGMANAGER)

    destination = declarations.get(PEERINGMANAGER)
    assert destination is not None
    assert "verify_ssl" in destination.allowed_settings
    active = before_the_run.get(PEERINGMANAGER)
    assert active is not None
    assert "verify_ssl" not in active.allowed_settings


def test_a_destination_with_no_active_version_is_a_missing_adapter(projection: ProductProjection) -> None:
    assert _refusal(projection, _sync_configuration()) == [("missing-adapter", "/configuration/destination")]


def test_a_destination_whose_declaration_has_the_source_role_only_is_refused_for_the_role(
    projection: ProductProjection,
) -> None:
    install_peeringmanager(projection, source_only_declaration())

    assert _refusal(projection, _sync_configuration()) == [("adapter-role-mismatch", "/configuration/destination")]


def test_a_requested_delete_is_an_unsupported_destination_write(
    projection: ProductProjection, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Under the supported live-sync profile no configuration requests `delete` (SKIP_UNMATCHED_DST is
    # invariant, SYNC-78), so the requested operations are replaced to state it.
    monkeypatch.setattr(
        schema_validation,
        "requested_destination_write_operations",
        lambda _flags: frozenset({"create", "update", "delete"}),
    )
    install_peeringmanager(projection)

    check = configs_service.check_configuration(
        sync_configuration=_sync_configuration(), projection=projection, destination_schema=DestinationSchemaOptions()
    )

    assert [(finding.code, finding.location) for finding in check.findings if finding.severity == "error"] == [
        ("unsupported-destination-write", "/configuration/destination")
    ]
    (unsupported,) = (finding for finding in check.findings if finding.code == "unsupported-destination-write")
    assert unsupported.message.endswith(": delete")


def _newer_peeringmanager_without_verify_ssl(projection: ProductProjection) -> None:
    newer = destination_declaration()
    newer.update(version="3.0.0", allowed_settings=["url", "token", "username", "password", "auth_method"])
    install_peeringmanager(projection, newer)


def test_the_source_validation_of_a_stored_version_leaves_out_the_installed_destination_block(
    projection: ProductProjection,
) -> None:
    """The destination block of an installed destination adapter is validated with its own version (T281).

    The stored version registered with `peeringmanager` 2.0.0, which allows `verify_ssl`; 3.0.0 does not.
    The validation with the newer source version 1.2.0 names no finding of the destination block, so a
    destination problem is not reported as a problem of the source adapter.
    """
    install_peeringmanager(projection)
    registered = configs_service.register(
        sync_configuration=_sync_configuration(verify_ssl=False), projection=projection
    )
    _newer_peeringmanager_without_verify_ssl(projection)
    install_sample(projection, "1.1.0", as_version="1.2.0")

    validation = projection.validate_version_for_adapter(
        registered.version.config_id, registered.version.registry_version, declarations=PACKAGED_DECLARATIONS
    )

    assert validation is not None
    assert [(finding.code, finding.location) for finding in validation.findings] == []
    stored = projection.lookup_configuration_version(registered.version.config_id, 1).value
    assert stored is not None
    assert (SAMPLE, "1.2.0") in [(ref.name, ref.version) for ref in stored.validated_with]


def test_the_source_validation_of_a_stored_version_keeps_the_infrahub_destination_block(
    projection: ProductProjection,
) -> None:
    """An Infrahub destination has no destination adapter version, so the source validation judges its block.

    Both the install of a newer source version and the later validation of the stored version report
    the destination block that the declarations given to them refuse.
    """
    registered = configs_service.register(
        sync_configuration=sample_configuration_data("to-infrahub"), projection=projection
    )
    infrahub = PACKAGED_DECLARATIONS.get("infrahub")
    assert infrahub is not None
    # The destination block of the sync configuration sets `url`.
    narrowed = infrahub.model_copy(
        update={"allowed_settings": tuple(name for name in infrahub.allowed_settings if name != "url")}
    )

    class _Narrowed:
        def get(self, name: str) -> AdapterDeclaration | None:  # noqa: PLR6301 - the method of the protocol
            return narrowed if name == "infrahub" else PACKAGED_DECLARATIONS.get(name)

    installed = projection.install_adapter_version(
        new_sample_version("1.1.0", as_version="1.2.0"),
        stored_source=sample_stored_source("1.1.0", as_version="1.2.0"),
        actor=ADMIN,
        reason=None,
        source=SAMPLE_SOURCE,
        declarations=_Narrowed(),
    )
    validation = projection.validate_version_for_adapter(
        registered.version.config_id, registered.version.registry_version, declarations=_Narrowed()
    )

    assert [item.config_id for item in installed.configurations_not_valid] == [registered.version.config_id]
    assert validation is not None
    assert validation.errors
    assert {finding.location.split("/")[2] for finding in validation.errors} == {"destination"}
