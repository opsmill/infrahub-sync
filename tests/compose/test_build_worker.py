"""The build worker receives the build network and the sync worker does not (spec 031, T209)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.compose.conftest import COMPOSE_FILE, compose

DEVELOPMENT_FILE = COMPOSE_FILE.parent / "development" / "docker-compose.yml"
BUILD_SETTINGS = (
    "INFRAHUB_SYNC_BUILD_INDEX_URL",
    "INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS",
    "INFRAHUB_SYNC_BUILD_NETRC_FILE",
)
PROXY_SETTINGS = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy")
CA_TARGET = "/etc/infrahub-sync/ca"


@pytest.mark.parametrize("compose_file", [COMPOSE_FILE, DEVELOPMENT_FILE], ids=["operator", "development"])
def test_only_the_build_worker_gets_the_build_network(
    compose_version: str, contract_environment: dict[str, str], compose_file: Path
) -> None:
    """Both resolved stacks route builds to the build pool and isolate its index credentials."""
    del compose_version
    environment = {
        **contract_environment,
        "INFRAHUB_SYNC_BUILD_INDEX_URL": "https://mirror.example.test/simple/",
        "INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS": "https://extra.example.test/simple/",
        "HTTPS_PROXY": "http://proxy.example.test:8080",
        "HTTP_PROXY": "http://proxy.example.test:8081",
        "NO_PROXY": "sync-api,object-store,prefect-server",
    }
    arguments = (
        ["--profile", "sync", "config", "--format", "json"]
        if compose_file == DEVELOPMENT_FILE
        else ["config", "--format", "json"]
    )
    result = compose(arguments, files=(compose_file,), environment=environment, inherit_environment=False)
    assert result.returncode == 0, result.stderr
    model: dict[str, Any] = json.loads(result.unredacted())
    services = model["services"]
    build = services["sync-build-worker"]
    sync = services["sync-worker"]

    assert build["command"][-4:] == ["--pool", "infrahub-sync-build", "--role", "build"]
    assert services["sync-api"]["environment"]["INFRAHUB_SYNC_BUILD_WORK_POOL"] == "infrahub-sync-build"
    assert set(build["environment"]) >= set(BUILD_SETTINGS)
    assert build["environment"]["INFRAHUB_SYNC_BUILD_INDEX_URL"] == environment["INFRAHUB_SYNC_BUILD_INDEX_URL"]
    assert (
        build["environment"]["INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS"]
        == environment["INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS"]
    )
    assert build["environment"]["INFRAHUB_SYNC_BUILD_NETRC_FILE"] == "/run/secrets/build-netrc"
    for name in ("sync-api", "sync-worker"):
        assert not set(BUILD_SETTINGS) & set(services[name]["environment"])
        assert not services[name].get("secrets")
    assert build["secrets"] == [{"source": "build-netrc", "target": "build-netrc"}]
    assert set(model["secrets"]) == {"build-netrc"}
    assert build["environment"]["INFRAHUB_SYNC_WORKER_TOKEN"] == sync["environment"]["INFRAHUB_SYNC_WORKER_TOKEN"]
    for worker in (sync, build):
        assert all(name in worker["environment"] for name in PROXY_SETTINGS)
        for name in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY"):
            assert worker["environment"][name.lower()] == worker["environment"][name] == environment[name]
        assert any(mount["target"] == CA_TARGET and mount["read_only"] for mount in worker["volumes"])
