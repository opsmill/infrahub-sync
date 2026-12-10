"""What Sync does with a sync configuration that sets ``source.adapter`` (spec 031, FR-024 and FR-024a).

Before spec 031, a registered run resolved such a source from installed code: a dotted module
of an installed distribution, or an entry point. A run now loads the registered adapter file of
its configuration, so both routes are closed in two places:

- validation gives the finding ``adapter-override-not-supported``, which refuses a registration;
- a stored version that sets the field is refused when its run starts, before any store read,
  any import and any request for a credential.

Not a test module: the tests of the former installed-source route call these checks.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, cast

import pytest

from infrahub_sync.adapter_files.loading import AdapterLoadError, AdapterLoadSettings, load_registered_adapter
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.configuration.validation import collect_findings

if TYPE_CHECKING:
    from pathlib import Path

    from infrahub_sync.adapter_files.loading import AdapterLoadStore
    from infrahub_sync.configuration import SyncConfiguration

OVERRIDE_CODE = "adapter-override-not-supported"
OVERRIDE_LOCATION = "/configuration/source/adapter"


class _NoStore:
    """A store that fails the test when the loading step reads or writes it."""

    def __getattr__(self, name: str) -> object:
        msg = f"the refusal of source.adapter read the store ({name})"
        raise AssertionError(msg)


def assert_registration_refuses_the_override(sync_configuration: SyncConfiguration) -> None:
    """Check that validation gives the error finding that names ``source.adapter``."""
    findings = collect_findings(sync_configuration, (), declarations=PACKAGED_DECLARATIONS)
    refused = [finding for finding in findings if finding.code == OVERRIDE_CODE]

    assert [(finding.severity, finding.location) for finding in refused] == [("error", OVERRIDE_LOCATION)]


def assert_run_start_refuses_the_override(sync_configuration: SyncConfiguration, scratch: Path) -> None:
    """Check that the loading step of a run refuses the stored version and loads nothing.

    The step reads no store, changes no entry of the import path and imports no module.
    """
    path_before = list(sys.path)
    modules_before = set(sys.modules)

    with pytest.raises(AdapterLoadError) as refused:
        load_registered_adapter(
            cast("AdapterLoadStore", _NoStore()),
            run_id="run-source-adapter-override",
            config_id="cfg-source-adapter-override",
            registry_version=1,
            sync_configuration=sync_configuration,
            scratch=scratch,
            settings=AdapterLoadSettings(),
        )

    assert refused.value.code == OVERRIDE_CODE
    assert refused.value.adapter_name == sync_configuration.configuration.source.name
    assert sys.path == path_before
    assert set(sys.modules) == modules_before
    assert list(scratch.iterdir()) == []
