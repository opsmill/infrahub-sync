"""Worker runtime construction from declared sync configurations."""

from __future__ import annotations

from infrahub_sync.configuration import SyncConfiguration
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS


def test_runtime_instance_resolves_declared_credentials_without_ambient_lookup(monkeypatch) -> None:
    """A registered sync configuration is executable from its declared identity alone."""
    from infrahub_sync.configuration.runtime import resolve_runtime_instance

    registered = "registered-canary"
    monkeypatch.setenv("NETBOX_TOKEN", "ambient-canary")
    sync_configuration = SyncConfiguration.model_validate(
        {
            "format_version": 1,
            "configuration": {
                "name": "registered",
                "source": {
                    "name": "netbox",
                    "credential": "token",
                    "settings": {"url": "https://netbox.example"},
                },
                "destination": {
                    "name": "infrahub",
                    "credential": "token",
                    "settings": {"url": "https://infrahub.example"},
                },
                "order": [],
                "schema_mapping": [],
                "diffsync_flags": [],
                "incremental": None,
            },
        }
    )

    # The Sync API releases the fields of the named credential for each block.
    released = {"source": {"token": registered}, "destination": {"token": registered}}
    instance = resolve_runtime_instance(
        sync_configuration, directory="/registered", released=released, declarations=PACKAGED_DECLARATIONS
    )
    assert instance.source.settings is not None
    assert instance.destination.settings is not None
    assert instance.source.settings["token"] == registered
    assert instance.destination.settings["token"] == registered


def test_null_adapter_settings_still_carry_the_registered_context(monkeypatch) -> None:
    """``settings: null`` is admitted, but must not reopen the ambient credential fallback."""
    from infrahub_sync.configuration.credentials import is_registered_context, select_runtime_credential
    from infrahub_sync.configuration.runtime import resolve_runtime_instance

    monkeypatch.setenv("NETBOX_ADDRESS", "https://ambient-netbox.example")
    monkeypatch.setenv("NETBOX_TOKEN", "ambient-canary")
    sync_configuration = SyncConfiguration.model_validate(
        {
            "format_version": 1,
            "configuration": {
                "name": "registered",
                "source": {"name": "netbox", "settings": None},
                "destination": {"name": "infrahub", "settings": None},
                "order": [],
                "schema_mapping": [],
                "diffsync_flags": [],
                "incremental": None,
            },
        }
    )

    instance = resolve_runtime_instance(sync_configuration, directory="/registered", declarations=PACKAGED_DECLARATIONS)
    for adapter in (instance.source, instance.destination):
        assert adapter.settings is not None
        assert is_registered_context(adapter.settings)
    assert instance.source.settings is not None
    assert select_runtime_credential(instance.source.settings, "url", ("NETBOX_ADDRESS",)) is None
    assert select_runtime_credential(instance.source.settings, "token", ("NETBOX_TOKEN",)) is None
