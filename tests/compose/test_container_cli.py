"""The `cli` service: the shipped CLI, run as `docker compose run --rm cli ...`.

The removed wrapper's `cli` command is now one plain Compose call against the
root `docker-compose.yml`. These cases run that call in the image under test:
what the container is given, that it answers as the CLI, and that it reaches a
running deployment with the token the operator's `.env` carries.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

import pytest

from tests.compose.conftest import CONTRACT_ENVIRONMENT, compose
from tests.compose.redaction import SECRETS, Captured
from tests.docker_image import IMAGE_REPOSITORY_ENV, IMAGE_VERSION_ENV, image_settings

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from tests.compose.lifecycle import Deployment

# The service and the profile it sits behind.
CLI_SERVICE = "cli"
CLI_PROFILE = "cli"
# Where the documented recipe mounts a declared sync configuration for one call, and the
# image user that has to be able to read it.
MOUNT_TARGET = "/input/sync-configuration.yaml"
IMAGE_UID = 10001


# ---------------------------------------------------------------------------
# The image under test
# ---------------------------------------------------------------------------


# The value the CLI container is meant to receive, and the two settings of stored
# credentials it must not: the token of the `worker` account, which reads every credential
# value a run names, and the key that encrypts them. Distinct per name, so a private
# comparison can say which one crossed.
CLIENT_CREDENTIAL = "cli-container-client-token-8ad3f1"
STORED_CREDENTIAL_SETTINGS = {
    "INFRAHUB_SYNC_WORKER_TOKEN": "cli-container-worker-token-2b71ce",
    "INFRAHUB_SYNC_ENCRYPTION_KEY": CONTRACT_ENVIRONMENT["INFRAHUB_SYNC_ENCRYPTION_KEY"],
}


def _container_environment() -> dict[str, str]:
    """Every operator input the file needs, with the image under test named.

    The client token is non-empty on purpose: a probe run with an empty one
    proves the name is present and nothing about the value reaching the child.
    The worker token and the key are planted for the same reason — a comparison against
    values nobody supplied would pass on a file that leaked both.
    """
    image = image_settings()
    if not all(image.values()):
        pytest.skip(f"{IMAGE_REPOSITORY_ENV} and {IMAGE_VERSION_ENV} name no built image to run")
    SECRETS.register(CLIENT_CREDENTIAL, *STORED_CREDENTIAL_SETTINGS.values())
    return {
        **CONTRACT_ENVIRONMENT,
        **STORED_CREDENTIAL_SETTINGS,
        **image,
        "INFRAHUB_SYNC_API_TOKEN": CLIENT_CREDENTIAL,
    }


# Read from inside the container: every environment name, and a digest of each
# value. A digest is not the value it covers, so what crosses back out of the
# container proves what it holds without rendering any of it.
CONTAINER_PROBE = (
    "import hashlib,json,os;"
    "print(json.dumps({name: hashlib.sha256(value.encode()).hexdigest()"
    " for name, value in os.environ.items()}))"
)


def _probe_payload(result: Captured) -> str:
    """Return the one JSON line the probe printed, from the raw stream.

    Raw, because a credential-named key's value is redacted by name and the probe
    reports a digest under one of those names. The raw text is parsed and never
    rendered: what leaves this module is a Boolean and a list of names.
    """
    candidates = [line for line in result.unredacted().splitlines() if line.startswith("{") and line.endswith("}")]
    assert candidates, "the probe printed no JSON object"
    return candidates[-1]


def _digest(value: str) -> str:
    """The digest a value is compared by, so no comparison holds the value itself."""
    return hashlib.sha256(value.encode()).hexdigest()


def _cli(
    arguments: Sequence[str],
    environment: Mapping[str, str],
    *,
    entrypoint: str | None = None,
) -> Captured:
    """One transient CLI container of the image under test, with no dependency started.

    `entrypoint` replaces the service's own, which is the only way to ask the
    container a question the CLI has no command for.
    """
    override = ["--entrypoint", entrypoint] if entrypoint is not None else []
    return compose(
        ["--profile", CLI_PROFILE, "run", "--rm", "--no-deps", "-T", *override, CLI_SERVICE, *arguments],
        environment=dict(environment),
    )


@pytest.mark.docker
def test_the_image_answers_cli_help_as_its_entrypoint(docker_daemon: None) -> None:
    """The shipped service runs the CLI, in the image the deployment runs."""
    del docker_daemon

    result = _cli(["--help"], _container_environment())

    assert result.returncode == 0, result.output
    assert "configs" in result.stdout, result.output
    assert "runs" in result.stdout, result.output


@pytest.mark.docker
def test_the_cli_container_holds_no_credential_beyond_its_own_api_token(docker_daemon: None) -> None:
    """It talks to the Sync API and to nothing else, so it is given nothing else.

    Read from inside the container it actually ran in, and reported by name: a
    resolved model says what was asked for, and this says what the process got.
    """
    del docker_daemon
    environment = _container_environment()

    result = _cli(["-c", CONTAINER_PROBE], environment, entrypoint="python")

    assert result.returncode == 0, result.output
    # Read from the raw stream, and only here. The redaction boundary replaces a
    # credential-named key's value, so on the redacted stream the digest under
    # `INFRAHUB_SYNC_API_TOKEN` is already `[redacted]` and answers nothing. The
    # obligation that comes with the exception is met below: every comparison is
    # made before its assertion, and only Booleans and names reach one.
    digests = json.loads(_probe_payload(result))
    # The file's own settings, by prefix. `GPG_KEY` and `PREFECT_HOME` belong
    # to the images underneath and are not operator inputs, which is why this
    # names what the file supplies rather than matching credential-shaped
    # words -- an over-broad match here would report the base image's own keys.
    supplied = {name for name in digests if name.startswith(("INFRAHUB_", "AWS_", "POSTGRES_", "PREFECT_API"))}
    # The image itself sets INFRAHUB_SYNC_WEB_DIRECTORY (an `ENV` of the Dockerfile since the web
    # interface is built into the image). It is a path, not a credential, and no operator supplies it.
    image_defaults = {"INFRAHUB_SYNC_WEB_DIRECTORY"}

    assert supplied == {"INFRAHUB_SYNC_API_URL", "INFRAHUB_SYNC_API_TOKEN", *image_defaults}, sorted(supplied)

    # The intended value arrived, and no other operator input did. Both compared
    # as digests before the assertions, so what reaches a failure report is a
    # Boolean and a list of names.
    expected = _digest(CLIENT_CREDENTIAL)
    received_intended = digests.get("INFRAHUB_SYNC_API_TOKEN") == expected
    planted = {
        name: _digest(value)
        for name, value in environment.items()
        if name not in {"INFRAHUB_SYNC_API_URL", "INFRAHUB_SYNC_API_TOKEN"} and len(value) >= 8
    }
    carried = sorted(name for name, digest in planted.items() if digest in set(digests.values()))

    assert received_intended, "the CLI container did not receive the client token the deployment gave it"
    assert carried == [], f"these operator inputs reached the CLI container: {carried}"


# ---------------------------------------------------------------------------
# Against a running deployment
# ---------------------------------------------------------------------------


def _deployment_cli(deployment: Deployment, *arguments: str) -> Captured:
    """`docker compose --profile cli run --rm --no-deps -T cli ...` against one deployment."""
    return deployment.compose(["--profile", CLI_PROFILE, "run", "--rm", "--no-deps", "-T", CLI_SERVICE, *arguments])


@pytest.mark.compose
def test_the_cli_service_reaches_the_deployment_with_the_token_its_env_file_carries(deployment: Deployment) -> None:
    """The replacement for `./infrahub-sync-compose cli configs list`.

    The `.env` carries the API token of the `admin` account twice: once as the API's
    `INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN`, once as the `INFRAHUB_SYNC_API_TOKEN`
    the `cli` service presents. A call that authenticated proves both reached
    the right container.
    """
    listed = _deployment_cli(deployment, "configs", "list")

    assert listed.returncode == 0, listed.output


@pytest.mark.compose
def test_a_configuration_mounted_read_only_is_readable_by_the_image_user(
    deployment: Deployment, tmp_path: Path
) -> None:
    """The documented recipe for `--sync_configuration`: one file, mounted read-only for one call.

    The image's own user runs the CLI, so a sync configuration the caller's account alone
    can read would be refused inside the container. The recipe's `chmod 0644`
    is what this proves sufficient.
    """
    sync_configuration = tmp_path / "sync-configuration.yml"
    sync_configuration.write_text("format_version: 1\nconfiguration:\n  name: mounted-example\n", encoding="utf-8")
    sync_configuration.chmod(0o644)
    expected = hashlib.sha256(sync_configuration.read_bytes()).hexdigest()

    read = deployment.compose(
        [
            "--profile",
            CLI_PROFILE,
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "--volume",
            f"{sync_configuration}:{MOUNT_TARGET}:ro",
            "--entrypoint",
            "python",
            CLI_SERVICE,
            "-c",
            f"import hashlib, os; print(os.getuid(), hashlib.sha256(open({MOUNT_TARGET!r}, 'rb').read()).hexdigest())",
        ]
    )

    assert read.returncode == 0, read.output
    assert read.stdout.split()[-2:] == [str(IMAGE_UID), expected], read.stdout
