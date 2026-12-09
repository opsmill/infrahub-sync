"""The names of the maintained adapters after the removal of the signature (spec 031, T145; decision F).

The Sync package no longer holds a list of signing keys. The list of maintained adapters that it holds
since spec 031, T272 (``maintained_adapters.json``) names versions to install, not reserved names. The
conversion of a v2 configuration keeps the names of the adapters that v2 bundled.
"""

from __future__ import annotations

from pathlib import Path

import infrahub_sync
from infrahub_sync.configuration import conversion
from tests.declaration_sources import PROJECT_ADAPTER_NAMES

_PACKAGE = Path(infrahub_sync.__file__).parent


def test_the_sync_package_holds_no_signing_key() -> None:
    """The list of maintained adapters of spec 031 (T272) is tested in `test_maintained_adapters_list.py`."""
    assert not (_PACKAGE / "adapter_signing_keys.json").exists()
    assert not (_PACKAGE / "adapter_files" / "signature.py").exists()
    assert not (_PACKAGE / "adapters" / "declarations").exists()


def test_the_conversion_knows_each_adapter_that_v2_bundled() -> None:
    """Each adapter that v2 bundled is a maintained adapter of `opsmill/infrahub-sync-adapters`.

    The generic REST API adapter left the Sync package (T282). The Infrahub adapter is part of Sync,
    and v2 did not bundle it as a source.
    """
    assert frozenset({*PROJECT_ADAPTER_NAMES, "genericrestapi"}) == conversion._V2_BUNDLED_ADAPTERS
    assert "infrahub" not in conversion._V2_BUNDLED_ADAPTERS
    assert (_PACKAGE / "adapters" / "infrahub.adapter.json").is_file()
    assert not (_PACKAGE / "adapters" / "genericrestapi.adapter.json").exists()
    assert not (_PACKAGE / "adapters" / "genericrestapi.py").exists()
