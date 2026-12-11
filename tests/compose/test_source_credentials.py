"""What a worker does with a declared source credential, at the two boundaries that carry one.

A registered sync configuration's stored credential, as the Sync API releases it to a run, is the
only credential the resolver gives the source settings, and nothing ambient is.

Two boundaries, deliberately separate.

* In-process, here, against the real parser and the real resolver.
* In the container, under the `docker` marker, through the shipped image: a source
  credential that the Sync API does not release refuses the run.

The NetBox and Nautobot adapters left the Sync package (spec 031, T063 and T064). The
tests that their real clients carry the url and the token of the resolved settings are in
the adapter projects of `opsmill/infrahub-sync-adapters`: `adapters/netbox/tests/test_netbox_client_settings.py`
and `adapters/nautobot/tests/test_nautobot_client_settings.py`. No source server is reached,
imitated, or described here.

Canary values never reach retained output. Comparisons happen privately and a
failure reports names.
"""

from __future__ import annotations

import json
import os
import subprocess  # noqa: S404 -- the probes of this module, run with this interpreter
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from infrahub_sync.configuration import collect_findings, parse_sync_configuration
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.configuration.credentials import CredentialConfigurationError, select_runtime_credential
from infrahub_sync.configuration.runtime import resolve_runtime_instance
from tests.compose.conftest import CONTRACT_ENVIRONMENT, compose
from tests.compose.redaction import SECRETS
from tests.docker_image import IMAGE_REPOSITORY_ENV, IMAGE_VERSION_ENV, image_settings

if TYPE_CHECKING:
    from collections.abc import Mapping

    from infrahub_sync import SyncInstance

# Long enough that a substring match means the value itself, and unmistakably a
# test value. These stand in for operator secrets; none is a real credential.
DECLARED_SOURCE_TOKEN = "pkg-r1-declared-source-token-9d41c7"  # noqa: S105 -- a test stand-in, not a credential
DECLARED_DESTINATION_TOKEN = "pkg-r1-declared-destination-token-4b82ae"  # noqa: S105 -- a test stand-in, not a credential
AMBIENT_SOURCE_TOKEN = "pkg-r1-ambient-source-token-must-lose-1f60d3"  # noqa: S105 -- a test stand-in, not a credential

# Reserved by RFC 6761: resolvable by nothing, so a leaked request cannot reach a
# real host even if a deny were somehow bypassed.
NETBOX_URL = "https://netbox.invalid"
NAUTOBOT_URL = "https://nautobot.invalid"
AMBIENT_URL = "https://ambient-source.invalid"

# The probe runs the resolver of the service profile, which the service extra declares
# `python_version >= '3.11'`. Keyed to the interpreter rather than to whether the import
# happens to work.
NEEDS_SERVICE_PROFILE = pytest.mark.skipif(
    sys.version_info < (3, 11),
    reason="the service extra is declared python_version >= '3.11'",
)


@dataclass(frozen=True)
class Source:
    """One maintained source adapter's declared shape, as a sync configuration names it."""

    name: str
    url: str
    reference: str
    ambient_url_names: tuple[str, ...]
    ambient_token_name: str
    mapping: str


SOURCES = {
    source.name: source
    for source in (
        Source(
            name="netbox",
            url=NETBOX_URL,
            reference="netbox-token",
            ambient_url_names=("NETBOX_ADDRESS", "NETBOX_URL"),
            ambient_token_name="NETBOX_TOKEN",  # noqa: S106 - the name of a variable, not a value
            mapping="extras.tags",
        ),
        Source(
            name="nautobot",
            url=NAUTOBOT_URL,
            reference="nautobot-token",
            ambient_url_names=("NAUTOBOT_ADDRESS", "NAUTOBOT_URL"),
            ambient_token_name="NAUTOBOT_TOKEN",  # noqa: S106 - the name of a variable, not a value
            mapping="extras.tags",
        ),
    )
}

# Every environment name any of this touches, cleared before each case so an
# ambient value on the developer's machine cannot decide an outcome.
MANAGED_ENVIRONMENT = (
    "NETBOX_TOKEN",
    "NETBOX_ADDRESS",
    "NETBOX_URL",
    "NAUTOBOT_TOKEN",
    "NAUTOBOT_ADDRESS",
    "NAUTOBOT_URL",
    "INFRAHUB_API_TOKEN",
    "INFRAHUB_ADDRESS",
)


def configuration_content(source: str) -> dict[str, Any]:
    """One minimal single-kind sync configuration declaring `source` against Infrahub.

    Sanitized and illustrative. It is the smallest sync configuration whose source names a
    stored credential, which is the only property this file reads from it.
    """
    profile = SOURCES[source]
    return {
        "format_version": 1,
        "configuration": {
            "name": f"pkg-r1-{source}",
            "source": {
                "name": source,
                "credential": profile.reference,
                "settings": {"url": profile.url},
            },
            "destination": {
                "name": "infrahub",
                "credential": "infrahub-token",
                "settings": {"url": "http://infrahub.example.net:8000"},
            },
            "schema_mapping": [
                {
                    "name": "BuiltinTag",
                    "mapping": profile.mapping,
                    "identifiers": ["name"],
                    "fields": [{"name": "name", "mapping": "name"}],
                }
            ],
        },
    }


@pytest.fixture(autouse=True)
def _closed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every case from an environment that names no source credential."""
    for name in MANAGED_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)


RELEASED_SOURCE = {"token": DECLARED_SOURCE_TOKEN}
RELEASED_DESTINATION = {"token": DECLARED_DESTINATION_TOKEN}


def runtime_instance(
    source: str,
    *,
    resolve_source_credentials: bool = True,
    released: Mapping[str, Mapping[str, str]] | None = None,
) -> SyncInstance:
    """Parse and resolve one sync configuration exactly as a registered worker run does.

    ``released`` holds, for each block, the fields the Sync API released to the run. The default
    is the values of both blocks.
    """
    sync_configuration = parse_sync_configuration(configuration_content(source))
    return resolve_runtime_instance(
        sync_configuration,
        directory="/nonexistent/pkg-r1",
        resolve_source_credentials=resolve_source_credentials,
        released={"source": RELEASED_SOURCE, "destination": RELEASED_DESTINATION} if released is None else released,
        declarations=PACKAGED_DECLARATIONS,
    )


# ---------------------------------------------------------------------------
# The resolver's refusals
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("source", sorted(SOURCES))
def test_an_absent_selected_source_token_is_refused(source: str) -> None:
    """A run that needs a source credential does not start without one."""
    with pytest.raises(CredentialConfigurationError) as raised:
        runtime_instance(source, released={"destination": RELEASED_DESTINATION})

    assert "source block" in str(raised.value)


@pytest.mark.parametrize("source", sorted(SOURCES))
def test_an_empty_selected_source_token_is_refused(source: str) -> None:
    """An empty value is an unset one; a blank released field must not start a run."""
    with pytest.raises(CredentialConfigurationError) as raised:
        runtime_instance(source, released={"source": {"token": ""}, "destination": RELEASED_DESTINATION})

    assert "source block" in str(raised.value)
    assert "token" in str(raised.value)


@pytest.mark.parametrize("source", sorted(SOURCES))
def test_a_refusal_names_the_block_and_never_a_value(source: str) -> None:
    """The diagnosis an operator needs is the block; no released value must be in it."""
    with pytest.raises(CredentialConfigurationError) as raised:
        runtime_instance(source, released={"destination": RELEASED_DESTINATION})

    rendered = str(raised.value)
    value_shown = DECLARED_DESTINATION_TOKEN in rendered
    assert "source block" in rendered
    assert not value_shown


@pytest.mark.parametrize("source", sorted(SOURCES))
def test_the_source_a_configuration_does_not_select_may_be_absent(source: str) -> None:
    """One deployment serves sync configurations of both kinds; only the credential the sync configuration names is needed."""
    instance = runtime_instance(source)

    token_is_released = (instance.source.settings or {})["token"] == DECLARED_SOURCE_TOKEN
    assert token_is_released


@pytest.mark.parametrize("source", sorted(SOURCES))
def test_declared_validation_resolves_no_source_credential(source: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Registration judges declared content, so it must not reach for the secret.

    Finding nothing wrong would also be true of a validation that filled the
    credential and happened to succeed, so the function that fills released
    values is made to fail the case if it is called at all.
    """

    def refuse(*_args: object, **_kwargs: object) -> None:
        message = "declared validation filled a credential setting"
        raise AssertionError(message)

    monkeypatch.setattr("infrahub_sync.configuration.runtime._fill_released_values", refuse)
    sync_configuration = parse_sync_configuration(configuration_content(source))

    assert collect_findings(sync_configuration, declarations=PACKAGED_DECLARATIONS) == ()


@pytest.mark.parametrize("source", sorted(SOURCES))
def test_a_saved_plan_apply_needs_no_source_token(source: str) -> None:
    """An apply host constructs the destination only, so it holds no source secret."""
    instance = runtime_instance(
        source, resolve_source_credentials=False, released={"destination": RELEASED_DESTINATION}
    )

    destination_token_is_released = (instance.destination.settings or {})["token"] == DECLARED_DESTINATION_TOKEN
    assert "token" not in (instance.source.settings or {})
    assert destination_token_is_released


@pytest.mark.parametrize("source", sorted(SOURCES))
def test_the_registered_url_and_token_beat_a_conflicting_ambient_pair(
    source: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A registered run reads its declared settings and its released values; the shell has no vote.

    Both halves matter. An ambient URL that won would send a stored credential
    somewhere the sync configuration never named, and an ambient token that won would send
    a credential the operator did not store.
    """
    profile = SOURCES[source]
    instance = runtime_instance(source)
    settings = instance.source.settings or {}

    for name in profile.ambient_url_names:
        monkeypatch.setenv(name, AMBIENT_URL)
    monkeypatch.setenv(profile.ambient_token_name, AMBIENT_SOURCE_TOKEN)

    token_is_released = (
        select_runtime_credential(settings, "token", (profile.ambient_token_name,)) == DECLARED_SOURCE_TOKEN
    )
    assert select_runtime_credential(settings, "url", profile.ambient_url_names) == profile.url
    assert token_is_released


# ---------------------------------------------------------------------------
# The container boundary
# ---------------------------------------------------------------------------
# The same property, proved where it has to hold: inside the shipped image, on
# the Compose model an operator actually runs. Opt-in under `docker`, and driven
# through the suite's capture boundary so a canary cannot reach retained output.
#
# A worker container is given no source or destination credential (spec 027). For a
# run it reads the fields of the stored credentials from the Sync API and passes them
# to the resolver as `released`. The probe below stands at that point: it releases the
# destination credential only, generated inside the container, so no value crosses the
# container boundary in either direction, and prints verdicts only.
#
# Until spec 031 the probe also released the source credential and built the NetBox and
# Nautobot adapters of the Sync package with it. Both adapters left the package (T063,
# T064): the image has neither module nor declaration, so the probe cannot resolve a
# released NetBox or Nautobot source. The ACI probe below still shows a released source
# credential reaching the resolved settings in the image, with the declaration of the ACI
# adapter project, since the ACI declaration left the package too (T068).

REMOVED_PREFIX = "INFRAHUB_SYNC_CREDENTIAL_"

CONTAINER_PROBE = """
import json, secrets, sys

from infrahub_sync.configuration import parse_sync_configuration
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS
from infrahub_sync.configuration.credentials import CredentialConfigurationError
from infrahub_sync.configuration.runtime import resolve_runtime_instance

configuration_content = json.loads(sys.argv[1])

# The fields the Sync API would release to this run, generated here: they exist in this
# process only, and nothing below prints one. The source credential is not released.
released = {"destination": {"token": secrets.token_hex(24)}}

sync_configuration = parse_sync_configuration(configuration_content)
try:
    instance = resolve_runtime_instance(
        sync_configuration, directory="/tmp/infrahub-sync/pkg-r1", released=released, declarations=PACKAGED_DECLARATIONS
    )
except CredentialConfigurationError as refusal:
    rendered = str(refusal)
    shown = [fields["token"] for fields in released.values() if fields["token"] in rendered]
    print("PKG-R1-CONTAINER REFUSED source-block" if "source block" in rendered and not shown else "PKG-R1-CONTAINER FAIL")
    sys.exit(3)

print("PKG-R1-CONTAINER FAIL resolved-without-the-source-credential")
sys.exit(4)
"""


def container_environment() -> dict[str, str]:
    """Every operator input the file needs, with the image under test named."""
    image = image_settings()
    if not all(image.values()):
        pytest.skip(f"{IMAGE_REPOSITORY_ENV} and {IMAGE_VERSION_ENV} name no built image to run")
    return {**CONTRACT_ENVIRONMENT, **image}


def operator_file(tmp_path: Path, **settings: str) -> Path:
    """Write one operator `.env` holding exactly these settings."""
    path = tmp_path / ".env"
    path.write_text("".join(f"{name}={value}\n" for name, value in settings.items()), encoding="utf-8")
    path.chmod(0o600)
    return path


CONTAINER_DECLARED_URL = {"netbox": "http://netbox.invalid:8080", "nautobot": "http://nautobot.invalid:8080"}
# What an operator's `.env` of the earlier format still holds. Distinct per source, so a
# leak sweep can name which one escaped. The worker container must receive neither.
CONTAINER_TOKENS = {
    "netbox": "pkg-r1-container-netbox-canary-a71f3c",
    "nautobot": "pkg-r1-container-nautobot-canary-c93e05",
}


def container_configuration(source: str) -> str:
    """The sync configuration of `source` as the JSON text a probe takes, with the container's own source address."""
    content = configuration_content(source)
    content["configuration"]["source"]["settings"]["url"] = CONTAINER_DECLARED_URL[source]
    return json.dumps(content)


def earlier_format_variable(source: str) -> str:
    """The variable that carried the token of `source` to the worker before stored credentials."""
    return f"{REMOVED_PREFIX}{source.upper()}_TOKEN"


@NEEDS_SERVICE_PROFILE
@pytest.mark.parametrize("source", sorted(SOURCES))
def test_the_container_probe_gives_its_verdict_in_this_interpreter(source: str) -> None:
    """The probe itself is checked on the unit tier, so the `docker` case cannot fail on its own text.

    A child process, as in the container: the declarations that the tests add do not reach it.
    """
    result = subprocess.run(  # noqa: S603 -- this interpreter, with the fixed probe text of this module
        [sys.executable, "-c", CONTAINER_PROBE, container_configuration(source)],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        env={name: value for name, value in os.environ.items() if not name.startswith(REMOVED_PREFIX)},
    )

    assert result.returncode == 3, result.stderr[-2000:]
    assert result.stdout.strip() == "PKG-R1-CONTAINER REFUSED source-block"


@pytest.mark.docker
def test_a_source_credential_that_is_not_released_fails_the_run_inside_the_container(
    docker_daemon: None, tmp_path: Path
) -> None:
    """The refusal names the block, and no variable of the container can stand in for the stored credential.

    The operator's `.env` sets the variable that carried the NetBox token before stored
    credentials. The run is still refused, because the worker reads a credential from the
    Sync API only.
    """
    del docker_daemon
    token = CONTAINER_TOKENS["netbox"]
    SECRETS.register(token)
    settings = operator_file(tmp_path, **{earlier_format_variable("netbox"): token})

    result = compose(
        [
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "sync-worker",
            "python",
            "-c",
            CONTAINER_PROBE,
            container_configuration("netbox"),
        ],
        environment=container_environment(),
        env_files=(settings,),
    )

    assert result.returncode != 0
    assert "PKG-R1-CONTAINER REFUSED source-block" in result.stdout, result.output
    assert "PKG-R1-CONTAINER PASS" not in result.stdout
    assert SECRETS.leaked(result.unredacted(), {earlier_format_variable("netbox"): token}) == []


# ---------------------------------------------------------------------------
# A credential with a user name and a password reaches the adapter settings (spec 015, SC-003)
# ---------------------------------------------------------------------------

ACI_CONFIGURATION = Path(__file__).resolve().parents[2] / "examples" / "aci_to_infrahub" / "sync-configuration.yml"
ACI_DECLARATION = (
    Path(__file__).resolve().parents[1] / "fixtures" / "maintained_adapters" / "aci" / "infrahub-sync-adapter.json"
)

# Resolves the shipped ACI sync configuration with the real resolver, inside the worker container, from
# the fields the Sync API releases for a credential of the user name and password kind. The
# values are generated in the container, and only a verdict is printed.
#
# The ACI module and its declaration left the Sync package (spec 031, T068). In a run, the worker
# reads the declaration of the registered ACI adapter file. The probe stands at that point: it
# takes the declaration of the ACI adapter as its second argument and reads it with the parser of
# the image, as registration reads the declaration of a file. The image holds no ACI declaration,
# and the probe checks that too.
ACI_PROBE = """
import json, os, secrets, sys

from infrahub_sync.adapter_files.declaration import parse_declaration
from infrahub_sync.configuration import parse_sync_configuration
from infrahub_sync.configuration.capabilities import PACKAGED_DECLARATIONS, PackagedDeclarationSource
from infrahub_sync.configuration.runtime import resolve_runtime_instance

document = json.loads(sys.argv[2])
document.setdefault("python_tag", "py3")
document.setdefault("platform", "any")
registered = parse_declaration(json.dumps(document).encode())

class Declarations:
    def get(self, name):
        return registered if name == registered.name else PACKAGED_DECLARATIONS.get(name)
    def names(self):
        return tuple(sorted({*PACKAGED_DECLARATIONS.names(), registered.name}))

released = {
    "source": {"username": secrets.token_hex(12), "password": secrets.token_hex(24)},
    "destination": {"token": secrets.token_hex(24)},
}
sync_configuration = parse_sync_configuration(json.loads(sys.argv[1]))
instance = resolve_runtime_instance(
    sync_configuration, directory="/tmp/infrahub-sync/spec021-aci", released=released, declarations=Declarations()
)
settings = instance.source.settings or {}
checks = {
    "username": settings.get("username") == released["source"]["username"],
    "password": settings.get("password") == released["source"]["password"],
    "destination": (instance.destination.settings or {}).get("token") == released["destination"]["token"],
    "no_credential_variable": not [name for name in os.environ if name.startswith("INFRAHUB_SYNC_CREDENTIAL_")],
    "no_packaged_aci_declaration": PackagedDeclarationSource().get(registered.name) is None,
}
print("SPEC021-ACI PASS" if all(checks.values()) else "SPEC021-ACI FAIL " + ",".join(k for k, v in checks.items() if not v))
"""


def aci_configuration() -> str:
    """The shipped ACI sync configuration as the JSON text the probe takes."""
    import yaml

    return json.dumps(yaml.safe_load(ACI_CONFIGURATION.read_text(encoding="utf-8")))


def aci_declaration() -> str:
    """The declaration of the ACI adapter project as the JSON text the probe takes."""
    return ACI_DECLARATION.read_text(encoding="utf-8")


def test_the_aci_probe_passes_in_this_interpreter() -> None:
    """The probe and the shipped sync configuration are checked on the unit tier; the `docker` case adds the image."""
    result = subprocess.run(  # noqa: S603 -- this interpreter, with the fixed probe text of this module
        [sys.executable, "-c", ACI_PROBE, aci_configuration(), aci_declaration()],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        env={name: value for name, value in os.environ.items() if not name.startswith(REMOVED_PREFIX)},
    )

    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout.strip() == "SPEC021-ACI PASS"


@pytest.mark.docker
def test_the_worker_container_resolves_the_shipped_aci_configuration_credentials(
    docker_daemon: None, tmp_path: Path
) -> None:
    """The released user name and password reach the ACI settings in the image, and no variable carries one."""
    del docker_daemon

    result = compose(
        [
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "sync-worker",
            "python",
            "-c",
            ACI_PROBE,
            aci_configuration(),
            aci_declaration(),
        ],
        environment=container_environment(),
        env_files=(operator_file(tmp_path),),
    )

    assert result.returncode == 0, result.output
    assert "SPEC021-ACI PASS" in result.stdout, result.output
