"""`generate` finds the address and the token of Infrahub as the adapter of `diff` and `sync` does.

The environment variables take precedence over the settings of the configuration file. The tests
build real SDK clients that send no request, and check the values those clients would use.
"""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from infrahub_sdk import InfrahubClientSync
from typer.testing import CliRunner

from infrahub_sync import SyncAdapter, SyncConfig, cli
from infrahub_sync.adapters import infrahub as infrahub_adapter
from infrahub_sync.adapters.infrahub import InfrahubAdapter
from infrahub_sync.utils import get_infrahub_config

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    Generate = Callable[..., InfrahubClientSync]

FILE_URL = "http://file.test"
FILE = {"url": FILE_URL, "token": "file-token"}
NETBOX = {"name": "netbox", "settings": {"url": "http://netbox.test"}}
USER_AND_PASSWORD = {"INFRAHUB_USERNAME": "env-user", "INFRAHUB_PASSWORD": "env-password"}

# Settings of the file, environment variables, and the address that must be used.
ADDRESS_CASES = [
    pytest.param(FILE, {"INFRAHUB_ADDRESS": "http://env.test"}, "http://env.test", id="address-variable-over-file"),
    pytest.param(FILE, {"INFRAHUB_URL": "http://alias.test"}, "http://alias.test", id="url-variable-over-file"),
    pytest.param(
        FILE,
        {"INFRAHUB_ADDRESS": "http://env.test", "INFRAHUB_URL": "http://alias.test"},
        "http://env.test",
        id="address-variable-over-url-variable",
    ),
    pytest.param(FILE, {}, FILE_URL, id="file-without-variable"),
    pytest.param(FILE, {"INFRAHUB_ADDRESS": ""}, FILE_URL, id="empty-address-variable-uses-file"),
]

# Settings of the file, environment variables, and the token that must be used.
TOKEN_CASES = [
    pytest.param(FILE, {"INFRAHUB_API_TOKEN": "env-token"}, "env-token", id="token-variable-over-file"),
    pytest.param({"url": FILE_URL}, {"INFRAHUB_API_TOKEN": "env-token"}, "env-token", id="only-url-in-file"),
    pytest.param(FILE, {}, "file-token", id="file-without-variable"),
    pytest.param(FILE, {"INFRAHUB_API_TOKEN": ""}, "file-token", id="empty-token-variable-uses-file"),
    pytest.param(
        {"url": FILE_URL},
        {"INFRAHUB_API_TOKEN": "env-token", **USER_AND_PASSWORD},
        "env-token",
        id="token-variable-over-user-and-password",
    ),
]


@pytest.fixture(autouse=True)
def _no_infrahub_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every INFRAHUB_* variable: the SDK reads them too, without regard to case."""
    for name in list(os.environ):
        if name.upper().startswith("INFRAHUB_"):
            monkeypatch.delenv(name)


@pytest.fixture
def clients(monkeypatch: pytest.MonkeyPatch) -> list[InfrahubClientSync]:
    """The SDK clients that `generate` and the adapter build. They send no request."""
    built: list[InfrahubClientSync] = []

    def build(**kwargs: Any) -> InfrahubClientSync:  # noqa: ANN401
        client = InfrahubClientSync(**kwargs)
        monkeypatch.setattr(client, "get", lambda **_: None)
        monkeypatch.setattr(client, "schema", SimpleNamespace(all=lambda **_: {}))
        built.append(client)
        return client

    monkeypatch.setattr(cli, "InfrahubClientSync", build)
    monkeypatch.setattr(infrahub_adapter, "InfrahubClientSync", build)
    return built


@pytest.fixture
def generate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    clients: list[InfrahubClientSync],
) -> Generate:
    """Run `infrahub-sync generate` and return the SDK client that it built."""

    def run(
        destination: dict[str, Any],
        env: dict[str, str],
        *args: str,
        source: dict[str, Any] | None = None,
    ) -> InfrahubClientSync:
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        project = {"name": "demo", "source": source or NETBOX, "destination": destination, "schema_mapping": []}
        config_file = tmp_path / "config.yml"
        config_file.write_text(yaml.safe_dump(project))

        result = CliRunner().invoke(cli.app, ["generate", "--config-file", str(config_file), *args])

        assert result.exit_code == 0, f"{result.exception!r}\n{result.output}"
        assert len(clients) == 1
        return clients[0]

    return run


def _infrahub(settings: dict[str, Any] | None) -> dict[str, Any]:
    return {"name": "infrahub", "settings": settings}


def _build_adapter(settings: dict[str, Any]) -> InfrahubAdapter:
    adapter = SyncAdapter(name="infrahub", settings=settings)
    config = SyncConfig(name="demo", source=SyncAdapter(name="netbox"), destination=adapter, schema_mapping=[])
    return InfrahubAdapter(target="destination", adapter=adapter, config=config, branch="main")


@pytest.mark.parametrize(("settings", "env", "address"), ADDRESS_CASES)
def test_generate_uses_the_address_of_the_environment_first(
    generate: Generate,
    settings: dict[str, Any],
    env: dict[str, str],
    address: str,
) -> None:
    assert generate(_infrahub(settings), env).address == address


@pytest.mark.parametrize(("settings", "env", "address"), ADDRESS_CASES)
def test_the_adapter_uses_the_address_of_the_environment_first(
    monkeypatch: pytest.MonkeyPatch,
    clients: list[InfrahubClientSync],
    settings: dict[str, Any],
    env: dict[str, str],
    address: str,
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    _build_adapter(settings)

    assert [client.address for client in clients] == [address]


@pytest.mark.parametrize(
    ("settings", "env", "token"),
    [
        *TOKEN_CASES,
        pytest.param({"branch": "dev"}, {"INFRAHUB_API_TOKEN": "env-token"}, "env-token", id="only-branch-in-file"),
    ],
)
def test_generate_uses_the_token_of_the_environment_first(
    generate: Generate,
    settings: dict[str, Any],
    env: dict[str, str],
    token: str,
) -> None:
    client = generate(_infrahub(settings), env)

    assert client.config.api_token == token
    assert client.config.username is None


@pytest.mark.parametrize(("settings", "env", "token"), TOKEN_CASES)
def test_the_adapter_uses_the_token_of_the_environment_first(
    monkeypatch: pytest.MonkeyPatch,
    clients: list[InfrahubClientSync],
    settings: dict[str, Any],
    env: dict[str, str],
    token: str,
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    _build_adapter(settings)

    assert [client.config.api_token for client in clients] == [token]


@pytest.mark.parametrize("env", [{}, {"INFRAHUB_API_TOKEN": ""}], ids=["no-variable", "empty-variable"])
def test_generate_sends_no_token_when_there_is_none(
    generate: Generate,
    env: dict[str, str],
) -> None:
    client = generate(_infrahub({"url": FILE_URL}), env)

    assert client.address == FILE_URL
    assert "X-INFRAHUB-KEY" not in client.headers


def test_the_adapter_refuses_a_missing_token() -> None:
    with pytest.raises(ValueError, match="Both url and token must be specified!"):
        _build_adapter({"url": FILE_URL})


def test_generate_uses_the_user_and_password_of_the_environment_without_a_token(
    generate: Generate,
) -> None:
    client = generate(_infrahub({"url": FILE_URL}), USER_AND_PASSWORD)

    assert (client.config.username, client.config.password) == ("env-user", "env-password")
    assert not client.config.api_token


@pytest.mark.parametrize("settings", [{}, None], ids=["empty", "null"])
def test_generate_reads_the_url_variable_without_settings(
    generate: Generate,
    settings: dict[str, Any] | None,
) -> None:
    client = generate(_infrahub(settings), {"INFRAHUB_URL": "http://alias.test"})

    assert client.address == "http://alias.test"


@pytest.mark.parametrize(
    ("settings", "env", "args", "branch"),
    [
        pytest.param({}, {}, ["--branch", "dev"], "dev", id="option-without-settings"),
        pytest.param({}, {"INFRAHUB_DEFAULT_BRANCH": "other"}, ["--branch", "dev"], "dev", id="option-over-variable"),
        pytest.param({}, {"INFRAHUB_DEFAULT_BRANCH": "other"}, [], "main", id="main-over-variable"),
        pytest.param({"branch": "file"}, {}, ["--branch", "dev"], "file", id="file-over-option"),
        pytest.param({"url": FILE_URL}, {}, ["--branch", "dev"], "dev", id="option-without-branch-in-file"),
    ],
)
def test_generate_reads_the_schema_of_the_expected_branch(
    generate: Generate,
    settings: dict[str, Any],
    env: dict[str, str],
    args: list[str],
    branch: str,
) -> None:
    assert generate(_infrahub(settings), env, *args).default_branch == branch


@pytest.mark.parametrize(
    ("destination", "address"),
    [
        pytest.param({"url": "http://destination.test"}, "http://destination.test", id="destination-with-settings"),
        pytest.param({}, "http://localhost:8000", id="destination-without-settings"),
    ],
)
def test_generate_uses_the_destination_when_both_sides_are_infrahub(
    generate: Generate,
    destination: dict[str, Any],
    address: str,
) -> None:
    client = generate(_infrahub(destination), {}, source=_infrahub({"url": "http://source.test"}))

    assert client.address == address


@pytest.mark.parametrize(
    ("env", "address", "token"),
    [
        pytest.param({}, FILE_URL, "file-token", id="file"),
        pytest.param(
            {"INFRAHUB_ADDRESS": "http://env.test", "INFRAHUB_API_TOKEN": "env-token"},
            "http://env.test",
            "env-token",
            id="environment",
        ),
    ],
)
def test_generate_uses_the_same_precedence_when_infrahub_is_the_source(
    generate: Generate,
    env: dict[str, str],
    address: str,
    token: str,
) -> None:
    client = generate(NETBOX, env, source=_infrahub(FILE))

    assert (client.address, client.config.api_token) == (address, token)


def test_generate_leaves_the_configuration_to_the_sdk_when_no_side_is_infrahub(
    generate: Generate,
) -> None:
    env = {"INFRAHUB_ADDRESS": "http://env.test", "INFRAHUB_DEFAULT_BRANCH": "other"}

    client = generate(NETBOX, env)

    assert (client.address, client.default_branch) == ("http://env.test", "other")


def test_the_infrahub_config_leaves_out_the_values_it_does_not_find() -> None:
    config = get_infrahub_config(settings={}, branch=None)

    assert config.model_fields_set.isdisjoint({"address", "api_token"})
