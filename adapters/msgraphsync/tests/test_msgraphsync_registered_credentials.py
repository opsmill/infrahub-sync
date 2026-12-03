"""Credentials of a registered run: the adapter takes them from the settings that Sync releases.

In a registered run, Sync writes the released client secret into the setting `client_secret` and
marks the settings as registered (`infrahub_sync.configuration.runtime.resolve_runtime_instance`).
The adapter then reads no environment variable and never builds `DefaultAzureCredential`.

Every value is a fake. The tests that read Microsoft Graph use the mocked transport of
`msgraphsync_fakes`.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

pytest.importorskip("msgraph")

from msgraphsync_fakes import (
    MSGRAPH_ENV,
    FakeCredential,
    GraphRouter,
    make_adapter,
    make_config,
    set_msgraphsync_env,
    user_record,
)

from infrahub_sync.adapter_files.declaration import DECLARATION_FILE_NAME, parse_declaration
from infrahub_sync.configuration import parse_configuration_package
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.configuration.credentials import is_registered_context
from infrahub_sync.configuration.runtime import resolve_runtime_instance
from infrahub_sync_msgraphsync import adapter as msgraphsync
from infrahub_sync_msgraphsync.adapter import MsgraphConfigError, MsgraphSettings, build_credential

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from infrahub_sync.adapter_files.declaration import AdapterDeclaration

PROJECT = Path(__file__).resolve().parents[1]
# The key that `resolve_runtime_instance` writes into the settings of a registered run.
MARKER = "_infrahub_sync_registered_context"
SETTING_TENANT = "22222222-2222-2222-2222-222222222222"
SETTING_CLIENT = "33333333-3333-3333-3333-333333333333"
RELEASED_SECRET = "fake-released-secret"  # noqa: S105 - fake value, tests check that it never appears in messages
USERS_ENTRY = {
    "name": "IdentityEmployee",
    "mapping": "users",
    "identifiers": ["name"],
    "fields": [{"name": "name", "mapping": "userPrincipalName"}],
}


def registered(**settings: Any) -> dict[str, Any]:  # noqa: ANN401 - any setting value
    """The settings of a registered run: the tenant ID, the client ID, the released secret and the marker."""
    return {
        "tenant_id": SETTING_TENANT,
        "client_id": SETTING_CLIENT,
        "client_secret": RELEASED_SECRET,
        MARKER: True,
        **settings,
    }


def without(settings: Mapping[str, Any], name: str) -> dict[str, Any]:
    return {key: value for key, value in settings.items() if key != name}


class RefusedEnvironment:
    """Stands for `os.environ`: any read fails the test."""

    def __getattr__(self, name: str) -> object:
        pytest.fail(f"the adapter read the environment in a registered run (os.environ.{name})")

    def __getitem__(self, name: str) -> str:
        pytest.fail(f"the adapter read the environment variable {name} in a registered run")

    def __contains__(self, name: object) -> bool:
        pytest.fail(f"the adapter looked for the environment variable {name} in a registered run")

    def __iter__(self) -> Iterator[str]:
        pytest.fail("the adapter listed the environment in a registered run")


@pytest.fixture
def no_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the `os` module that the adapter module names with one whose `environ` refuses every read.

    The three `MSGRAPH_*` variables are also set to the fake values of `MSGRAPH_ENV`, so a read through
    any other path would give values that differ from the settings.
    """
    set_msgraphsync_env(monkeypatch)
    monkeypatch.setattr(msgraphsync, "os", SimpleNamespace(environ=RefusedEnvironment()))


class Recorder:
    """Replacement for an Azure credential class: it keeps the arguments of each call."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def __call__(self, *args: Any) -> FakeCredential:  # noqa: ANN401 - same signature as the class
        self.calls.append(args)
        return FakeCredential()


@pytest.fixture
def azure(monkeypatch: pytest.MonkeyPatch) -> dict[str, Recorder]:
    """Replace both Azure credential classes of the adapter module with recorders, by `auth` mode."""
    recorders = {"client_secret": Recorder(), "default": Recorder()}
    monkeypatch.setattr(msgraphsync, "ClientSecretCredential", recorders["client_secret"])
    monkeypatch.setattr(msgraphsync, "DefaultAzureCredential", recorders["default"])
    return recorders


def project_declaration() -> AdapterDeclaration:
    """The declaration of the project, with the tag and the platform that the build adds."""
    document = json.loads((PROJECT / DECLARATION_FILE_NAME).read_bytes())
    document.setdefault("python_tag", "cp313")
    document.setdefault("platform", "linux_x86_64")
    return parse_declaration(json.dumps(document).encode())


class Declarations:
    """The declaration of the project for `msgraphsync`, and the packaged declarations for any other name."""

    def __init__(self) -> None:
        self._project = project_declaration()

    def get(self, name: str) -> AdapterDeclaration | None:
        return self._project if name == self._project.name else PACKAGED_DECLARATIONS.get(name)

    def names(self) -> tuple[str, ...]:
        return tuple(sorted({*PACKAGED_DECLARATIONS.names(), self._project.name}))


def package(source_settings: Mapping[str, Any]) -> dict[str, Any]:
    """A configuration package whose source block names a stored credential and states no secret."""
    return {
        "format_version": 1,
        "configuration": {
            "name": "from-msgraphsync-test",
            "source": {"name": "msgraphsync", "credential": "entra-application", "settings": dict(source_settings)},
            "destination": {"name": "infrahub", "settings": {"url": "http://localhost:8000"}},
            "schema_mapping": [USERS_ENTRY],
        },
    }


# --- The settings are the only source ------------------------------------------------------------


@pytest.mark.usefixtures("no_environment")
def test_a_registered_run_takes_the_three_values_from_the_settings() -> None:
    settings = MsgraphSettings.from_settings(registered())

    assert settings.auth == "client_secret"
    assert settings.tenant_id == SETTING_TENANT
    assert settings.client_id == SETTING_CLIENT
    assert settings.client_secret == RELEASED_SECRET
    assert RELEASED_SECRET not in repr(settings)


@pytest.mark.usefixtures("no_environment")
def test_a_registered_run_does_not_read_the_environment_mapping_that_a_caller_passes() -> None:
    settings = MsgraphSettings.from_settings(registered(), environ=MSGRAPH_ENV)

    assert (settings.tenant_id, settings.client_id) == (SETTING_TENANT, SETTING_CLIENT)
    assert settings.client_secret == RELEASED_SECRET
    assert set(MSGRAPH_ENV.values()).isdisjoint({settings.tenant_id, settings.client_id, settings.client_secret})


@pytest.mark.usefixtures("no_environment")
@pytest.mark.parametrize("missing", ["tenant_id", "client_id", "client_secret"])
def test_a_registered_run_does_not_fill_a_missing_value_from_the_environment(missing: str) -> None:
    # The environment holds the three `MSGRAPH_*` variables; none of them may fill the setting.
    with pytest.raises(MsgraphConfigError) as excinfo:
        MsgraphSettings.from_settings(without(registered(), missing))

    message = str(excinfo.value)
    assert f"must give the setting(s): {missing}." in message
    assert "MSGRAPH_" not in message
    assert RELEASED_SECRET not in message


@pytest.mark.usefixtures("no_environment")
@pytest.mark.parametrize("value", ["", None, 12345, ["fake-released-secret"]])
def test_a_released_secret_that_is_not_text_is_missing_and_is_not_shown(value: object) -> None:
    with pytest.raises(MsgraphConfigError) as excinfo:
        MsgraphSettings.from_settings(registered(client_secret=value))

    message = str(excinfo.value)
    assert "must give the setting(s): client_secret." in message
    assert "12345" not in message
    assert RELEASED_SECRET not in message


@pytest.mark.usefixtures("no_environment")
def test_a_registered_run_refuses_an_unknown_setting_and_accepts_the_marker() -> None:
    with pytest.raises(MsgraphConfigError) as excinfo:
        MsgraphSettings.from_settings(registered(**{"page-size": 10}))

    message = str(excinfo.value)
    assert message.startswith("Unknown msgraphsync setting(s): page-size.")
    assert message.endswith("collections, client_secret.")
    assert MARKER not in message
    assert RELEASED_SECRET not in message


@pytest.mark.usefixtures("no_environment")
def test_a_registered_run_validates_the_other_settings_as_before() -> None:
    settings = MsgraphSettings.from_settings(
        registered(page_size=50, membership="transitive", collections={"accounts": {"resource": "users"}})
    )

    assert (settings.page_size, settings.membership) == (50, "transitive")
    assert settings.resolve_collection("accounts").resource == "users"
    with pytest.raises(MsgraphConfigError, match="Setting 'page_size' must be an integer from 1 to 999"):
        MsgraphSettings.from_settings(registered(page_size=0))


# --- No ambient Azure credential -----------------------------------------------------------------


@pytest.mark.usefixtures("no_environment")
def test_a_registered_run_refuses_auth_default_and_builds_no_credential(azure: dict[str, Recorder]) -> None:
    with pytest.raises(MsgraphConfigError) as excinfo:
        MsgraphSettings.from_settings(registered(auth="default"))

    message = str(excinfo.value)
    assert message.startswith("auth 'default' is not available in a registered configuration package")
    assert message.endswith("Remove the setting 'auth' from the source block and name a stored credential there.")
    assert azure["default"].calls == []
    assert azure["client_secret"].calls == []


@pytest.mark.usefixtures("no_environment")
def test_the_adapter_of_a_registered_run_with_auth_default_is_not_built(azure: dict[str, Recorder]) -> None:
    config = make_config([USERS_ENTRY], settings=without(registered(auth="default"), "client_secret"))

    with pytest.raises(MsgraphConfigError, match="auth 'default' is not available"):
        make_adapter(config, GraphRouter())

    assert azure["default"].calls == []


@pytest.mark.usefixtures("no_environment")
def test_the_credential_of_a_registered_run_is_built_from_the_settings(azure: dict[str, Recorder]) -> None:
    credential = build_credential(MsgraphSettings.from_settings(registered()))

    assert isinstance(credential, FakeCredential)
    assert azure["client_secret"].calls == [(SETTING_TENANT, SETTING_CLIENT, RELEASED_SECRET)]
    assert azure["default"].calls == []


# --- From the package to the Graph request -------------------------------------------------------


@pytest.mark.usefixtures("no_environment")
def test_sync_releases_the_secret_into_the_setting_that_the_adapter_reads(
    azure: dict[str, Recorder], tmp_path: Path
) -> None:
    """The declaration of the project maps the stored field `token` to the setting `client_secret`."""
    stated = {"tenant_id": SETTING_TENANT, "client_id": SETTING_CLIENT, "page_size": 2}
    instance = resolve_runtime_instance(
        parse_configuration_package(package(stated)),
        directory=str(tmp_path),
        released={"source": {"token": RELEASED_SECRET}},
        declarations=Declarations(),
    )
    source_settings = instance.source.settings
    assert source_settings is not None
    assert is_registered_context(source_settings)
    assert without(source_settings, MARKER) == {**stated, "client_secret": RELEASED_SECRET}

    router = GraphRouter()
    router.add_records("/users", [user_record(1, "ada@example.com"), user_record(2, "grace@example.com")])
    # No credential is passed, so the adapter builds its own from the settings, with the recorder.
    adapter_class = type(
        "RegisteredAdapter",
        (msgraphsync.MsgraphsyncAdapter,),
        {"top_level": ["IdentityEmployee"], "IdentityEmployee": _employee_model()},
    )
    adapter = adapter_class(target="source", adapter=instance.source, config=instance, transport=router.transport)
    adapter.load()

    assert sorted(obj.get_unique_id() for obj in adapter.get_all("IdentityEmployee")) == [
        "ada@example.com",
        "grace@example.com",
    ]
    assert azure["client_secret"].calls == [(SETTING_TENANT, SETTING_CLIENT, RELEASED_SECRET)]
    assert azure["default"].calls == []
    assert [request.url.params["$top"] for request in router.requests_for("/users")] == ["2"]


def _employee_model() -> type[msgraphsync.MsgraphsyncModel]:
    class IdentityEmployee(msgraphsync.MsgraphsyncModel):
        _modelname = "IdentityEmployee"
        _identifiers = ("name",)
        _attributes = ()

        name: str
        local_id: str | None = None

    return IdentityEmployee


# --- Outside a registered run nothing changes ----------------------------------------------------


@pytest.mark.parametrize("marker", [False, "true", 1, None])
def test_only_the_exact_marker_makes_a_run_registered(marker: object) -> None:
    """Without the marker set to `True`, a `client_secret` setting is refused as before."""
    with pytest.raises(MsgraphConfigError, match="Setting 'client_secret' is not accepted in the configuration file"):
        MsgraphSettings.from_settings({**registered(), MARKER: marker}, environ=MSGRAPH_ENV)


def test_outside_a_registered_run_the_environment_still_wins_over_the_settings() -> None:
    settings = MsgraphSettings.from_settings(
        {"tenant_id": SETTING_TENANT, "client_id": SETTING_CLIENT}, environ=MSGRAPH_ENV
    )

    assert settings.tenant_id == MSGRAPH_ENV[msgraphsync.ENV_TENANT_ID]
    assert settings.client_id == MSGRAPH_ENV[msgraphsync.ENV_CLIENT_ID]
    assert settings.client_secret == MSGRAPH_ENV[msgraphsync.ENV_CLIENT_SECRET]


def test_outside_a_registered_run_auth_default_still_builds_the_default_credential(azure: dict[str, Recorder]) -> None:
    credential = build_credential(MsgraphSettings.from_settings({"auth": "default"}, environ={}))

    assert isinstance(credential, FakeCredential)
    assert azure["default"].calls == [()]
    assert azure["client_secret"].calls == []
