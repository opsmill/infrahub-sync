"""F3, since spec 031: a sync configuration that sets ``source.adapter`` stays readable and is refused.

Earlier releases admitted an installed source adapter in ``source.adapter``. The field still
parses, so a configuration version stored by an earlier release stays readable (FR-024a), and it
is still part of the sync configuration identity. Validation refuses it at registration, and the loading
step refuses a stored version at run start. A filesystem specification is refused when the
sync configuration is parsed, as before.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync.configuration import (
    SyncConfiguration,
    SyncConfigurationParseError,
    parse_sync_configuration,
)
from tests.configuration.validation_configurations import credential_configuration_data
from tests.runtime_schema.override_refusals import (
    assert_registration_refuses_the_override,
    assert_run_start_refuses_the_override,
)

if TYPE_CHECKING:
    from pathlib import Path

INSTALLED_SOURCE_SPECS = (
    pytest.param("infrahub_sync.adapters.infrahub", id="dotted-module"),
    pytest.param("infrahub_sync.adapters.infrahub:InfrahubAdapter", id="dotted-module-and-class"),
    pytest.param("registered_entry_point_adapter", id="entry-point-name"),
)

FILESYSTEM_SOURCE_SPECS = (
    pytest.param("./examples/custom_adapter/custom_adapter_src/custom_adapter.py:MockdbAdapter", id="relative-file"),
    pytest.param("/opt/adapters/custom_adapter.py:MockdbAdapter", id="absolute-file"),
    pytest.param("adapters/custom.py", id="relative-directory"),
    pytest.param("custom_adapter.py", id="bare-python-file"),
    pytest.param("pkg.mod.custom_adapter.py", id="dotted-python-file"),
    pytest.param("~/adapters/custom", id="home-relative"),
    pytest.param("..\\adapters\\custom", id="windows-relative"),
    pytest.param("", id="empty"),
    pytest.param("pkg..mod", id="empty-segment"),
    pytest.param("pkg mod", id="space"),
)


def _content(*, source_adapter: str | None = None, destination_adapter: str | None = None) -> dict[str, Any]:
    content = copy.deepcopy(credential_configuration_data())
    if source_adapter is not None:
        content["configuration"]["source"]["adapter"] = source_adapter
    if destination_adapter is not None:
        content["configuration"]["destination"]["adapter"] = destination_adapter
    return content


@pytest.mark.parametrize("spec", INSTALLED_SOURCE_SPECS)
def test_an_installed_source_adapter_still_parses_and_is_refused_at_registration(spec: str) -> None:
    sync_configuration = parse_sync_configuration(_content(source_adapter=spec))

    assert sync_configuration.configuration.source.adapter == spec
    assert_registration_refuses_the_override(sync_configuration)


@pytest.mark.parametrize("spec", FILESYSTEM_SOURCE_SPECS)
def test_a_filesystem_source_adapter_is_refused(spec: str) -> None:
    with pytest.raises(
        SyncConfigurationParseError, match=r"/configuration/source/adapter: unsupported adapter specification"
    ):
        parse_sync_configuration(_content(source_adapter=spec))


@pytest.mark.parametrize("spec", INSTALLED_SOURCE_SPECS)
def test_the_destination_adapter_is_never_customizable(spec: str) -> None:
    with pytest.raises(
        SyncConfigurationParseError, match=r"/configuration/destination/adapter: unsupported declared field"
    ):
        parse_sync_configuration(_content(destination_adapter=spec))


def test_adapters_path_stays_refused() -> None:
    content = _content(source_adapter="infrahub_sync.adapters.infrahub")
    content["configuration"]["adapters_path"] = ["/opt/adapters"]

    with pytest.raises(SyncConfigurationParseError, match=r"/configuration/adapters_path: unsupported declared field"):
        parse_sync_configuration(content)


def test_a_declared_source_adapter_enters_configuration_identity() -> None:
    plain = parse_sync_configuration(_content())
    declared = parse_sync_configuration(_content(source_adapter="infrahub_sync.adapters.infrahub"))
    other = parse_sync_configuration(_content(source_adapter="infrahub_sync.adapters.infrahub:InfrahubAdapter"))

    assert declared.checksum() != plain.checksum()
    assert declared.checksum() != other.checksum()
    assert declared.declared_content()["configuration"]["source"]["adapter"] == "infrahub_sync.adapters.infrahub"


def test_a_configuration_without_a_source_adapter_keeps_its_exact_declared_content() -> None:
    # Admitting the field must not change the identity of every sync configuration that omits it.
    content = parse_sync_configuration(_content()).declared_content()

    assert "adapter" not in content["configuration"]["source"]
    assert "adapter" not in content["configuration"]["destination"]


# --- resolution of an admitted declaration ---------------------------------------------


class _FakeEntryPoint:
    def __init__(self, name: str, value: type) -> None:
        self.name = name
        self._value = value
        self.module = value.__module__

    def load(self) -> type:
        return self._value


class _FakeEntryPoints:
    def __init__(self, entry_point: _FakeEntryPoint) -> None:
        self._entry_point = entry_point

    def select(self, *, group: str, name: str) -> tuple[_FakeEntryPoint, ...]:
        if group == "infrahub_sync.adapters" and name == self._entry_point.name:
            return (self._entry_point,)
        return ()


@pytest.fixture(name="registered_entry_point")
def _registered_entry_point(monkeypatch: pytest.MonkeyPatch) -> type:
    """Publish one adapter under the plugin entry-point group, as an install would."""
    from infrahub_sync.adapters.infrahub import InfrahubAdapter

    monkeypatch.setattr(
        "infrahub_sync.plugin_loader.entry_points",
        lambda: _FakeEntryPoints(_FakeEntryPoint("registered_entry_point_adapter", InfrahubAdapter)),
    )
    return InfrahubAdapter


@pytest.mark.parametrize("spec", INSTALLED_SOURCE_SPECS)
def test_every_stored_declaration_is_refused_at_run_start_and_resolves_nothing(
    spec: str, registered_entry_point: type, tmp_path: Path
) -> None:
    """An entry point with the declared name is published, and the run still loads nothing."""
    del registered_entry_point
    sync_configuration: SyncConfiguration = parse_sync_configuration(_content(source_adapter=spec))

    assert_run_start_refuses_the_override(sync_configuration, tmp_path)
