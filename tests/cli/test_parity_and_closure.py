"""Frozen CLI-to-client matrix and removal closure."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from infrahub_sync.cli import app
from infrahub_sync.client import SyncClient
from infrahub_sync.configuration import ConfigurationPackage

ROOT = Path(__file__).resolve().parents[2]
RUNNER = CliRunner()
_RETIRED_OPTION = (
    r"--(?:directory|config-file|adapter-path|product-cache-location|from-plan|concurrent-load|full-extract|parallel|"
    r"allow-rowcount-drop|continue-on-error|show-progress|allow-destination-change|run-id)"
)
_CLI_INVOCATION = (
    r"(?<![\w.-])(?:uv\s+run\s+)?infrahub-sync\s+"
    r"(?=(?:configs|runs|plan|verify|whoami|diff|sync|apply|generate|list)\b)"
)
# `configs list --name` filters configurations by name and is a current option, and
# `schedules create --name` names a new schedule (spec 021). Every other command lost `--name`
# when configurations moved to the registry, so only these two invocations and `login --name`
# below are exempt from the removed-option rule.
_CONFIGS_LIST = r"configs\s+list(?![\w-])"
_SCHEDULES_CREATE = r"schedules\s+create(?![\w-])"
# `adapters list --name` keeps the versions of one adapter (spec 031) and is a current option.
_ADAPTERS_LIST = r"adapters\s+list(?![\w-])"
# The adapter commands that spec 031 removed: `adapters register` (replaced by `adapters install
# --file`, T137), `adapters move` and `configs move-adapter` (the move, T138).
_REMOVED_ADAPTER_COMMAND = (
    r"(?<![\w.-])(?:uv\s+run\s+)?infrahub-sync\s+(?:adapters\s+(?:register|move)|configs\s+move-adapter)(?![\w-])"
)
# `diff` is a hidden, deprecated alias of `plan`; live docs teach `plan`.
REMOVED_COMMAND = re.compile(
    rf"{_CLI_INVOCATION}(?:generate|list|diff)(?![\w-])"
    rf"|{_REMOVED_ADAPTER_COMMAND}"
    rf"|(?<![\w-]){_RETIRED_OPTION}(?![\w-])"
    rf"|{_CLI_INVOCATION}(?!{_CONFIGS_LIST})(?:(?!infrahub-sync|```|\n\s*\n)[\s\S])*?(?<![\w-])--(?:name|diff)(?![\w-])"
)
# `login --name` names the account to sign in as (spec 022) and is a current option too.
_LOGIN = r"(?<![\w.-])infrahub-sync\s+login(?![\w-])"
_VALID_NAME_OPTION = re.compile(
    # A `configs list ... --name`, `schedules create ... --name`, `adapters list ... --name` or `login ... --name` invocation
    # on one line, or the section of one of these commands in the generated CLI reference, which
    # lists `--name` as an option bullet.
    rf"(?:{_CONFIGS_LIST}|{_SCHEDULES_CREATE}|{_ADAPTERS_LIST}|{_LOGIN})[^\n]*?(?<![\w-])--name(?![\w-])"
    r"|^#+ `infrahub-sync (?:configs list|schedules create|adapters list|login)`\n(?:(?!#)[^\n]*\n)*",
    re.MULTILINE,
)
# `events --run-id` filters events by run (spec 012) and is a current option. The retired
# `--run-id` of the earlier commands stays refused everywhere else.
_VALID_RUN_ID_OPTION = re.compile(
    r"(?<![\w-])events\s[^\n]*?(?<![\w-])--run-id(?![\w-])|^#+ `infrahub-sync events`\n(?:(?!#)[^\n]*\n)*",
    re.MULTILINE,
)


# `adapters install --source NAME --ref REFERENCE --directory PATH` names the directory of the
# repository of an adapter source (spec 031, T163) and is a current option. Only the token
# `--directory` is removed, and only on a line that invokes `adapters install` or inside the section
# of that command in the generated CLI reference: every other retired option on those lines and in
# that section stays refused, and so does the retired `--directory` everywhere else.
_DIRECTORY_TOKEN = re.compile(r"(?<![\w-])--directory(?![\w-])")
_ADAPTERS_INSTALL_LINE = re.compile(r"^[^\n]*(?<![\w-])adapters\s+install\s[^\n]*$", re.MULTILINE)
_ADAPTERS_INSTALL_SECTION = re.compile(r"^#+ `infrahub-sync adapters install`\n(?:(?!#)[^\n]*\n)*", re.MULTILINE)


def _without_install_directory(text: str) -> str:
    """Remove the token `--directory` from `adapters install` lines and from the section of that command."""

    def strip(match: re.Match[str]) -> str:
        return _DIRECTORY_TOKEN.sub("", match.group(0))

    return _ADAPTERS_INSTALL_LINE.sub(strip, _ADAPTERS_INSTALL_SECTION.sub(strip, text))


def _without_current_options(text: str) -> str:
    """Remove the current `configs list --name`, `login --name`, `events --run-id` and `adapters install --directory`."""
    return _without_install_directory(_VALID_RUN_ID_OPTION.sub("", _VALID_NAME_OPTION.sub("", text)))


# One row for every CLI consumer in envelope section 12. The HTTP details stay owned by
# tests/client/test_client.py; this matrix closes the command-to-client side of the boundary.
CLI_CLIENT_PARITY = (
    ("configs register PACKAGE", "register_config", "POST /configs"),
    ("configs version CONFIG_ID PACKAGE", "create_config_version", "POST /configs/{config_id}/versions"),
    ("configs list", "list_configs", "GET /configs"),
    ("configs show CONFIG_ID", "get_config", "GET /configs/{config_id}"),
    ("configs show CONFIG_ID --version VERSION", "get_config_version", "GET /configs/{config_id}/versions/{version}"),
    ("configs versions CONFIG_ID", "list_config_versions", "GET /configs/{config_id}/versions"),
    ("configs validate CONFIG_ID VERSION", "validate_config", "POST /configs/{config_id}/versions/{version}/validate"),
    ("configs check PACKAGE", "check_package", "POST /configs/validate"),
    ("plan", "plan", "POST /runs"),
    ("sync", "sync", "POST /runs"),
    ("verify RUN_ID", "verify", "POST /runs/{run_id}/verify"),
    ("runs list", "list_runs", "GET /runs"),
    ("runs list --all", "iter_runs", "GET /runs"),
    ("runs plan RUN_ID", "get_plan", "GET /runs/{run_id}/plan"),
    ("runs show RUN_ID", "get_run", "GET /runs/{run_id}"),
    ("runs results RUN_ID", "get_results", "GET /runs/{run_id}/results"),
    ("runs artifacts RUN_ID", "list_artifacts", "GET /runs/{run_id}/artifacts"),
    ("runs cancel RUN_ID", "cancel_run", "POST /runs/{run_id}/cancel"),
    ("whoami", "me", "GET /me"),
    ("apply RUN_ID", "apply", "POST /runs/{run_id}/apply"),
    ("apply RUN_ID failure evidence", "get_results", "GET /runs/{run_id}/results"),
    ("schedules create", "create_schedule", "POST /schedules"),
    ("schedules list", "list_schedules", "GET /schedules"),
    ("schedules list --all", "iter_schedules", "GET /schedules"),
    ("schedules show SCHEDULE", "get_schedule", "GET /schedules/{schedule_id}"),
    ("schedules change SCHEDULE", "change_schedule", "POST /schedules/{schedule_id}/change"),
    ("schedules pause SCHEDULE", "pause_schedule", "POST /schedules/{schedule_id}/pause"),
    ("schedules resume SCHEDULE", "resume_schedule", "POST /schedules/{schedule_id}/resume"),
    ("schedules delete SCHEDULE", "delete_schedule", "POST /schedules/{schedule_id}/delete"),
    ("schedules take-over SCHEDULE", "take_over_schedule", "POST /schedules/{schedule_id}/take-over"),
    ("events --schedule SCHEDULE", "iter_events", "GET /events"),
    ("login", "sign_in", "POST /auth/sign-in"),
    ("logout", "sign_out", "POST /auth/sign-out"),
    ("password", "change_password", "PUT /me/password"),
    ("tokens list", "list_tokens", "GET /me/tokens"),
    ("tokens create NAME", "create_token", "POST /me/tokens"),
    ("tokens delete TOKEN_ID", "delete_token", "DELETE /me/tokens/{token_id}"),
    ("accounts list", "list_accounts", "GET /accounts"),
    ("accounts create NAME", "create_account", "POST /accounts"),
    ("accounts set-password NAME", "set_account_password", "PUT /accounts/{name}/password"),
    ("accounts unlock NAME", "unlock_account", "POST /accounts/{name}/unlock"),
    ("accounts disable NAME", "set_account_disabled", "PATCH /accounts/{name}"),
    ("accounts enable NAME", "set_account_disabled", "PATCH /accounts/{name}"),
    ("accounts set-level NAME", "set_account_level", "PATCH /accounts/{name}"),
    ("accounts delete NAME", "delete_account", "DELETE /accounts/{name}"),
    ("accounts tokens NAME", "list_account_tokens", "GET /accounts/{name}/tokens"),
    ("accounts delete-token NAME TOKEN_ID", "delete_account_token", "DELETE /accounts/{name}/tokens/{token_id}"),
    ("credentials list", "iter_credentials", "GET /credentials"),
    ("credentials show NAME", "get_credential", "GET /credentials/{name}"),
    ("credentials create NAME", "create_credential", "POST /credentials"),
    ("credentials set NAME", "set_credential_value", "PUT /credentials/{name}/value"),
    ("credentials describe NAME TEXT", "set_credential_description", "PATCH /credentials/{name}"),
    ("credentials delete NAME", "delete_credential", "DELETE /credentials/{name}"),
    ("adapters list", "list_adapters", "GET /adapters"),
    ("adapters show NAME", "get_adapter", "GET /adapters/{name}"),
    ("adapters show NAME VERSION", "get_adapter_version", "GET /adapters/{name}/versions/{version}"),
    ("adapters history NAME", "adapter_history", "GET /adapters/{name}/history"),
    ("adapters install --file FILE", "install_adapter_file", "POST /adapters/install/file"),
    ("adapters install DIRECTORY", "install_adapter_source", "POST /adapters/install/source"),
    ("adapters install DIRECTORY", "get_adapter_build", "GET /adapter-builds/{build_job_id}"),
    ("adapters install --source NAME", "install_from_adapter_source", "POST /adapters/install/adapter-source"),
    ("adapters install --source NAME", "get_adapter_build", "GET /adapter-builds/{build_job_id}"),
    ("adapters build-status BUILD_JOB_ID", "get_adapter_build", "GET /adapter-builds/{build_job_id}"),
    ("adapters activate NAME VERSION", "activate_adapter", "POST /adapters/{name}/activate"),
    ("adapters remove NAME VERSION", "remove_adapter_version", "DELETE /adapters/{name}/versions/{version}"),
    ("configs convert PATH", "iter_adapters", "GET /adapters"),
    ("configs convert PATH", "get_adapter_version", "GET /adapters/{name}/versions/{version}"),
)


_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _help(*args: str) -> str:
    # Rich force-enables ANSI on CI runners, which splits option strings mid-token
    # and makes plain-text help assertions pass or fail vacuously.
    result = RUNNER.invoke(app, [*args, "--help"], env={"NO_COLOR": "1", "COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    return _ANSI.sub("", result.output)


def test_parity_matrix_is_exactly_the_accepted_cli_surface() -> None:
    assert [row[1] for row in CLI_CLIENT_PARITY] == [
        "register_config",
        "create_config_version",
        "list_configs",
        "get_config",
        "get_config_version",
        "list_config_versions",
        "validate_config",
        "check_package",
        "plan",
        "sync",
        "verify",
        "list_runs",
        "iter_runs",
        "get_plan",
        "get_run",
        "get_results",
        "list_artifacts",
        "cancel_run",
        "me",
        "apply",
        "get_results",
        "create_schedule",
        "list_schedules",
        "iter_schedules",
        "get_schedule",
        "change_schedule",
        "pause_schedule",
        "resume_schedule",
        "delete_schedule",
        "take_over_schedule",
        "iter_events",
        "sign_in",
        "sign_out",
        "change_password",
        "list_tokens",
        "create_token",
        "delete_token",
        "list_accounts",
        "create_account",
        "set_account_password",
        "unlock_account",
        "set_account_disabled",
        "set_account_disabled",
        "set_account_level",
        "delete_account",
        "list_account_tokens",
        "delete_account_token",
        "iter_credentials",
        "get_credential",
        "create_credential",
        "set_credential_value",
        "set_credential_description",
        "delete_credential",
        "list_adapters",
        "get_adapter",
        "get_adapter_version",
        "adapter_history",
        "install_adapter_file",
        "install_adapter_source",
        "get_adapter_build",
        "install_from_adapter_source",
        "get_adapter_build",
        "get_adapter_build",
        "activate_adapter",
        "remove_adapter_version",
        "iter_adapters",
        "get_adapter_version",
    ]
    assert all(callable(getattr(SyncClient, row[1])) for row in CLI_CLIENT_PARITY)


def test_root_help_closes_removed_commands_and_adds_resource_groups() -> None:
    help_text = _help()

    assert "configs" in help_text
    assert "runs" in help_text
    assert "schedules" in help_text
    assert "plan" in help_text
    assert "verify" in help_text
    assert "whoami" in help_text
    for command in ("login", "logout", "password", "tokens", "accounts", "credentials", "adapters"):
        assert command in help_text
    # `diff` is a hidden, deprecated alias of `plan`.
    assert "diff" not in help_text
    assert "sync" in help_text
    assert "apply" in help_text
    assert "generate" not in help_text
    assert "List all available SYNC projects" not in help_text
    assert "--api-token" not in help_text


def test_all_retired_local_execution_options_are_absent_from_live_command_help() -> None:
    help_text = "\n".join(
        (
            _help("plan"),
            _help("sync"),
            _help("apply"),
            _help("runs", "plan"),
            _help("configs", "register"),
        )
    )
    removed = {
        "--name",
        "--config-file",
        "--directory",
        "--adapter-path",
        "--product-cache-location",
        "--run-id",
        "--concurrent-load",
        "--full-extract",
        "--parallel",
        "--allow-rowcount-drop",
        "--continue-on-error",
        "--show-progress",
        "--diff",
        "--allow-destination-change",
        "--from-plan",
    }
    assert not (removed & set(help_text.split()))
    assert "--detail" in _help("runs", "plan")
    assert "--kind" in _help("runs", "plan")
    for command in ("show", "results", "list", "artifacts", "cancel"):
        assert command in _help("runs"), f"`runs {command}` is absent from the group's help"
    for command in ("create", "list", "show", "change", "pause", "resume", "delete", "take-over"):
        assert command in _help("schedules"), f"`schedules {command}` is absent from the group's help"


def test_cli_imports_only_the_shared_client_boundary() -> None:
    source = (ROOT / "infrahub_sync/cli.py").read_text(encoding="utf-8")

    assert "from infrahub_sync.client import" in source
    for forbidden in (
        "httpx",
        "Authorization",
        "Bearer ",
        "execute_run",
        "product_store",
        "get_potenda_from_instance",
        "InfrahubClientSync",
    ):
        assert forbidden not in source


def test_only_shared_client_constructs_sync_api_http_requests() -> None:
    constructors: list[Path] = []
    for path in (ROOT / "infrahub_sync").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        if "httpx.Client(" in source or "httpx.AsyncClient(" in source:
            constructors.append(path.relative_to(ROOT))

    # The Microsoft Graph adapter, which built its own client, left the Sync package (spec 031,
    # T071). The health checks call the Prefect server's `/health` and `/ready`, not the Sync API. The shared client serves
    # every route for accounts. The worker's credential client calls the one worker route, with
    # the worker token and its own retry and redaction rules (spec 027, research R6); its answer
    # holds values, so it does not pass through the shared client.
    assert sorted(constructors) == [
        Path("infrahub_sync/client/client.py"),
        Path("infrahub_sync/service/credential_client.py"),
        Path("infrahub_sync/service/health.py"),
    ]


def test_live_docs_and_examples_close_removed_cli_paths() -> None:
    files = [ROOT / "README.md"]
    files.extend(
        path for path in (ROOT / "docs/docs").rglob("*.mdx") if "release-notes" not in path.relative_to(ROOT).parts
    )
    files.extend((ROOT / "examples").rglob("*.md"))
    # Remove the valid `configs list --name`, `login --name` and `events --run-id` usages before the token check.
    text = _without_current_options("\n".join(path.read_text(encoding="utf-8") for path in files))
    removed_options = (
        "--name",
        "--config-file",
        "--directory",
        "--adapter-path",
        "--product-cache-location",
        "--run-id",
        "--concurrent-load",
        "--full-extract",
        "--parallel",
        "--allow-rowcount-drop",
        "--continue-on-error",
        "--show-progress",
        "--allow-destination-change",
        "--from-plan",
    )

    assert not [token for token in removed_options if token in text]

    source_files = []
    for pattern in ("*.yaml", "*.yml", "*.json", "*.py"):
        source_files.extend((ROOT / "examples").rglob(pattern))
    source_text = _without_current_options("\n".join(path.read_text(encoding="utf-8") for path in source_files))

    assert not [token for token in removed_options if token in source_text]


@pytest.mark.parametrize(
    ("snippet", "command_rejected"),
    [
        ("infrahub-sync adapters register netbox-1.5.0-py3-any.adapter.zip", True),
        ("an administrator registers one with `infrahub-sync adapters register <file>`", True),
        ("uv run infrahub-sync adapters register ./dist/netbox.adapter.zip", True),
        ("| `infrahub-sync adapters register FILE` | `POST /adapters` |", True),
        ("infrahub-sync adapters move netbox 1.5.0", True),
        ("infrahub-sync configs move-adapter CONFIG_ID 1.5.0", True),
        ("infrahub-sync adapters install --file netbox-1.5.0-py3-any.adapter.zip --reason fix", False),
        ("infrahub-sync adapters install ./netbox-acme --reason fix", False),
        ("infrahub-sync adapters activate netbox 1.4.0 --reason back", False),
        ("infrahub-sync adapters remove netbox 1.4.0 --reason old", False),
        ("`adapters register` is removed", False),
        ("infrahub-sync adapters registered-list", False),
    ],
)
def test_removed_command_rule_refuses_the_removed_adapter_commands(snippet: str, *, command_rejected: bool) -> None:
    assert (REMOVED_COMMAND.search(snippet) is not None) is command_rejected


@pytest.mark.parametrize(
    ("snippet", "command_rejected", "name_token_remains"),
    [
        ("uv run infrahub-sync configs list --name from-netbox", False, False),
        ("infrahub-sync configs list --limit 20 --name from-netbox", False, False),
        ("### `infrahub-sync configs list`\n\n* `--name <str>`: Only these.\n", False, False),
        ("infrahub-sync plan --config from-netbox --version 1", False, False),
        ("infrahub-sync sync --name from-netbox", True, True),
        ("infrahub-sync plan --name from-netbox", True, True),
        ("infrahub-sync configs show --name from-netbox", True, True),
        ("### `infrahub-sync configs show`\n\n* `--name <str>`: Removed.\n", False, True),
        ("infrahub-sync diff --config from-netbox --version 1", True, False),
        ("infrahub-sync schedules create --name nightly --config from-netbox --version 3", False, False),
        ("### `infrahub-sync schedules create`\n\n* `--name <str>`: Schedule name.\n", False, False),
        ("### `infrahub-sync schedules show`\n\n* `--name <str>`: Removed.\n", False, True),
        ("infrahub-sync login --name admin", False, False),
        ("uv run infrahub-sync login --name admin", False, False),
        ("docker login registry.example.net --name builder", False, True),
        ("### `infrahub-sync login`\n\n* `--name <str>`: Account name.\n", False, False),
        ("### `infrahub-sync logout`\n\n* `--name <str>`: Not an option.\n", False, True),
        ("infrahub-sync adapters list --name netbox --all", False, False),
        ("### `infrahub-sync adapters list`\n\n* `--name <str>`: One adapter.\n", False, False),
        ("infrahub-sync adapters show --name netbox", False, True),
        ("### `infrahub-sync adapters register`\n\n* `--name <str>`: Not an option.\n", True, True),
    ],
)
def test_removed_command_rule_exempts_only_configs_list_and_login_name(
    snippet: str, *, command_rejected: bool, name_token_remains: bool
) -> None:
    assert (REMOVED_COMMAND.search(snippet) is not None) is command_rejected
    assert ("--name" in _VALID_NAME_OPTION.sub("", snippet)) is name_token_remains


def test_active_sources_do_not_teach_removed_commands() -> None:
    files = [ROOT / "README.md", ROOT / "tests/test_generated_examples.py"]
    files.extend(
        path
        for path in (ROOT / "docs/docs").rglob("*")
        if path.suffix in {".md", ".mdx"} and "release-notes" not in path.relative_to(ROOT).parts
    )
    files.extend(
        path
        for path in (ROOT / "examples").rglob("*")
        if path.suffix in {".json", ".md", ".mdx", ".py", ".yaml", ".yml"}
    )
    files.extend((ROOT / "infrahub_sync/generator/templates").glob("*.j2"))

    offenders = {
        str(path.relative_to(ROOT)): match.group(0)
        for path in files
        if (
            match := REMOVED_COMMAND.search(
                _without_install_directory(_VALID_RUN_ID_OPTION.sub("", path.read_text(encoding="utf-8")))
            )
        )
        is not None
    }

    assert offenders == {}


@pytest.mark.parametrize(
    ("snippet", "run_id_token_remains"),
    [
        ("infrahub-sync events --run-id 20261106T1015-0123abcd", False),
        ("docker compose run --rm --no-deps -T cli events --type x --run-id RUN_ID", False),
        ("## `infrahub-sync events`\n\n* `--run-id <str>`: Only events about this run.\n", False),
        ("infrahub-sync plan --run-id 20261106T1015-0123abcd", True),
        ("infrahub-sync runs show --run-id 20261106T1015-0123abcd", True),
    ],
)
def test_the_removed_option_rule_exempts_only_events_run_id(snippet: str, *, run_id_token_remains: bool) -> None:
    assert ("--run-id" in _without_current_options(snippet)) is run_id_token_remains


def test_workflows_tasks_and_unreleased_changelog_do_not_invoke_removed_commands() -> None:
    files = list((ROOT / ".github").rglob("*.yml"))
    files.extend((ROOT / ".github").rglob("*.yaml"))
    files.extend((ROOT / "tasks").rglob("*.py"))
    files.extend(path for path in (ROOT / "scripts").rglob("*") if path.is_file())
    files.extend((ROOT / "changelog").glob("*.md"))

    offenders = {
        str(path.relative_to(ROOT)): match.group(0)
        for path in files
        if (match := REMOVED_COMMAND.search(_without_install_directory(path.read_text(encoding="utf-8")))) is not None
    }

    assert offenders == {}


def test_documented_example_packages_use_and_parse_the_registry_envelope() -> None:
    files = [ROOT / "README.md"]
    files.extend(path for path in (ROOT / "docs/docs").rglob("*.mdx") if "release-notes" not in path.parts)
    files.extend((ROOT / "examples").rglob("*.md"))
    text = "\n".join(path.read_text(encoding="utf-8") for path in files)
    bare_registration = re.compile(
        r"configs register(?:[ \t]*\\)?\s+(?:\"[^\"]*/config\.ya?ml\"|[^\s\\]+/config\.ya?ml)"
    )
    assert bare_registration.search(text) is None

    package_paths = sorted((ROOT / "examples").glob("*/package.yml"))
    assert package_paths
    for package_path in package_paths:
        relative_path = package_path.relative_to(ROOT).as_posix()
        assert relative_path in text
        package_document = yaml.safe_load(package_path.read_text(encoding="utf-8"))
        config_document = yaml.safe_load(package_path.with_name("config.yml").read_text(encoding="utf-8"))
        assert package_document["configuration"] == config_document
        ConfigurationPackage.model_validate(package_document)


def test_configuration_docs_describe_registered_worker_execution() -> None:
    config = " ".join((ROOT / "docs/docs/reference/config.mdx").read_text(encoding="utf-8").split())
    migration = " ".join((ROOT / "docs/docs/migrating-from-netbox-or-nautobot.mdx").read_text(encoding="utf-8").split())

    assert "register it with `infrahub-sync configs register`" in config
    assert "service worker resolves the registered configuration" in config
    assert "loads installed or pre-rendered adapter classes" in config
    assert "builds runtime models from the registered package" not in config
    assert "generated in the same folder" not in config
    assert "registers the `from-netbox` configuration package" in migration
    assert "generates the `from-netbox` sync code" not in migration


def test_netbox_tutorial_starts_and_authenticates_the_service_boundary() -> None:
    text = (ROOT / "docs/docs/tutorials/netbox-demo-to-infrahub.mdx").read_text(encoding="utf-8")

    required = (
        "uv sync --extra dev --extra prefect --extra service",
        "uv run invoke dev.start --infrahub-network infrahub_default",
        "INFRAHUB_SYNC_DEV_NETBOX_TOKEN",
        "INFRAHUB_SYNC_DEV_INFRAHUB_TOKEN",
        "uv run infrahub-sync credentials list",
        "INFRAHUB_SYNC_API_URL",
        "INFRAHUB_SYNC_API_TOKEN",
        "The worker gets both values from the Sync API",
        "netbox-token",
        "infrahub-token",
    )
    assert not [token for token in required if token not in text]


# The web interface manages stored credentials through the same routes as the CLI and the shared
# client. Each row is a credential operation of CLI_CLIENT_PARITY, the request in
# `frontend/src/api` that sends it, without whitespace, and the export that the Credentials page
# uses. The page views one credential in its row of the list, so `credentials show` has the row
# of `GET /credentials`.
WEB_CREDENTIAL_PARITY = (
    ("credentials list", "GET /credentials", 'fetchClient.GET("/credentials",', "credentialsQuery"),
    ("credentials show NAME", "GET /credentials", 'fetchClient.GET("/credentials",', "credentialsQuery"),
    ("credentials create NAME", "POST /credentials", 'fetchClient.POST("/credentials",', "createCredential"),
    (
        "credentials set NAME",
        "PUT /credentials/{name}/value",
        'fetchClient.PUT("/credentials/{name}/value",',
        "setCredentialValue",
    ),
    (
        "credentials describe NAME TEXT",
        "PATCH /credentials/{name}",
        '$api.useMutation("patch","/credentials/{name}"',
        "useDescribeCredential",
    ),
    (
        "credentials delete NAME",
        "DELETE /credentials/{name}",
        '$api.useMutation("delete","/credentials/{name}"',
        "useDeleteCredential",
    ),
)
_FRONTEND_SOURCE = ROOT / "frontend" / "src"
_GENERATED_FRONTEND_TYPES = "types.generated.ts"


def _frontend_sources(*parts: str) -> str:
    """Return the hand-written TypeScript under one directory of the web interface, without whitespace."""
    files = sorted(path for pattern in ("*.ts", "*.tsx") for path in _FRONTEND_SOURCE.joinpath(*parts).rglob(pattern))
    texts = (path.read_text(encoding="utf-8") for path in files if path.name != _GENERATED_FRONTEND_TYPES)
    return "".join("".join(text.split()) for text in texts)


def test_the_web_interface_matrix_holds_every_credential_command() -> None:
    commands = [row[0] for row in CLI_CLIENT_PARITY if row[0].startswith("credentials ")]

    assert [row[0] for row in WEB_CREDENTIAL_PARITY] == commands


@pytest.mark.parametrize(("command", "operation", "sent", "export"), WEB_CREDENTIAL_PARITY)
def test_the_web_interface_sends_each_credential_operation_and_the_page_uses_it(
    command: str, operation: str, sent: str, export: str
) -> None:
    del command, operation  # They name the row in the test identifier.

    assert sent in _frontend_sources("api")
    assert f"{export}(" in _frontend_sources("features", "credentials")


def test_the_web_interface_never_asks_for_a_credential_value() -> None:
    """Only the `worker` account reads values, on the worker routes; no page calls them."""
    assert '"/worker/' not in _frontend_sources()


@pytest.mark.parametrize(
    ("snippet", "directory_remains"),
    [
        ("infrahub-sync adapters install --source acme --ref v1.0.0 --directory adapters/acme --reason x", False),
        ("## `infrahub-sync adapters install`\n\n* `--directory <str>`: With --source: the directory.\n", False),
        ("infrahub-sync sync --directory examples/", True),
        ("infrahub-sync plan --name x --directory examples/", True),
        ("infrahub-sync adapters show netbox\ninfrahub-sync sync --directory examples/", True),
    ],
)
def test_only_adapters_install_keeps_the_directory_option(snippet: str, directory_remains: bool) -> None:  # noqa: FBT001
    assert ("--directory" in _without_current_options(snippet)) is directory_remains


_INSTALL_SECTION = (
    "### `infrahub-sync adapters install`\n\n"
    "**Options**:\n\n"
    "* `--directory <str>`: With --source: the directory of the repository.\n"
    "* `{option} <str>`: an option that an earlier release removed.\n"
    "* `--json`: Print the answer of the Sync API as JSON.\n"
)


@pytest.mark.parametrize(
    "option",
    [
        "--config-file",
        "--adapter-path",
        "--product-cache-location",
        "--from-plan",
        "--concurrent-load",
        "--full-extract",
        "--parallel",
        "--allow-rowcount-drop",
        "--continue-on-error",
        "--show-progress",
        "--allow-destination-change",
        "--run-id",
    ],
)
def test_another_retired_option_in_the_adapters_install_section_stays_refused(option: str) -> None:
    section = _INSTALL_SECTION.format(option=option)
    invocation = f"infrahub-sync adapters install --source acme --ref v1.0.0 --directory adapters/acme {option} x"

    for text in (section, invocation):
        kept = _without_current_options(text)
        # `--directory` is the one token that the exemption removes.
        assert "--directory" not in kept
        found = REMOVED_COMMAND.search(kept)
        assert found is not None
        assert found.group(0) == option
        assert REMOVED_COMMAND.search(_without_install_directory(text)) is not None
