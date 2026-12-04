"""The adapter imports `ipfabric` and builds its client.

Moved from the three IP Fabric tests of `tests/adapters/test_service_extra_sdk_imports.py` of the
repository root, which keeps its test of the `service` extra. The root skipped these three tests
unless the extra `ipfabric`, removed with the module of the Sync package (spec 031, T072), was
installed. This project installs `ipfabric`, so the tests always run, and the adapter module is
imported as it is. One test states another server version than the root test did; a comment there
gives the reason.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import os
import sys
from typing import TYPE_CHECKING
from unittest import mock

from infrahub_sync import SyncAdapter

if TYPE_CHECKING:
    import pytest

ADAPTER_MODULE = "infrahub_sync_ipfabricsync.adapter"


def test_ipfabric_adapter_imports_without_error_when_extra_installed() -> None:
    importlib.import_module(ADAPTER_MODULE)
    assert "ipfabric" in sys.modules


def test_ipfabric_adapter_constructs_client_without_live_call(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    module = importlib.import_module(ADAPTER_MODULE)

    from ipfabric.api import IPFabricAPI
    from ipfabric.auth import Setup
    from ipfabric.models.snapshots import Snapshots

    # `IPFClient` falls back to `find_dotenv(usecwd=True)` when no `env_file` is given, which
    # walks up from the working directory and can pick up an unrelated real `.env` (e.g. the
    # main checkout's, from a worktree). Point it at a file under `tmp_path` that doesn't
    # exist, and strip any `IPF_*` variables from the real environment, so this test never
    # reads or depends on real credentials.
    for name in list(os.environ):
        if name.startswith("IPF_"):
            monkeypatch.delenv(name, raising=False)

    adapter = SyncAdapter(
        name="ipfabricsync",
        settings={
            "base_url": "https://ipfabric.example",
            "auth": "test-token",
            "verify_ssl": False,
            "env_file": str(tmp_path / "unused.env"),
        },
    )
    # The root test stated the server version 8.0.1, the version of `ipfabric` that it was written
    # with. `IPFClient` reads the description of the API from the server when the server version is
    # not one that it has a description for (seen with `ipfabric` 8.2.0), which is a live call. So
    # this copy states the version of the installed client as the server version.
    release = importlib.metadata.version("ipfabric")
    api_version = "v" + ".".join(release.split(".")[:2])
    instance = module.IpfabricsyncAdapter.__new__(module.IpfabricsyncAdapter)
    with (
        mock.patch.object(Setup, "check_version", return_value=(api_version, release, api_version)),
        mock.patch.object(IPFabricAPI, "get_user", return_value=mock.MagicMock()),
        mock.patch.object(IPFabricAPI, "hostname", new_callable=mock.PropertyMock, return_value="mock-host"),
        mock.patch.object(Snapshots, "get_snapshots", return_value={}),
    ):
        client = instance._create_ipfabric_client(adapter)
    assert client.verify is False


def test_ipfabric_adapter_passes_verify_not_verify_ssl() -> None:
    """Verify ipfabric adapter passes verify not verify ssl."""
    module = importlib.import_module(ADAPTER_MODULE)

    adapter = SyncAdapter(
        name="ipfabricsync",
        settings={"base_url": "https://ipfabric.example", "auth": "test-token", "verify_ssl": False},
    )
    instance = module.IpfabricsyncAdapter.__new__(module.IpfabricsyncAdapter)
    with mock.patch.object(module, "IPFClient") as ipf_client:
        instance._create_ipfabric_client(adapter)
    _, kwargs = ipf_client.call_args
    assert kwargs["verify"] is False
    assert "verify_ssl" not in kwargs
