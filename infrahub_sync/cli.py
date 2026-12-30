"""Command-line client for the Sync HTTP API."""

# One module keeps every command on the one Typer app and its shared client boundary.
# pylint: disable=too-many-lines

from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
import shlex
import sys
import tempfile
import unicodedata
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from enum import Enum
from functools import wraps
from math import isfinite
from pathlib import Path
from time import sleep
from typing import TYPE_CHECKING, Any, NoReturn, TypeVar, cast
from uuid import uuid4

import typer
import yaml
from pydantic import ValidationError

from infrahub_sync import cli_accounts, cli_adapters, cli_credentials, cli_session
from infrahub_sync.account_roles import permission_requirement
from infrahub_sync.adapter_files.declaration import INFRAHUB_ADAPTER_NAME, AdapterDeclarationError
from infrahub_sync.client import (
    APIError,
    ApplyRunRequest,
    AutomaticResumeResource,
    CancelRunRequest,
    ChangeScheduleRequest,
    ClientInputError,
    CompatibilityError,
    ConfigMutationRequest,
    ConfigsAPIError,
    ConfigurationCheckRequest,
    ConfigurationCheckResource,
    CreateRunRequest,
    CreateScheduleRequest,
    DestinationCheckFailedError,
    DestinationCheckPendingError,
    NotSyncAPIError,
    PlanResource,
    ProtocolError,
    RefusedFinding,
    RegisteredConfigurationResource,
    RegisteredVersionResource,
    ResumeRunRequest,
    RunResource,
    RunTerminalError,
    RunWaitTimeoutError,
    ScheduleActionRequest,
    ScheduleAdapterRefusalResource,
    ScheduleResource,
    SyncClient,
    SyncClientError,
    TransportError,
    ValidationFindingResource,
    ValidationReportResource,
    VerifyRunRequest,
)
from infrahub_sync.client.client import DESTINATION_CHECK_WAIT_SECONDS
from infrahub_sync.client.errors import (
    CONFIGURATION_NAME_IN_USE,
    DESTINATION_CHECK_LIMIT,
    configuration_name_in_use_message,
    destination_check_limit_message,
)
from infrahub_sync.client.models import (
    LOG_STAGES,
    MAX_FAILURE_CAUSE_TEXT,
    MAX_LIMIT,
    MAX_REPORT_LIMIT,
    MAX_START_LATE_SECONDS,
    MIN_START_LATE_SECONDS,
    RECOVERY_NEXT_ACTIONS,
    SCHEMA_CHANGED_NEXT_ACTION,
    ListPage,
    StageFailureResource,
    stage_failure_resource,
)
from infrahub_sync.configuration.conversion import (
    ConversionInputError,
    ConversionResult,
    NoteEntry,
    convert_v2_configuration,
    v2_destination_name,
    v2_source_name,
    visible_v2_variables,
)
from infrahub_sync.configuration.conversion_declarations import (
    ConversionDeclarations,
    NoSupportedAdapterVersionError,
    declarations_from_api,
    needs_declaration,
)
from infrahub_sync.configuration.conversion_report import next_step_lines, refusal_lines, report_lines
from infrahub_sync.configuration.removed_credential_format import (
    CREDENTIAL_FORMAT_REMOVED_MESSAGE,
    CREDENTIAL_FORMAT_REMOVED_REASON,
    STORED_VERSION_FORMAT_REMOVED_MESSAGE,
)
from infrahub_sync.configuration.runtime import destination_branch
from infrahub_sync.configuration.storage import UNSUPPORTED_STORE_MESSAGE, UNSUPPORTED_STORE_REASON
from infrahub_sync.demo import prepare as demo_prepare
from infrahub_sync.demo.errors import DemoError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

    from infrahub_sync.client.models import (
        AdapterVersionRefResource,
        ArtifactReferenceResource,
        ConfigurationSummaryResource,
        ConfigurationVersionReferenceResource,
        ConfigurationVersionResource,
        ConfigurationVersionSummaryResource,
        EventResource,
        PlanLastChangeResource,
        PlanOperationResource,
        PlanReportPageResource,
        PlanStepPart,
        PublicRunResource,
        RecoveryAction,
        RunLogLine,
        RunLogPage,
        RunReference,
        SideRead,
    )

_Resource = TypeVar("_Resource")

DEFAULT_WAIT_TIMEOUT = 30 * 60.0
DEFAULT_POLL_INTERVAL = 2.0
VERBOSITY_MAP = {"quiet": logging.WARNING, "default": logging.INFO, "verbose": logging.DEBUG}
# Shown in the `runs plan` summary when the saved plan names an owner: the import never
# changes an existing owner, so the owner setting covers only the values a run creates.
OWNER_SCOPE_NOTICE = "The owner setting applies only to values this run creates."
# Shown for an `updated_by` or `updated_at` Infrahub holds no value for.
NOT_RECORDED = "not recorded"
_REQUEST_ARG = "request"
_CONFIGURATION_ARG = "configuration"
# The client operation that `configs check` reports when the Sync API breaks the paging contract.
_CHECK_CONFIGURATION = "check_configuration"
_GET_ADAPTER_VERSION = "get_adapter_version"
_KIND_ARG = "kind"
_ACTION_ARG = "action"
_JSON_ARG = "json"
_SAMPLES_ARG = "samples"
_TYPE_ARG = "type"
_VERSION_ARG = "version"
_DIFF_DEPRECATION = "warning: 'diff' is deprecated, use 'plan'"
_LIMIT_HELP = f"Items per page, 1-{MAX_LIMIT}. The server default applies when omitted."
_ALL_HELP = "Read every page instead of only the first."
_CONFIG_HELP = "Configuration ID or name. The ID is tried first, then the name."
_SCHEDULE_HELP = "Schedule ID or name. The ID is tried first, then the name."
_WRITE_WHEN_LEFT_OUT_HELP = (
    "Turn on or off the left-out setting: when on, a run whose plan leaves out records writes the other records "
    "instead of stopping after the plan. Applies only to a schedule that writes to the default branch; the Sync "
    "API refuses it for branch review."
)
_PLAN_ONLY_HELP = "Each run saves a plan for review and writes nothing: no branch, no proposed change."
_WRITE_TO_DEFAULT_BRANCH_HELP = (
    "Write each run to the branch that a sync run of the configuration writes to, with no proposed change. "
    "Without this option each run writes to a new branch and opens a proposed change for review."
)
_WRITE_TARGET_CHANGE_HELP = (
    "Change where each run writes: to the branch that a sync run of the configuration writes to, or to a new "
    "branch with a proposed change for review."
)
# Characters a terminal acts on or a reader cannot see: every code point in the Unicode
# categories Cc (C0 and C1 controls, DEL), Cf (bidirectional overrides and isolates,
# zero-width characters, direction marks, soft hyphen, tag characters), Zl and Zp (line
# and paragraph separators). Each is rendered as a visible escape so a value from a source
# or the server cannot move the cursor, erase a line, hide text, or show a forged one.
_ESCAPED_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp"})
_READABLE_ESCAPES = {"\t": "\\t", "\n": "\\n", "\r": "\\r"}
# Characters that make an identity value ambiguous on a `key=value` line: `=` reads as another
# field, a parenthesis as a marker such as `(not executed)`, a quote as a value boundary, and a
# backslash as the escape character used inside the quotes.
_IDENTITY_DELIMITERS = frozenset("=\"'()\\")
# A peer is printed as its identity values separated by commas, between square brackets on a
# relationship line, so these characters are ambiguous in an identity value of a peer as well.
_PEER_DELIMITERS = _IDENTITY_DELIMITERS | frozenset(",[]")

app = typer.Typer(
    help="Synchronize registered configurations through the Sync API.",
    # A local variable of a command can hold a typed password or a token; a traceback shows none.
    pretty_exceptions_show_locals=False,
)
configs_app = typer.Typer(help="Register and inspect sync configurations.")
runs_app = typer.Typer(help="Inspect service-owned runs.")
schedules_app = typer.Typer(help="Start `sync` runs of a configuration version on a cron cadence.")
demo_app = typer.Typer(help="Prepare a Sync deployment and an Infrahub for a demo import.")
demo_prepare_app = typer.Typer(help="Load a demo's schema into Infrahub and register its configuration.")
demo_app.add_typer(demo_prepare_app, name="prepare")
app.add_typer(configs_app, name="configs")
app.add_typer(runs_app, name="runs")
app.add_typer(schedules_app, name="schedules")
app.add_typer(demo_app, name="demo")


class Verbosity(str, Enum):
    """Supported package logging levels for CLI calls."""

    quiet = "quiet"
    default = "default"
    verbose = "verbose"


def _setup_logging(level: int = logging.INFO) -> None:
    """Configure package logging for one CLI invocation."""
    package_logger = logging.getLogger("infrahub_sync")
    package_logger.setLevel(level)
    if not package_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s | %(name)s | %(message)s"))
        package_logger.addHandler(handler)


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    api_url: str | None = typer.Option(
        None,
        "--api-url",
        envvar="INFRAHUB_SYNC_API_URL",
        help=(
            "Address of the Sync service, for example http://127.0.0.1:8001. The client adds /api. "
            "Defaults to INFRAHUB_SYNC_API_URL."
        ),
    ),
    verbosity: Verbosity = typer.Option(Verbosity.default, "--verbosity", help="Log verbosity level."),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Shorthand for --verbosity verbose."),  # noqa: FBT003
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Shorthand for --verbosity quiet."),  # noqa: FBT003
) -> None:
    """Synchronize registered configurations through the Sync API."""
    if quiet:
        level = logging.WARNING
    elif verbose:
        level = logging.DEBUG
    else:
        level = VERBOSITY_MAP[verbosity.value]
    _setup_logging(level=level)
    ctx.ensure_object(dict)
    ctx.obj["api_url"] = api_url or ""
    _SAVED_SESSION.set(None)
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())


# The Sync API address and the token of the saved session that this command presents, or nothing
# when the command presents INFRAHUB_SYNC_API_TOKEN or an injected client. `_client_errors` reads
# it to remove a saved session that the Sync API refuses.
_SAVED_SESSION: ContextVar[tuple[str, str] | None] = ContextVar("_SAVED_SESSION", default=None)


def _api_url(ctx: typer.Context) -> str:
    ctx.ensure_object(dict)
    return cast("str", ctx.obj.get("api_url", ""))


def _keep_client(ctx: typer.Context, client: SyncClient) -> SyncClient:
    ctx.obj["client"] = client
    ctx.call_on_close(client.close)
    return client


def _client(ctx: typer.Context) -> SyncClient:
    """Return the injected client or construct the command's one shared HTTP boundary.

    The client presents INFRAHUB_SYNC_API_TOKEN when it is set and not empty, and the session
    file is then not read. Otherwise it presents the session that `login` saved for the address.
    """
    ctx.ensure_object(dict)
    injected = ctx.obj.get("client")
    if injected is not None:
        return cast("SyncClient", injected)
    api_url = _api_url(ctx)
    token = os.environ.get(cli_accounts.API_TOKEN_VARIABLE, "")
    saved = None if token else cli_session.read_session(api_url)
    client = SyncClient(api_url, token if saved is None else saved.token)
    if saved is not None:
        _SAVED_SESSION.set((api_url, saved.token))
    return _keep_client(ctx, client)


def _sign_in_client(ctx: typer.Context) -> SyncClient:
    """Return the injected client, or a client that holds no token, for `login`."""
    ctx.ensure_object(dict)
    injected = ctx.obj.get("client")
    if injected is not None:
        return cast("SyncClient", injected)
    return _keep_client(ctx, SyncClient.without_token(_api_url(ctx)))


def _session_client(ctx: typer.Context, token: str) -> SyncClient:
    """Return the injected client, or a client that presents a saved session token, for `logout`."""
    ctx.ensure_object(dict)
    injected = ctx.obj.get("client")
    if injected is not None:
        return cast("SyncClient", injected)
    return _keep_client(ctx, SyncClient(_api_url(ctx), token))


def _escape_character(character: str) -> str:
    if character in _READABLE_ESCAPES:
        return _READABLE_ESCAPES[character]
    if unicodedata.category(character) not in _ESCAPED_CATEGORIES:
        return character
    code = ord(character)
    if code <= 0xFF:
        return f"\\x{code:02x}"
    if code <= 0xFFFF:
        return f"\\u{code:04x}"
    return f"\\U{code:08x}"


def _display(value: object) -> str:
    """Render a value for a terminal with its control and invisible characters made visible.

    Only the display changes: the saved plan and every JSON rendering keep the real value.
    """
    text = str(value)
    if text.isascii() and text.isprintable():
        return text
    return "".join(map(_escape_character, text))


def _echo_fields(fields: tuple[tuple[str, object], ...], *, err: bool = False) -> None:
    for name, value in fields:
        if value is None:
            rendered = "<none>"
        elif isinstance(value, tuple):
            rendered = ",".join(str(item) for item in value)
        elif isinstance(value, bool):
            rendered = str(value).lower()
        else:
            rendered = str(value)
        typer.echo(f"{name}: {_display(rendered)}", err=err)


_CLIENT_INPUT_HINTS = {
    "service_url": (
        "set INFRAHUB_SYNC_API_URL or pass --api-url to the address of the Sync service, "
        "for example http://127.0.0.1:8001. The client adds /api."
    ),
    "token": "run infrahub-sync login, or set INFRAHUB_SYNC_API_TOKEN to a Sync API token",
}
_SESSION_REFUSED_HINT = "the Sync API no longer accepts the saved session, so it was removed; run infrahub-sync login"
_UNAUTHENTICATED = "unauthenticated"
_NOT_SYNC_API_HINT = (
    "Check INFRAHUB_SYNC_API_URL. It holds the address of the Sync service, without /api. "
    "The Sync service and the CLI must come from the same release."
)


def _error_fields(error: SyncClientError) -> tuple[str, tuple[tuple[str, object], ...]]:  # pylint: disable=too-many-branches  # one branch per error class
    """Render bounded error fields and the fixed store-refusal and address guidance."""
    if isinstance(error, ClientInputError):
        fields: tuple[tuple[str, object], ...] = (("argument", error.argument),)
        if error.argument in _CLIENT_INPUT_HINTS:
            fields = (*fields, ("hint", _CLIENT_INPUT_HINTS[error.argument]))
        result = "client-input", fields
    elif isinstance(error, CompatibilityError):
        result = (
            "compatibility",
            (
                ("server_version", error.server_version),
                ("api_versions", error.api_versions),
            ),
        )
    elif isinstance(error, ConfigsAPIError):
        result = (
            "configs-api",
            (
                ("status", error.status),
                ("code", error.code),
                ("family", error.family),
                ("reason", error.reason),
                ("mutation_id", error.mutation_id),
                # The findings of a sync configuration that validation refused, one line each, in the form
                # of the findings of `configs check` (spec 031, contracts/cli.md).
                *(("finding", _finding_text(finding)) for finding in error.findings),
            ),
        )
    elif isinstance(error, APIError):
        result = (
            "api",
            (
                ("status", error.status),
                ("code", error.code),
                ("run_id", error.run_id),
                ("mutation_id", error.mutation_id),
            ),
        )
    elif isinstance(error, DestinationCheckPendingError):
        result = (
            "destination-check-pending",
            (
                ("check_id", error.check_id),
                ("state", error.state),
                ("worker_seen", error.worker_seen),
            ),
        )
    elif isinstance(error, DestinationCheckFailedError):
        result = (
            "destination-check-failed",
            (
                ("check_id", error.check_id),
                ("failure", error.failure),
                ("detail", error.detail),
            ),
        )
    elif isinstance(error, RunWaitTimeoutError):
        result = (
            "run-wait-timeout",
            (
                ("run_id", error.run_id),
                ("phase", error.phase),
                ("outcome", error.outcome),
                ("execution_state", error.execution_state),
            ),
        )
    elif isinstance(error, RunTerminalError):
        result = (
            "run-terminal",
            (
                ("run_id", error.run_id),
                ("terminal_state", error.terminal_state),
                ("terminal_outcome", error.terminal_outcome),
                ("phase", error.phase),
                ("outcome", error.outcome),
            ),
        )
    elif isinstance(error, NotSyncAPIError):
        result = (
            "not-a-sync-api",
            (
                ("operation", error.operation),
                ("address", error.url),
                ("status", error.status),
                ("hint", _NOT_SYNC_API_HINT),
            ),
        )
    elif isinstance(error, ProtocolError):
        result = "protocol", (("operation", error.operation), ("status", error.status))
    elif isinstance(error, TransportError):
        result = "transport", (("operation", error.operation),)
    else:
        result = "sync-client", ()
    if (isinstance(error, ConfigsAPIError) and error.reason == UNSUPPORTED_STORE_REASON) or (
        isinstance(error, APIError) and error.code == UNSUPPORTED_STORE_REASON
    ):
        result = (result[0], (*result[1], ("message", UNSUPPORTED_STORE_MESSAGE)))
    return result[0], (
        *result[1],
        *_removed_format_message(error),
        *_name_in_use_message(error),
        *_check_limit_message(error),
        *_account_message(error),
        *cli_credentials.in_use_fields(error),
        *cli_credentials.refused_credential_fields(error),
        *cli_adapters.error_fields(error),
    )


def _removed_format_message(error: SyncClientError) -> tuple[tuple[str, object], ...]:
    """Return the fixed message of a refusal for the removed credential format, as one more error field.

    A refused registration says what replaces the format, and a refused run says to register a
    new version (spec 027, FR-021).
    """
    if isinstance(error, ConfigsAPIError) and error.reason == CREDENTIAL_FORMAT_REMOVED_REASON:
        return (("message", CREDENTIAL_FORMAT_REMOVED_MESSAGE),)
    if isinstance(error, APIError) and error.code == CREDENTIAL_FORMAT_REMOVED_REASON:
        return (("message", STORED_VERSION_FORMAT_REMOVED_MESSAGE),)
    return ()


def _configuration_with_the_name(error: SyncClientError) -> tuple[str, str] | None:
    """Return the ID and name of the configuration a ``configuration-name-in-use`` refusal names."""
    if not isinstance(error, APIError) or isinstance(error, ConfigsAPIError):
        return None
    if error.code != CONFIGURATION_NAME_IN_USE or error.details is None:
        return None
    config_id, name = error.details.get("config_id"), error.details.get("name")
    if not isinstance(config_id, str) or not isinstance(name, str):
        return None
    return config_id, name


def _name_in_use_message(error: SyncClientError) -> tuple[tuple[str, object], ...]:
    """Return the message of a refusal of a name that another configuration has, as one more field."""
    named = _configuration_with_the_name(error)
    return () if named is None else (("message", configuration_name_in_use_message(named[1], named[0])),)


def _check_limit_message(error: SyncClientError) -> tuple[tuple[str, object], ...]:
    """Return the message of a refusal of one more destination check of the account, as one more field."""
    if not isinstance(error, APIError) or error.code != DESTINATION_CHECK_LIMIT or error.details is None:
        return ()
    limit = error.details.get("limit")
    return (("message", destination_check_limit_message(limit)),) if isinstance(limit, int) else ()


def _account_message(error: SyncClientError) -> tuple[tuple[str, object], ...]:
    """Return the fixed message of a refusal of an account or credential route, as one more error field."""
    if not isinstance(error, APIError) or isinstance(error, ConfigsAPIError):
        return ()
    if error.required_permissions:
        return (("message", permission_requirement(error.required_permissions)),)
    if error.status == 403 and error.code == "forbidden" and error.details:
        permission = error.details.get("permission")
        if permission == "manage-credentials":
            return (("message", "this action requires the Credential Manager role or an administrator"),)
        if permission == "manage-adapters":
            return (("message", "this action requires the Adapter Manager role or an administrator"),)
    message = cli_accounts.error_message(error) or cli_credentials.error_message(error.status, error.code)
    return () if message is None else (("message", message),)


def _forget_refused_session(error: SyncClientError) -> None:
    """Remove the saved session that the Sync API refused, and print the `login` hint.

    Nothing is removed when the command presented INFRAHUB_SYNC_API_TOKEN, or when the file no
    longer holds the refused token, for example after a `login` that ran meanwhile.
    """
    saved = _SAVED_SESSION.get()
    if saved is None or not isinstance(error, APIError):
        return
    if error.status != 401 or error.code != _UNAUTHENTICATED:
        return
    address, token = saved
    try:
        removed = cli_session.remove_session(address, token=token)
    except OSError:
        removed = False
    if not removed:
        typer.echo("hint: the Sync API no longer accepts the saved session; run infrahub-sync login", err=True)
        return
    typer.echo(f"hint: {_SESSION_REFUSED_HINT}", err=True)


@contextmanager
def _client_errors(hint: Callable[[SyncClientError], str | None] | None = None) -> Iterator[None]:
    """Map the closed client error taxonomy to stable CLI exit behavior.

    ``hint`` returns a line that says what to do next about the error, or nothing.
    """
    try:
        yield
    except SyncClientError as error:
        code = _echo_client_error(error)
        next_step = None if hint is None else hint(error)
        if next_step is not None:
            typer.echo(_display(f"hint: {next_step}"), err=True)
        _forget_refused_session(error)
        raise typer.Exit(code) from None


def _echo_client_error(error: SyncClientError) -> int:
    """Print a client error's label and bounded fields; return the exit code for it."""
    label, fields = _error_fields(error)
    typer.echo(f"error: {label}", err=True)
    _echo_fields(fields, err=True)
    # A destination check that did not end before the wait exits 2: the check identifier reads it later.
    return 2 if isinstance(error, (ClientInputError, DestinationCheckPendingError)) else 1


def _request(model: type[Any], **values: object) -> Any:
    try:
        return model(**values)
    except ValidationError:
        raise ClientInputError(_REQUEST_ARG) from None


def _configuration(path: Path) -> dict[str, Any]:
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    # `ValueError` covers a decode error and a date the YAML parser cannot build, such as
    # `2024-13-45`; the Sync API refuses the same document as `invalid_configuration`.
    except (OSError, ValueError, RecursionError, yaml.YAMLError):
        raise ClientInputError(_CONFIGURATION_ARG) from None
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value) or _contains_itself(value):
        raise ClientInputError(_CONFIGURATION_ARG)
    return cast("dict[str, Any]", value)


def _contains_itself(value: object) -> bool:
    """Return whether a parsed YAML value holds itself, through an alias to an enclosing node.

    Such a value, for example `a: &x [*x]`, has no JSON form. The walk does not recurse, and it
    visits each mapping or list once, so a value that uses one alias in many places stays cheap.
    """
    on_path: set[int] = set()
    finished: set[int] = set()
    stack: list[tuple[object, Iterator[object]]] = []
    end = object()

    def enter(item: object) -> bool:
        """Start the walk of one mapping or list; return whether it encloses the current position."""
        if type(item) is dict:  # pylint: disable=unidiomatic-typecheck
            children: Iterator[object] = iter(cast("dict[object, object]", item).values())
        elif type(item) is list:  # pylint: disable=unidiomatic-typecheck
            children = iter(cast("list[object]", item))
        else:
            return False
        if id(item) in on_path:
            return True
        if id(item) not in finished:
            on_path.add(id(item))
            stack.append((item, children))
        return False

    enter(value)
    while stack:
        item, children = stack[-1]
        child = next(children, end)
        if child is end:
            stack.pop()
            on_path.discard(id(item))
            finished.add(id(item))
        elif enter(child):
            return True
    return False


def _idempotency_key(explicit: str | None) -> str:
    return explicit if explicit is not None else uuid4().hex


def _positive_duration(value: float, argument: str) -> None:
    if not isfinite(value) or value <= 0:
        raise ClientInputError(argument)


def _echo_idempotency_key(key: str) -> None:
    # The key is emitted before I/O so an uncertain transport result can be retried deliberately.
    _echo_fields((("idempotency_key", key),))


def _stdin_is_interactive() -> bool:
    """Report whether a person can answer a confirmation prompt on standard input."""
    return sys.stdin.isatty()


_COMMAND_SUPPORT = cli_accounts.CommandSupport(
    client=_client,
    sign_in_client=_sign_in_client,
    session_client=_session_client,
    api_url=_api_url,
    client_errors=_client_errors,
    echo_fields=_echo_fields,
    display=_display,
    # Looked up at each call, so a test that replaces the function is honored.
    stdin_is_interactive=lambda: _stdin_is_interactive(),  # noqa: PLW0108  # pylint: disable=unnecessary-lambda
)
cli_accounts.register(app, _COMMAND_SUPPORT)
cli_credentials.register(app, _COMMAND_SUPPORT)
cli_adapters.register(app, _COMMAND_SUPPORT)


def _is_not_found(error: SyncClientError) -> bool:
    return isinstance(error, APIError) and error.status == 404


def _resolve_config(
    client: SyncClient, value: str, *, not_found_hint: str | None = None
) -> ConfigurationSummaryResource:
    """Resolve a configuration ID or name, trying the ID first.

    A value that is both one configuration's ID and another's name resolves to the ID.
    ``not_found_hint`` is printed after the error when nothing matches.
    """
    try:
        return client.get_config(value)
    except ClientInputError:
        # The value cannot be an identifier, so it can only be a name.
        pass
    except APIError as error:
        if not _is_not_found(error):
            raise
    matches = list(client.iter_configs(name=value))
    if len(matches) == 1:
        return matches[0]
    if matches:
        typer.echo(_display(f"error: name '{value}' matches several configurations:"), err=True)
        for match in matches:
            typer.echo(_display(match.config_id), err=True)
    else:
        typer.echo(_display(f"error: no configuration has the id or name '{value}'"), err=True)
        if not_found_hint is not None:
            typer.echo(_display(not_found_hint), err=True)
    raise typer.Exit(2)


def _config_id(ctx: typer.Context, value: str) -> str:
    return _resolve_config(_client(ctx), value).config_id


def _echo_more(noun: str, next_cursor: str | None) -> None:
    # On stderr, so the rows on stdout stay the complete answer to read or parse.
    if next_cursor is not None:
        typer.echo(f"more {noun}: rerun with --all, or --limit up to {MAX_LIMIT}", err=True)


def _echo_list(
    noun: str,
    *,
    all_pages: bool,
    every_item: Callable[[], Iterable[_Resource]],
    first_page: Callable[[], ListPage[_Resource]],
    write: Callable[[Iterable[_Resource]], None],
) -> None:
    """Write every item with ``--all``, else the first page and a note when more follow."""
    if all_pages:
        write(every_item())
        return
    page = first_page()
    write(page.items)
    _echo_more(noun, page.next_cursor)


def _echo_rows(resources: Iterable[_Resource], row: Callable[[_Resource], str]) -> None:
    for resource in resources:
        typer.echo(row(resource))


def _echo_blocks(resources: Iterable[_Resource], echo: Callable[[_Resource], None]) -> None:
    for index, resource in enumerate(resources):
        if index:
            typer.echo("")
        echo(resource)


def _adapter_versions(*adapters: AdapterVersionRefResource | None) -> str | None:
    """Describe adapter versions as `<name> <version>`, separated by commas, or `None` for none."""
    named = [f"{adapter.name} {adapter.version}" for adapter in adapters if adapter is not None]
    return ", ".join(named) or None


def _echo_config_summary(resource: ConfigurationSummaryResource) -> None:
    _echo_fields(
        (
            ("config_id", resource.config_id),
            ("name", resource.name),
            ("latest_version", resource.latest_version),
            ("created_at", resource.created_at.isoformat()),
            # The active version of the adapter that the source names (spec 031). <none> for a
            # source that names the Infrahub adapter, and for an adapter with no active version.
            ("adapter", _adapter_versions(resource.adapter)),
        )
    )


def _run_reference(reference: RunReference | None, *, applied: bool = False) -> str | None:
    """Describe one run reference; an applied run shows when its apply finished, not when it was planned."""
    if reference is None:
        return None
    if applied:
        when = "-" if reference.finished_at is None else reference.finished_at.isoformat()
        timestamp = f"finished_at={when}"
    else:
        timestamp = f"started_at={reference.started_at.isoformat()}"
    return f"{reference.run_id} phase={reference.phase} outcome={reference.outcome or '-'} {timestamp}"


def _echo_config_version_summary(resource: ConfigurationVersionSummaryResource) -> None:
    _echo_fields(
        (
            ("config_id", resource.config_id),
            ("registry_version", resource.registry_version),
            ("configuration_checksum", resource.configuration_checksum),
            ("created_at", resource.created_at.isoformat()),
            ("registered_by", resource.registered_by),
            ("registration_reason", resource.registration_reason),
            ("registered_without_validation", resource.registered_without_validation),
            ("validated_with", _adapter_versions(*resource.validated_with)),
            ("latest_run", _run_reference(resource.latest_run)),
            ("latest_applied_run", _run_reference(resource.latest_applied_run, applied=True)),
        )
    )


def _echo_config_version_reference(
    resource: ConfigurationVersionReferenceResource | ConfigurationVersionResource,
) -> None:
    _echo_fields(
        (
            ("config_id", resource.config_id),
            ("registry_version", resource.registry_version),
            ("configuration_checksum", resource.configuration_checksum),
            ("created_at", resource.created_at.isoformat()),
            ("registered_without_validation", resource.registered_without_validation),
            # Each adapter version that the configuration version was validated with (spec 031).
            ("validated_with", _adapter_versions(*resource.validated_with)),
        )
    )


def _echo_config_version(resource: ConfigurationVersionResource) -> None:
    _echo_config_version_reference(resource)
    _echo_fields((("declared_content", json.dumps(resource.declared_content, sort_keys=True, separators=(",", ":"))),))


def _echo_registered_config(resource: RegisteredConfigurationResource) -> None:
    # The registration response names the version by checksum only (spec 007 FR-038).
    _echo_config_summary(resource.configuration)
    _echo_config_version_reference(resource.version)


def _echo_registered_version(resource: RegisteredVersionResource) -> None:
    _echo_config_version_reference(resource.version)
    _echo_fields((("created", resource.created),))


def _echo_validation(resource: ValidationReportResource) -> None:
    _echo_fields(
        (
            ("config_id", resource.config_id),
            ("registry_version", resource.registry_version),
            ("configuration_checksum", resource.configuration_checksum),
            ("destination_schema_fingerprint", resource.destination_schema_fingerprint),
            ("offset", resource.offset),
            ("limit", resource.limit),
            ("total_findings", resource.total_findings),
            ("next_offset", resource.next_offset),
        )
    )
    _echo_findings(resource)


def _echo_configuration_check(resource: ConfigurationCheckResource) -> None:
    """Print the check of an unregistered sync configuration as `configs validate` prints a version, with the read outcome."""
    _echo_fields(
        (
            ("configuration_checksum", resource.configuration_checksum),
            ("destination_read", resource.destination_read),
            ("destination_schema_fingerprint", resource.destination_schema_fingerprint),
            ("offset", resource.offset),
            ("limit", resource.limit),
            ("total_findings", resource.total_findings),
            ("next_offset", resource.next_offset),
        )
    )
    _echo_findings(resource)


def _finding_text(finding: ValidationFindingResource | RefusedFinding) -> str:
    """Return one finding as the line `finding:` prints it, without the label."""
    return f"code={finding.code} severity={finding.severity} location={finding.location} message={finding.message}"


def _echo_findings(resource: ValidationReportResource | ConfigurationCheckResource) -> None:
    for finding in resource.findings:
        typer.echo(_display(f"finding: {_finding_text(finding)}"))


@configs_app.command("register")
def configs_register(
    ctx: typer.Context,
    configuration: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    reason: str | None = typer.Option(None, "--reason", help="Optional audit reason for the mutation."),
    idempotency_key: str | None = typer.Option(
        None,
        "--idempotency-key",
        help="Retry key. A new key is generated and printed when omitted.",
    ),
) -> None:
    """Register a JSON or YAML sync configuration.

    The name of the sync configuration must not be the name of another configuration. A refusal prints the
    command that adds the sync configuration as a new version of that configuration instead.
    """

    def add_as_a_version(error: SyncClientError) -> str | None:
        named = _configuration_with_the_name(error)
        if named is None:
            return None
        return f"infrahub-sync configs version {shlex.quote(named[0])} {shlex.quote(str(configuration))}"

    with _client_errors(hint=add_as_a_version):
        key = _idempotency_key(idempotency_key)
        _echo_idempotency_key(key)
        request = cast(
            "ConfigMutationRequest",
            _request(ConfigMutationRequest, configuration=_configuration(configuration), reason=reason),
        )
        _echo_registered_config(_client(ctx).register_config(request, key))


@configs_app.command("version")
def configs_version(
    ctx: typer.Context,
    config: str = typer.Argument(..., metavar="CONFIG", help=_CONFIG_HELP),
    configuration: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    reason: str | None = typer.Option(None, "--reason", help="Optional audit reason for the mutation."),
    idempotency_key: str | None = typer.Option(
        None,
        "--idempotency-key",
        help=(
            "Retry key. A new key is generated and printed when omitted. Retry with the printed "
            "configuration ID: the name follows the newest version, so it can change."
        ),
    ),
) -> None:
    """Create the next immutable version of a registered configuration."""
    with _client_errors():
        request = cast(
            "ConfigMutationRequest",
            _request(ConfigMutationRequest, configuration=_configuration(configuration), reason=reason),
        )
        # The name follows the newest version's sync configuration, so a first attempt that registered a
        # sync configuration with a new name leaves the old name unresolvable. The config_id is printed
        # with the key, before the mutation, so a retry can name the configuration by it.
        hint = (
            None
            if idempotency_key is None
            else "hint: retry with the config_id printed by the first attempt; "
            "the name follows the newest version and can change"
        )
        config_id = _resolve_config(_client(ctx), config, not_found_hint=hint).config_id
        key = _idempotency_key(idempotency_key)
        _echo_fields((("config_id", config_id),))
        _echo_idempotency_key(key)
        _echo_registered_version(_client(ctx).create_config_version(config_id, request, key))


@configs_app.command("list")
def configs_list(
    ctx: typer.Context,
    name: str | None = typer.Option(None, "--name", help="Only configurations with this exact name."),
    limit: int | None = typer.Option(None, "--limit", min=1, max=MAX_LIMIT, help=_LIMIT_HELP),
    all_pages: bool = typer.Option(False, "--all", help=_ALL_HELP),  # noqa: FBT003
) -> None:
    """List registered configurations, newest first."""
    with _client_errors():
        client = _client(ctx)
        _echo_list(
            "configurations",
            all_pages=all_pages,
            every_item=lambda: client.iter_configs(name=name, limit=limit),
            first_page=lambda: client.list_configs(name=name, limit=limit),
            write=lambda items: _echo_blocks(items, _echo_config_summary),
        )


@configs_app.command("show")
def configs_show(
    ctx: typer.Context,
    config: str = typer.Argument(..., metavar="CONFIG", help=_CONFIG_HELP),
    version: int | None = typer.Option(None, "--version", help="Show one immutable registry version."),
) -> None:
    """Show a configuration or one of its versions."""
    with _client_errors():
        resource = _resolve_config(_client(ctx), config)
        if version is None:
            _echo_config_summary(resource)
        else:
            _echo_config_version(_client(ctx).get_config_version(resource.config_id, version))


@configs_app.command("versions")
def configs_versions(
    ctx: typer.Context,
    config: str = typer.Argument(..., metavar="CONFIG", help=_CONFIG_HELP),
    limit: int | None = typer.Option(None, "--limit", min=1, max=MAX_LIMIT, help=_LIMIT_HELP),
    all_pages: bool = typer.Option(False, "--all", help=_ALL_HELP),  # noqa: FBT003
) -> None:
    """List a configuration's versions, newest first, with each version's latest run and latest applied run."""
    with _client_errors():
        client = _client(ctx)
        config_id = _config_id(ctx, config)
        _echo_list(
            "versions",
            all_pages=all_pages,
            every_item=lambda: client.iter_config_versions(config_id, limit=limit),
            first_page=lambda: client.list_config_versions(config_id, limit=limit),
            write=lambda items: _echo_blocks(items, _echo_config_version_summary),
        )


@configs_app.command("validate")
def configs_validate(
    ctx: typer.Context,
    config: str = typer.Argument(..., metavar="CONFIG", help=_CONFIG_HELP),
    version: int = typer.Argument(...),
    *,
    offset: int = typer.Option(0, "--offset", help="Finding offset."),
    limit: int = typer.Option(256, "--limit", help="Maximum findings to return."),
    branch: str | None = typer.Option(
        None,
        "--branch",
        help=(
            "Also check the mapping and the import account's permissions against this Infrahub "
            "branch. A sync worker reads the destination with its stored credential. Exits 1 when a finding on "
            "the returned page is an error; read every page with --offset to check them all."
        ),
    ),
    destination: bool = typer.Option(
        False,  # noqa: FBT003
        "--destination",
        help=(
            "Also check the mapping against the destination schema, for any destination. A sync worker reads "
            "the destination; required for a destination without branches."
        ),
    ),
    wait_seconds: float = typer.Option(
        DESTINATION_CHECK_WAIT_SECONDS,
        "--wait-seconds",
        min=1,
        help=(
            "How long to wait for the sync worker that reads the destination. When the wait ends first, the "
            "command prints the check identifier and exits 2."
        ),
    ),
) -> None:
    """Validate a registered configuration version."""
    with _client_errors():
        config_id = _config_id(ctx, config)
        if branch is None and not destination:
            _echo_validation(_client(ctx).validate_config(config_id, version, offset=offset, limit=limit))
            return
        report = _client(ctx).validate_config(
            config_id,
            version,
            offset=offset,
            limit=limit,
            branch=branch,
            destination=destination,
            wait_seconds=wait_seconds,
        )
        _echo_validation(report)
    # contracts/cli.md (spec 007): with a branch, an error finding on the page exits 1.
    if any(finding.severity == "error" for finding in report.findings):
        raise typer.Exit(code=1)


# --- configs convert: reads the source adapter's declaration from the Sync API or a file ------


def _stdin_is_terminal() -> bool:
    """Return whether standard input is a terminal; tests replace this to cover both paths."""
    return sys.stdin.isatty()


def _echo_lines(lines: list[str], *, err: bool = False) -> None:
    for line in lines:
        typer.echo(_display(line), err=err)


def _convert_fail(message: str, code: int) -> NoReturn:
    """Print ``message`` to standard error and stop with exit status ``code``."""
    typer.echo(_display(message), err=True)
    raise typer.Exit(code)


def _read_v2_configuration(path: Path) -> object:
    """Read and parse ``path``; a YAML error names only the line and column (research R9)."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        _convert_fail(f"error: cannot read {path}", 2)
    try:
        return yaml.safe_load(text)
    except yaml.MarkedYAMLError as error:
        # The problem text can quote the failing token, which may be a credential.
        mark = error.problem_mark or error.context_mark
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark is not None else ""
        _convert_fail(f"error: {path.name} is not valid YAML{where}", 2)
    except yaml.YAMLError:
        _convert_fail(f"error: {path.name} is not valid YAML", 2)


class _ConfigurationDumper(yaml.SafeDumper):
    """Write every value in full: a YAML anchor in config.yml does not become ``&id001`` in the sync configuration."""

    def ignore_aliases(self, data: Any) -> bool:  # noqa: ARG002 - PyYAML's signature.
        return True


def _create_exclusively(output: Path, text: str) -> None:
    """Create ``output`` with ``text``, failing with ``FileExistsError`` when it exists.

    A write that fails removes the file it created, so no partial sync configuration is left behind.
    """
    handle = output.open("x", encoding="utf-8")
    try:
        with handle:
            handle.write(text)
    except OSError:
        output.unlink(missing_ok=True)
        raise


def _write_configuration(output: Path, sync_configuration: Mapping[str, Any], *, replace: bool) -> None:
    """Write through a temporary file in the target directory, then move it in place (research R8).

    With ``replace``, the move is a rename that replaces ``output``. Without it, the move is a
    hard link, which fails with ``FileExistsError`` when ``output`` was created after the
    command checked for it, for example while the question waited for an answer. On a file
    system without hard links, the file is created exclusively instead, which keeps that rule.
    """
    text = yaml.dump(
        dict(sync_configuration),
        Dumper=_ConfigurationDumper,
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=True,
    )
    handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 - closed before the move below.
        "w", encoding="utf-8", dir=output.parent, prefix=f".{output.name}.", suffix=".tmp", delete=False
    )
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(text)
        temporary.chmod(0o644)
        if replace:
            temporary.replace(output)
        else:
            try:
                os.link(temporary, output)
            except FileExistsError:
                raise
            except OSError:
                _create_exclusively(output, text)
    finally:
        temporary.unlink(missing_ok=True)


def _is_same_file(first: Path, second: Path) -> bool:
    """Return whether two paths name the same file; a path that does not exist names none."""
    try:
        return first.samefile(second)
    except OSError:
        return False


def _with_live_schema(
    path: Path, result: ConversionResult, declarations: ConversionDeclarations
) -> tuple[ConversionResult, Mapping[str, Any]]:
    """Fill IP namespaces from the live Infrahub schema; a filled sync configuration that fails a check is refused."""
    # Imported here: the schema reader pulls in the Infrahub SDK, which no other convert path needs.
    # pylint: disable-next=import-outside-toplevel
    from infrahub_sync.configuration.conversion_live_schema import with_live_schema

    filled = with_live_schema(result, declarations=declarations)
    if filled.sync_configuration is None:
        _echo_lines(refusal_lines(path.name, filled.refusals), err=True)
        raise typer.Exit(1)
    return filled, filled.sync_configuration


def _live_schema_result(
    path: Path, result: ConversionResult, declarations: ConversionDeclarations, destination_name: str
) -> tuple[ConversionResult, Mapping[str, Any]]:
    """Apply --live-schema: fill IP namespaces for an Infrahub destination, or note that it does nothing.

    The schema of a destination other than Infrahub is checked at the first plan (spec 036, FR-021).
    """
    if destination_name == INFRAHUB_ADAPTER_NAME:
        return _with_live_schema(path, result, declarations)
    note = NoteEntry(
        f"--live-schema reads only the schema of an Infrahub destination; "
        f"the {destination_name} schema is checked at the first plan"
    )
    noted = dataclasses.replace(result, notes=(*result.notes, note))
    return noted, cast("Mapping[str, Any]", noted.sync_configuration)


def _v2_adapters(path: Path, data: object) -> tuple[str, str]:
    """Return the source and destination adapter names of a v1 or v2 configuration; other input exits 2."""
    try:
        return v2_source_name(data), v2_destination_name(data)
    except ConversionInputError as error:
        _convert_fail(f"error: {path.name} cannot be converted: {error}", 2)


def _conversion_declarations(ctx: typer.Context, source_name: str, destination_name: str) -> ConversionDeclarations:
    """Return the declarations that the conversion reads (spec 031, research R18; spec 036, FR-021).

    The declarations of the source adapter and of the destination adapter come from the Sync API,
    except for the adapters that are part of Sync: their declarations always come from the Sync
    package (FR-022b). A configuration with no other adapter needs no Sync API.
    """
    read = [name for name in dict.fromkeys((source_name, destination_name)) if needs_declaration(name)]
    if not read:
        return ConversionDeclarations()
    adapters = (
        f"declaration of the {read[0]} adapter"
        if len(read) == 1
        else (f"declarations of the {read[0]} and {read[1]} adapters")
    )
    hint = f"configs convert reads the {adapters} from the Sync API"
    with _client_errors(hint=lambda _: hint):
        client = _client(ctx)
        try:
            return declarations_from_api(client, source_name, destination=destination_name)
        except AdapterDeclarationError:
            raise ProtocolError(_GET_ADAPTER_VERSION) from None
        except NoSupportedAdapterVersionError as error:
            _convert_fail(f"error: {error}", 1)


@configs_app.command("check")
def configs_check(
    ctx: typer.Context,
    configuration: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    *,
    offset: int = typer.Option(0, "--offset", help="Finding offset."),
    limit: int = typer.Option(256, "--limit", help="Maximum findings to return."),
    branch: str | None = typer.Option(
        None,
        "--branch",
        help=(
            "Also check the mapping and the import account's permissions against this Infrahub "
            "branch. A sync worker reads the destination with its stored credential; `destination_read` says "
            "whether the branch's schema was read."
        ),
    ),
    destination: bool = typer.Option(
        False,  # noqa: FBT003
        "--destination",
        help=(
            "Also check the mapping against the destination schema, for any destination. A sync worker reads "
            "the destination; required for a destination without branches."
        ),
    ),
    wait_seconds: float = typer.Option(
        DESTINATION_CHECK_WAIT_SECONDS,
        "--wait-seconds",
        min=1,
        help=(
            "How long to wait for the sync worker that reads the destination. When the wait ends first, the "
            "command prints the check identifier and exits 2."
        ),
    ),
) -> None:
    """Validate a JSON or YAML sync configuration without registering it.

    Prints the requested page of findings. Exits 1 when any page has an error finding: when the
    printed page has none, the command reads the following pages until it finds one or reaches
    the end. A warning does not change the exit code.
    """
    with _client_errors():
        request = cast(
            "ConfigurationCheckRequest",
            _request(ConfigurationCheckRequest, configuration=_configuration(configuration)),
        )
        client = _client(ctx)
        check_id: str | None = None
        if branch is None and not destination:
            report = client.check_configuration(request, offset=offset, limit=limit)
        else:
            # Spec 036, FR-022: one destination check job; its later pages are read from the job.
            check_id = client.start_configuration_check(
                request, offset=offset, limit=limit, branch=branch, destination=destination
            ).check_id
            report = _finished_configuration_check(client, check_id, wait_seconds)
        _echo_configuration_check(report)
        # contracts/sync-api.md (spec 025, decision D-10): an error finding exits 1, on whichever
        # page it is, so `configs check pkg && configs register pkg` never registers one.
        page, page_offset = report, offset
        while not _has_error_finding(page) and page.next_offset is not None:
            # A `next_offset` that does not move forward would read the same page forever.
            if page.next_offset <= page_offset:
                raise ProtocolError(_CHECK_CONFIGURATION)
            page_offset = page.next_offset
            page = (
                client.check_configuration(request, offset=page_offset, limit=limit)
                if check_id is None
                else _configuration_check_page(client, check_id, page_offset, limit)
            )
    if _has_error_finding(page):
        if page is not report:
            typer.echo(f"error findings start on a later page: run again with --offset {page.offset}", err=True)
        raise typer.Exit(code=1)


def _finished_configuration_check(client: SyncClient, check_id: str, wait_seconds: float) -> ConfigurationCheckResource:
    """Wait for the destination check job of a sync configuration and return the first page of its result.

    Raises:
        DestinationCheckPendingError: the job did not end before the wait ended.
        DestinationCheckFailedError: the job ended without a result.
    """
    latest = client.wait_for_destination_check(check_id, wait_seconds=wait_seconds)
    if latest.state == "failed":
        raise DestinationCheckFailedError(check_id, failure=latest.failure or "internal_error", detail=latest.message)
    if latest.state != "done" or latest.configuration_check is None:
        raise DestinationCheckPendingError(check_id, state=latest.state, worker_seen=latest.worker_seen)
    return latest.configuration_check


def _configuration_check_page(client: SyncClient, check_id: str, offset: int, limit: int) -> ConfigurationCheckResource:
    """Return one page of the findings of a finished destination check job."""
    page = client.read_destination_check(check_id, offset=offset, limit=limit).configuration_check
    if page is None:
        raise ProtocolError(_CHECK_CONFIGURATION)
    return page


def _has_error_finding(report: ConfigurationCheckResource) -> bool:
    """Return whether one page of a sync configuration check holds an `error` finding."""
    return any(finding.severity == "error" for finding in report.findings)


@configs_app.command("convert")
def configs_convert(  # pylint: disable=too-many-arguments
    ctx: typer.Context,
    path: Path = typer.Argument(..., help="The v1 or v2 config.yml to read."),
    *,
    output: Path | None = typer.Option(
        None, "--output", help="Where to write the sync configuration. Defaults to sync-configuration.yml next to PATH."
    ),
    force: bool = typer.Option(False, "--force", help="Replace an existing output file."),  # noqa: FBT003
    yes: bool = typer.Option(False, "--yes", help="Write without asking."),  # noqa: FBT003
    source_url: str | None = typer.Option(
        None, "--source-url", help="The source address. Overrides the file and the v2 variables."
    ),
    destination_url: str | None = typer.Option(
        None, "--destination-url", help="The destination address. Overrides the file and the v2 variables."
    ),
    live_schema: bool = typer.Option(
        False,  # noqa: FBT003
        "--live-schema",
        help=(
            "Read the Infrahub schema, without a token, and map an unmapped IP namespace to 'default'. "
            "Only for an Infrahub destination."
        ),
    ),
) -> None:
    """Convert a v1 or v2 config.yml into a V3 sync configuration.

    \b
    The command reads the declarations of the source adapter and of the
    destination adapter, which state the settings each adapter accepts and its
    credentials: the declaration of the active version of each adapter in the
    Sync API, read with the address and the token of every other command. The
    Infrahub adapter is part of Sync: a configuration whose source and
    destination are Infrahub needs no Sync API. An adapter that has no active
    version in the Sync API is refused. An Adapter Manager can install it with
    `infrahub-sync adapters install`.

    \b
    The command never prints or reads a credential value. With --live-schema
    and an Infrahub destination, it also reads the Infrahub schema without a
    token and maps each IP namespace that a uniqueness constraint needs and
    config.yml does not map to the 'default' namespace, where v2 wrote it. The
    schema of another destination is not read: the first plan checks it. It
    prints a report, asks before it writes, and writes nothing without a
    terminal unless --yes is given.

    \b
    The sync configuration names one stored credential in each block that uses
    authentication, with `credential: <name>`, and holds no credential setting.
    The report lists each stored credential to create, with the fields it needs
    (a token, or a username and a password) and its command, for example
    `infrahub-sync credentials create netbox-token`. A Credential Manager runs each
    command before the sync configuration is registered; the command asks for the value.
    The report also lists each address with its origin (a flag, a v2 variable,
    or config.yml), each dropped key with its reason, and notes. It warns when
    config.yml still holds a literal credential, when an address is localhost
    or 127.0.0.1, and when an address came from a generic variable name.

    \b
    Exit status 1, nothing written, when the configuration has any of:
    - a source or destination name that is not a registered adapter
    - an `adapter` value other than the v2 module of the named adapter
    - a destination adapter whose declaration does not state the role destination
    - a setting the registered adapter does not accept
    - an `auth_method` value v2 did not accept
    - a placeholder v2 did not read
    - an address with a user name or password
    - an address with no value in config.yml, a v2 variable or a flag
    - a placeholder in a setting v2 read from a variable, when no such variable is set

    \b
    Exit status 1 also when:
    - the sync configuration fails a registration check
    - the output file exists and --force is not given
    - --output names the input file, even with --force
    - there is no terminal and --yes is not given
    - the sync configuration cannot be written
    - the Sync API cannot be reached or refuses the request
    - the active version of the source or destination adapter does not
      support the version of the Sync API

    \b
    Exit status 2 when:
    - PATH cannot be read
    - PATH is not valid YAML
    - PATH is not a v1 or v2 configuration
    - the directory of the output file does not exist
    - the Sync API address or token is missing or invalid
    """
    data = _read_v2_configuration(path)
    source_name, destination_name = _v2_adapters(path, data)
    target = output if output is not None else path.parent / "sync-configuration.yml"
    if not target.parent.is_dir():
        _convert_fail(f"error: the directory of {target} does not exist", 2)
    if _is_same_file(target, path):
        if output is None:
            _convert_fail(f"error: the default output {target} is the input file; pass --output with another path", 1)
        _convert_fail(f"error: --output {target} is the input file {path}; choose another path", 1)
    if target.exists() and not force:
        _convert_fail(f"{target} exists; pass --force to replace it", 1)
    declarations = _conversion_declarations(ctx, source_name, destination_name)
    try:
        result = convert_v2_configuration(
            cast("Mapping[str, Any]", data),
            visible_v2_variables(os.environ),
            source_url=source_url,
            destination_url=destination_url,
            declarations=declarations,
        )
    except ConversionInputError as error:
        _convert_fail(f"error: {path.name} cannot be converted: {error}", 2)
    if result.sync_configuration is None:
        _echo_lines(refusal_lines(path.name, result.refusals), err=True)
        raise typer.Exit(1)
    sync_configuration = result.sync_configuration
    if live_schema:
        result, sync_configuration = _live_schema_result(path, result, declarations, destination_name)
    _echo_lines([*report_lines(path.name, cast("dict[str, Any]", data)["name"], result), ""])
    if not yes:
        if not _stdin_is_terminal():
            _convert_fail("nothing written; run again with --yes", 1)
        if not typer.confirm(f"Write {target}?", default=False):
            typer.echo("nothing written")
            raise typer.Exit(0)
    try:
        _write_configuration(target, sync_configuration, replace=force)
    except FileExistsError:
        _convert_fail(f"{target} exists; pass --force to replace it", 1)
    except OSError as error:
        # strerror describes the failure; the filename attributes are not printed.
        reason = f": {error.strerror}" if error.strerror else ""
        _convert_fail(f"error: cannot write {target}{reason}", 1)
    _echo_lines([f"Wrote {target}", *next_step_lines(str(target), result)])


def _echo_run(resource: RunResource) -> None:
    run = resource.run
    selected = resource.orchestration[-1] if resource.orchestration else None
    _echo_fields(
        (
            ("run_id", run.run_id),
            ("operation", run.operation),
            ("config_id", run.config_id),
            ("registry_version", run.registry_version),
            ("configuration_checksum", run.configuration_checksum),
            ("phase", run.phase),
            ("outcome", run.outcome),
            # Printed for both values. Absent when false, an operator could not
            # tell a run that needs no reconciling from one this command does
            # not report on, and the only way to settle that is the HTTP API.
            ("reconciliation_required", run.reconciliation_required),
            # A durable verdict outranks the last provider observation, which is
            # frozen once an execution is terminal.
            ("execution_state", (selected.terminal_state or selected.state) if selected is not None else None),
            # The correlation an operator follows into Prefect, from the same
            # selected attempt the state above is read from.
            ("flow_run_id", selected.flow_run_id if selected is not None else None),
            # The same flow run's page in the Prefect UI, when the Sync API knows where that UI is.
            ("prefect_flow_run_url", selected.prefect_flow_run_url if selected is not None else None),
        )
    )
    # Printed only for a run that loaded a source adapter (spec 031, FR-023): the name, the
    # version, the checksum, the commit SHA and the SHA-256 of the lock that the run recorded
    # (T245). They stay after the version is removed. A run recorded before T245 has no commit.
    adapter = resource.adapter or run.adapter
    if adapter is not None:
        line = f"{adapter.name} {adapter.version} sha256={adapter.sha256}"
        if adapter.commit is not None:
            line += f" commit={adapter.commit}"
        if adapter.lock_sha256 is not None:
            line += f" lock_sha256={adapter.lock_sha256}"
        _echo_fields((("adapter", line),))


def _echo_reads(resource: RunResource) -> None:
    """Print each side's read state for `runs show`.

    `verify` and `apply` run as later executions of the same run and read no side, so the
    read state comes from the latest execution that reads, not from the selected one.
    """
    reading = next((entry for entry in reversed(resource.orchestration) if entry.purpose in {"plan", "sync"}), None)
    if reading is not None and reading.reads is not None:
        _echo_fields(
            (
                ("source_read", _side_read_text(reading.reads.source)),
                ("destination_read", _side_read_text(reading.reads.destination)),
            )
        )
    if reading is not None and reading.plan_step is not None:
        running = reading.plan_step.running
        _echo_fields(
            tuple(
                (f"plan_{_display(name)}", _plan_part_text(part, running=name == running))
                for name, part in reading.plan_step.parts.items()
            )
        )


def _plan_part_text(part: PlanStepPart, *, running: bool) -> str:
    """Render one part of the plan step: its duration, `running`, or how it stopped (spec 019)."""
    if part.ended_at is not None:
        return f"{(part.ended_at - part.started_at).total_seconds():.1f}s"
    if part.stopped_at is not None:
        return f"stopped after {(part.stopped_at - part.started_at).total_seconds():.1f}s"
    return "running" if running else "stopped"


def _echo_apply_progress(resource: RunResource) -> None:
    """Print a write's progress, whether the run can be resumed, each kind's counts and its resumes.

    Nothing is printed for a run that never started a write (spec 016 contracts/cli.md). The
    lines hold positions, counts, kinds, actors and times only, never a value from the plan.
    """
    progress = resource.apply_progress
    if progress is None:
        return
    saved = f"saved {progress.saved_at.isoformat()}" if progress.saved_at is not None else "no position saved"
    if progress.by_kind:
        committed = sum(entry.committed for entry in progress.by_kind)
        total = sum(entry.committed + entry.uncertain + entry.not_reached for entry in progress.by_kind)
        typer.echo(_display(f"progress: {committed}/{total} operations committed ({saved})"))
    else:
        # The saved plan cannot be read, so only the saved position is known.
        position = "<none>" if progress.position is None else progress.position
        typer.echo(_display(f"progress: last committed position {position} ({saved})"))
    if not progress.resumable:
        resumable = "no"
    elif progress.verify_required:
        resumable = "yes (verify required)"
    else:
        resumable = "yes"
    typer.echo(f"resumable: {resumable}")
    for entry in progress.by_kind:
        typer.echo(
            _display(
                f"kind {entry.kind}: committed {entry.committed}, uncertain {entry.uncertain}, "
                f"not reached {entry.not_reached}"
            )
        )
    for number, resume in enumerate(resource.resumes, start=1):
        start = "from the first operation" if resume.start_after is None else f"after {resume.start_after}"
        outcome = resume.outcome or "unfinished"
        wrote = "" if resume.operations_written is None else f", wrote {resume.operations_written} operations"
        typer.echo(
            _display(f"resume {number}: {resume.actor} {resume.requested_at.isoformat()} {start} {outcome}{wrote}")
        )


def _echo_credentials_used(resource: RunResource) -> None:
    """Print the stored credential and the revision that each stage of a run received for each block.

    Nothing is printed for a run whose stages received no stored credential. The lines hold a
    stage, a block, a name and a revision only: the Sync API answers no value on this route.
    """
    if not resource.credentials_used:
        return
    typer.echo("Credentials used:")
    for used in resource.credentials_used:
        typer.echo(_display(f"  {used.stage} {used.block}: {used.name} revision {used.revision}"))


# What `runs show` prints for an automatic resume record that has not ended.
_AUTOMATIC_RESUME_STATES = {
    "waiting-check": "waiting for a live worker to run the check",
    "checking": "checking",
    "waiting-resume": "waiting for a live worker to resume",
    "resuming": "resuming",
}
# What `runs show` prints for an ended record whose resume Sync submitted and no worker started.
_AUTOMATIC_RESUME_SUBMITTED_ONLY = "submitted, no worker started it"
# The reasons whose record ended because the check did not pass.
_AUTOMATIC_CHECK_NOT_PASSED = frozenset({"check-failed", "check-found-differs"})


def _automatic_check_passed(row: AutomaticResumeResource) -> bool:
    """Return whether the automatic check of the record passed.

    The record holds `operations_not_checked` once its check returned a report with a comparison.
    The check passed unless the record ended because of the check, so a record that ended later,
    for example when the resume was refused or no worker picked it up, still shows the check.
    """
    return row.operations_not_checked is not None and row.reason not in _AUTOMATIC_CHECK_NOT_PASSED


def _echo_automatic_resumes(resource: RunResource) -> None:
    """Print one block per automatic resume record of the run, oldest first (spec 030 contracts/cli-and-web.md).

    The lines hold codes, counts and the fixed sentences the Sync API builds from them, never a
    value from the plan.
    """
    for number, row in enumerate(resource.automatic_resumes, start=1):
        # A resume that Sync submitted and no worker picked up ends `no-resume` with its flow run.
        submitted_only = row.decision != "resume" and row.resume_flow_run_id is not None
        if row.state != "ended":
            heading = _AUTOMATIC_RESUME_STATES.get(row.state, row.state)
        elif row.decision == "resume":
            heading = "started"
        elif submitted_only:
            heading = _AUTOMATIC_RESUME_SUBMITTED_ONLY
        else:
            heading = "not started"
        typer.echo("")
        typer.echo(_display(f"Automatic resume {number}: {heading}"))
        typer.echo(_display(f"  cause: {row.cause_text}"))
        if _automatic_check_passed(row):
            not_checked = row.operations_not_checked or 0
            typer.echo(f"  check: passed, 0 differs, {not_checked} not checked")
        if row.decision == "resume" or submitted_only:
            start = "from the first operation" if row.start_after is None else f"after operation {row.start_after}"
            verb = "submitted" if submitted_only else "resumed"
            typer.echo(_display(f"  {verb} {start} by {row.actor}"))
        if row.reason_text is not None:
            typer.echo(_display(f"  reason: {row.reason_text}"))
        if number == len(resource.automatic_resumes):
            advice = _automatic_resume_next(row, resource)
            if advice is not None:
                typer.echo(_display(f"  next: {advice}"))


def _automatic_resume_next(row: AutomaticResumeResource, resource: RunResource) -> str | None:
    """What the operator can do after Sync did not resume the run, or `None` (spec 030 contracts/cli-and-web.md).

    Only the latest record gets the line, only when it ended without a resume and the run still
    has an interrupted write to resolve. A run that `runs resume` refuses (`not-resumable`) needs a
    new plan, so the line does not name `runs resume`.
    """
    if row.state != "ended" or row.decision != "no-resume" or not resource.run.reconciliation_required:
        return None
    if row.reason == "not-resumable":
        return "create a new plan; `infrahub-sync runs resume` cannot resume this run"
    verify = f"run `infrahub-sync verify {resource.run.run_id}`"
    return (
        f"{verify}, then a new plan or `infrahub-sync runs resume {resource.run.run_id} --expected-checksum CHECKSUM`"
    )


def _side_read_text(side: SideRead | None) -> str | None:
    """Render one side's read state as `key=value` pairs, leaving out the keys with no value."""
    if side is None:
        return None
    pairs = (
        ("state", side.state),
        ("mode", side.read_mode),
        ("started_at", side.started_at.isoformat() if side.started_at is not None else None),
        ("ended_at", side.ended_at.isoformat() if side.ended_at is not None else None),
        ("nodes", ",".join(f"{kind}:{count}" for kind, count in side.nodes_by_kind.items()) or None),
        ("error", side.error_class),
    )
    return " ".join(f"{key}={value}" for key, value in pairs if value is not None)


def _wait(
    client: SyncClient,
    accepted: RunResource,
    *,
    wait: bool,
    wait_timeout: float,
    poll_interval: float,
) -> RunResource:
    if not wait:
        return accepted
    latest = accepted

    def observe(resource: RunResource) -> None:
        nonlocal latest
        latest = resource

    try:
        return client.wait_for_run(
            accepted,
            timeout=wait_timeout,
            poll_interval=poll_interval,
            on_observation=observe,
        )
    except TransportError:
        _echo_run(latest)
        raise
    except KeyboardInterrupt:
        typer.echo("interrupted: local wait stopped; the remote run was not cancelled", err=True)
        _echo_run(latest)
        raise typer.Exit(130) from None


def _operation_request(
    *,
    operation: str,
    config_id: str,
    version: int,
    branch: str | None,
    reason: str | None,
) -> CreateRunRequest:
    return cast(
        "CreateRunRequest",
        _request(
            CreateRunRequest,
            operation=operation,
            config_id=config_id,
            registry_version=version,
            branch=branch,
            confirm_writes=operation == "sync",
            reason=reason,
        ),
    )


def _echo_counts(name: str, counts: Mapping[str, int]) -> None:
    typer.echo(_display(f"{name}: " + ", ".join(f"{key}={value}" for key, value in counts.items())))


def _owner_scope_disclosure(plan: PlanResource) -> None:
    """Say that a named owner covers only the values this run creates, never an existing owner."""
    if plan.lineage is not None and plan.lineage.owner is not None:
        typer.echo(OWNER_SCOPE_NOTICE)


def _delete_disclosure(plan: PlanResource) -> None:
    if not plan.summary.delete_operations_computed:
        typer.echo("Delete operations were NOT computed for this plan; the review may omit destination deletes.")
    deletes = plan.summary.deletes_not_executed
    if deletes:
        typer.echo(f"{deletes} delete operation(s) are recorded and NONE will be executed by apply.")
    else:
        typer.echo("0 delete operations are recorded; apply has no deletes to skip.")


def _identity_value(value: object, delimiters: frozenset[str] = _IDENTITY_DELIMITERS) -> str:
    """Render one identity value so that its start and its end are visible on the line.

    A value that is empty, or that contains whitespace or one of `delimiters`, is
    printed between double quotes, with each backslash and double quote inside it preceded by a
    backslash. The value then cannot be read as another `key=value` field or as a marker that
    follows the identity, and it cannot close its own quotes. Any other value is printed as it is.
    """
    text = str(value)
    if text and not any(character.isspace() or character in delimiters for character in text):
        return text
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _identity_text(identity: Mapping[str, Any]) -> str:
    # Quoting is decided on the real value; `_display` escapes the finished line afterwards.
    return " ".join(f"{key}={_identity_value(identity[key])}" for key in sorted(identity))


def _peer_values(value: object) -> str:
    """The identity values of one peer, separated by commas, in the order of the field names.

    A value that refers to another peer is replaced by the identity values of that peer. Each
    value is quoted like an identity value, and also when it contains a comma or a square
    bracket, so a value cannot be read as two values or as the end of the peer.
    """
    if isinstance(value, dict):
        mapping = cast("dict[str, object]", value)
        identity = mapping.get("identity")
        inner = cast("dict[str, object]", identity) if isinstance(identity, dict) else mapping
        return ",".join(_peer_values(inner[key]) for key in sorted(inner))
    if isinstance(value, list | tuple):
        return ",".join(_peer_values(item) for item in value)
    return _identity_value(value, _PEER_DELIMITERS)


def _operation_identity_text(identity: Mapping[str, Any]) -> str:
    """The identity of a plan operation: `key=value` fields, with a peer printed by its identity values."""
    return " ".join(
        f"{key}={_peer_values(value) if isinstance(value, dict | list | tuple) else _identity_value(value)}"
        for key, value in sorted(identity.items())
    )


def _last_change_line(record: PlanLastChangeResource) -> str:
    """Render who last changed one field and when, or "not recorded" for a missing value.

    An account Infrahub holds without a display label is shown by its id, because a value
    Infrahub holds is never shown as "not recorded". Labels come from Infrahub, so they are escaped.
    """
    account = record.updated_by
    updated_by = NOT_RECORDED if account is None else (account.display_label or account.id)
    updated_at = record.updated_at or NOT_RECORDED
    return _display(
        f"  last change: {record.field} ({record.field_type}): updated_by={updated_by}, updated_at={updated_at}"
    )


def _relationship_lines(reference: Mapping[str, Any]) -> Iterator[str]:
    """One relationship of an operation: one line per peer, or one line that states it holds no peer.

    A peer is printed by its kind and its identity values, with the values of the peers its
    identity crosses. `runs plan --json` prints the same reference in full.
    """
    field = reference.get("field")
    peers = reference.get("peers") or ()
    for peer in peers:
        yield f"  {field} -> {reference.get('peer_kind')}[{_peer_values(peer)}]"
    if not peers:
        # Plan format 5: a one-peer reference with no peer empties that relationship (FR-009).
        # An empty peer set of a many relationship replaces the peers the destination holds.
        yield f"  {field}: becomes empty" if reference.get("cardinality") == "one" else f"  {field} -> no peers"


def _operation_detail(operation: PlanOperationResource, last_changes: Sequence[PlanLastChangeResource] = ()) -> None:
    marker = " (not executed)" if operation.action == "delete" else ""
    # Identity values come from the source, so they are escaped before a reviewer reads them.
    identity = _operation_identity_text(operation.identity)
    typer.echo(_display(f"{operation.operation_id} {operation.action} {operation.kind} {identity}{marker}"))
    # Only an update carries one, and it is what the apply will key that write by, so a
    # reviewer sees which destination object the operation names before applying the plan.
    if operation.destination_id is not None:
        typer.echo(f"  destination id: {_display(operation.destination_id)}")
    payload = operation.payload
    if payload is not None:
        typer.echo(f"  payload: {json.dumps(payload, sort_keys=True, separators=(',', ':'))}")
    for reference in operation.relationships or ():
        for line in _relationship_lines(reference):
            typer.echo(_display(line))
    for record in last_changes:
        typer.echo(_last_change_line(record))


def _report_value(value: object) -> str:
    """One identity value of a report record: a peer reference shows its own identity values."""
    if isinstance(value, dict):
        mapping = cast("dict[str, object]", value)
        identity = mapping.get("identity")
        inner = cast("dict[str, object]", identity) if isinstance(identity, dict) else mapping
        return ",".join(_report_value(inner[key]) for key in sorted(inner))
    if isinstance(value, list | tuple):
        return ",".join(_report_value(item) for item in value)
    return str(value)


def _report_record(record: Mapping[str, Any] | None) -> str:
    """A report record by its identity, or by its source ID when its identity is not known."""
    if not record:
        return "<none>"
    identity = record.get("identity")
    if isinstance(identity, dict) and identity:
        return " ".join(f"{key}={_report_value(identity[key])}" for key in sorted(identity))
    return f"source_id={record.get('source_id')}"


def _report_line(first: object, record: Mapping[str, Any], text: str) -> str:
    """One line of a problem, left-out or kept list: four columns separated by two spaces (contracts/cli.md)."""
    return _display(f"{first}  {record.get('kind')}  {_report_record(record)}  {text}")


def _problem_line(entry: Mapping[str, Any]) -> str:
    return _report_line(entry.get("problem_type"), entry.get("record") or {}, str(entry.get("reason") or ""))


def _left_out_line(entry: Mapping[str, Any]) -> str:
    if entry.get("cause") == "depends_on_left_out":
        depends_on = entry.get("depends_on") or {}
        text = f"depends on {depends_on.get('kind')} {_report_record(depends_on)} through {entry.get('relationship')}"
    else:
        text = "has " + ", ".join(str(problem_type) for problem_type in entry.get("problem_types") or ())
    return _report_line(entry.get("cause"), entry.get("record") or {}, text)


def _kept_line(entry: Mapping[str, Any]) -> str:
    peer = entry.get("left_out_peer") or {}
    if entry.get("cause") == "peer_not_found_in_source":
        named = f"{peer.get('kind')} source ID {peer.get('source_id')}, which is not in the source"
    else:
        named = f"{peer.get('kind')} {_report_record(peer)}, which the plan leaves out"
    text = f"{entry.get('relationship')} refers to {named}"
    return _report_line(entry.get("cause"), entry.get("record") or {}, text)


def _echo_report_summary(plan: PlanResource) -> None:
    """The counts of spec 007 FR-007, the kinds whose deletes are not computed, and the Dropdown check."""
    summary = plan.summary
    typer.echo(
        f"left_out: {summary.left_out} (with a problem: {summary.left_out_with_problem}, "
        f"depending on one: {summary.left_out_dependent})"
    )
    typer.echo(f"problems: {summary.problems}")
    if summary.problems_by_type:
        _echo_counts("problems_by_type", summary.problems_by_type)
    typer.echo(f"kept_without_relationship: {summary.kept}")
    for kind, count in summary.deletes_withheld_by_kind.items():
        typer.echo(_display(f"deletes not computed for {kind}: {count} records without identity"))
    if not summary.dropdown_values_checked:
        typer.echo("Dropdown values were not checked: no destination schema snapshot in this run")


def _report_pages(
    read: Callable[..., PlanReportPageResource], run_id: str, operation: str, **filters: str | None
) -> Iterator[Mapping[str, Any]]:
    """Every entry of one report list, page after page, until `next_offset` is null."""
    given = {name: value for name, value in filters.items() if value is not None}
    offset = 0
    while True:
        page = read(run_id, offset=offset, limit=MAX_REPORT_LIMIT, **given)
        yield from page.entries
        if page.next_offset is None:
            return
        if page.next_offset <= offset:
            raise ProtocolError(operation)
        offset = page.next_offset


# How many problems `plan` prints after its summary (contracts/cli.md).
_FIRST_PROBLEMS = 20


def _echo_first_problems(client: SyncClient, plan: PlanResource) -> None:
    """Print the first problems of a new plan and the command that lists every one."""
    if plan.summary.problems <= 0:
        return
    page = client.get_plan_problems(plan.run_id, offset=0, limit=_FIRST_PROBLEMS)
    for entry in page.entries:
        typer.echo(_problem_line(entry))
    if plan.summary.problems > len(page.entries):
        typer.echo(f"List every problem with `infrahub-sync runs plan {_display(plan.run_id)} --problems`.")


def _echo_samples(
    operations: Sequence[PlanOperationResource],
    last_changes: Mapping[str, Sequence[PlanLastChangeResource]],
    samples: int,
) -> None:
    """Print, for each destination kind and action, its operation count and its first operations.

    The groups and the operations in a group keep the order of the saved plan, which is the
    order apply writes them in. The heading states how many operations are shown, so a reviewer
    reads that the rest of the group is not printed.
    """
    groups: dict[tuple[str, str], list[PlanOperationResource]] = {}
    for operation in operations:
        groups.setdefault((operation.kind, operation.action), []).append(operation)
    for (kind, action), group in groups.items():
        shown = group[:samples]
        typer.echo(_display(f"{kind} {action}: {len(shown)} of {len(group)} operations shown"))
        for operation in shown:
            _operation_detail(operation, last_changes.get(operation.operation_id, ()))


def _echo_plan(
    plan: PlanResource,
    *,
    detail: bool = False,
    kind: str | None = None,
    action: str | None = None,
    samples: int | None = None,
) -> None:
    operations = list(plan.operations)
    listed = detail or samples is not None
    if kind is not None:
        if not listed:
            raise ClientInputError(_KIND_ARG)
        operations = [operation for operation in operations if operation.kind == kind]
        if not operations:
            raise ClientInputError(_KIND_ARG)
    if action is not None:
        if not listed:
            raise ClientInputError(_ACTION_ARG)
        # A plan without one action is usual, so an action that matches no operation prints none.
        operations = [operation for operation in operations if operation.action == action]
    fields: list[tuple[str, object]] = [
        ("run_id", plan.run_id),
        ("plan_checksum", plan.checksum),
        ("checksum_ok", plan.checksum_ok),
        ("checksum_source", "Sync API saved plan"),
        ("operations", plan.summary.total),
        ("destination_branch", plan.destination_branch),
        ("delete_operations_computed", plan.summary.delete_operations_computed),
    ]
    if plan.schema_fingerprint is not None:
        fields.append(("schema_fingerprint", plan.schema_fingerprint))
    _echo_fields(tuple(fields))
    for note in plan.verification_notes:
        typer.echo(f"verification_note: {_display(note)}")
    _echo_counts("by_action", plan.summary.by_action)
    _echo_report_summary(plan)
    _echo_counts("by_kind", plan.summary.by_kind)
    _delete_disclosure(plan)
    _owner_scope_disclosure(plan)
    if not listed:
        return
    # Records are grouped by operation; a plan made without them shows no last-change lines.
    last_changes: dict[str, list[PlanLastChangeResource]] = {}
    for record in plan.last_changes or ():
        last_changes.setdefault(record.operation_id, []).append(record)
    if samples is not None:
        _echo_samples(operations, last_changes, samples)
        return
    for operation in operations:
        _operation_detail(operation, last_changes.get(operation.operation_id, ()))


def _echo_completed_destination_branch(client: SyncClient, run_id: str) -> None:
    """Report a saved branch without changing the completed write's outcome."""
    try:
        plan = client.get_plan(run_id)
    except SyncClientError:
        typer.echo("destination_branch: <unavailable> (saved plan could not be read)")
        return
    _echo_fields((("destination_branch", plan.destination_branch),))


def _echo_stage_failure(client: SyncClient, run_id: str, *, stage: str) -> None:
    """Print what the service recorded about a failed stage, before the run-terminal error.

    `<stage> failed: <error type>`, then the failure type and system, `cause:` and the other
    spec 007 fields when the run recorded them (see `_echo_failure_record`), and `hint:` when it
    recorded a next action. A record without a next action, from an older Sync API, gets the fixed hint
    for its error type or recovery signal when it has one. The record is the API's, and the API
    stores only text written for the operator. Each value is still capped and printed through
    `_display`, so recorded text cannot reach the terminal as an escape sequence.
    """
    try:
        failure = client.get_results(run_id).results.get(f"{stage}_failure")
    except SyncClientError:
        return
    if isinstance(failure, dict):
        _echo_failure_record(failure, stage=stage, err=True)


def _failure_lines(failure: Mapping[str, Any], record: StageFailureResource | None) -> Iterator[str]:
    """The spec 007 lines of a failure record that follow `cause:` (contracts/cli.md), unescaped."""
    if record is None:
        return
    if record.active_run_id:
        # The run that was writing to the same configuration when this write could not take the
        # configuration's write guard (`write_guard_contended`).
        yield f"active run: {record.active_run_id}"
    if record.infrahub_message:
        yield f"Infrahub message: {record.infrahub_message}"
    if record.destination_response:
        # The start of the body of the answer of a destination other than Infrahub to a failed
        # write, redacted and capped by the worker (spec 036, T031).
        yield f"destination response: {record.destination_response}"
    if record.record is not None:
        reference = record.record
        identity = _identity_text(reference.identity or {})
        source_id = f" source ID {reference.source_id}" if reference.source_id else ""
        yield f"record: {reference.kind}{' ' + identity if identity else ''}{source_id}"
    if record.field:
        yield f"field: {record.field}"
    applied = failure.get("applied_operations")
    if record.operations_total is not None and isinstance(applied, list):
        # The whole run's count, so a stopped resume includes what earlier executions wrote. A
        # record from an older Sync API has only this execution's list (spec 016 research R6).
        written = record.operations_written if record.operations_written is not None else len(applied)
        yield f"written: {written} of {record.operations_total} operations"
    detail = record.failed_operation_detail
    failed_operation = failure.get("failed_operation")
    if detail is not None and isinstance(failed_operation, str):
        identity = _identity_text(detail.identity or {})
        partial = " (may have written part of its change)" if failure.get("may_have_partially_written") is True else ""
        yield f"failed operation: {failed_operation} {detail.action} {detail.kind}{' ' + identity if identity else ''}{partial}"
    refused = [failed for failed in record.failed_operations if failed.sent]
    if refused:
        # Spec 039 (contracts/apply-record.md, "CLI"): the count, and the first in plan order.
        first = refused[0]
        named = " ".join(part for part in (first.operation_id, first.action, first.kind) if part)
        identity = _identity_text(first.identity or {})
        yield f"refused operations: {len(refused)} (first: {named}{' ' + identity if identity else ''})"
    not_sent = len(record.failed_operations) - len(refused)
    if not_sent:
        # Not refused by Infrahub: the apply stopped before it sent them, or sent them again.
        yield f"operations not sent because the apply stopped: {not_sent}"
    if record.unconfirmed_operations:
        yield f"operations not confirmed: {len(record.unconfirmed_operations)}"


def _echo_failure_record(failure: Mapping[str, Any], *, stage: str, err: bool) -> None:
    """Print one recorded `<stage>_failure`: the error type, the spec 007 fields, `cause:` and `hint:`.

    The spec 007 fields go between `<stage> failed:` and `hint:` (FR-015, contracts/cli.md): the
    failure type and its system, then the cause, Infrahub's message of a rejected write, the
    record and field a failure names, and the progress of a stopped apply. A record from an
    older Sync API has none of them and prints as before.
    """
    if failure.get("stage") != stage:
        return
    error_type = failure.get("error_type")
    if not (
        isinstance(error_type, str) and len(error_type) <= 128 and error_type.isascii() and error_type.isidentifier()
    ):
        return
    typer.echo(f"{stage} failed: {error_type}", err=err)
    record = stage_failure_resource(dict(failure))
    if record is not None and record.failure_type:
        system = f" ({record.system.role} {record.system.adapter})" if record.system is not None else ""
        typer.echo(f"failure type: {_display(f'{record.failure_type}{system}'[:MAX_FAILURE_CAUSE_TEXT])}", err=err)
    _echo_failed_checks(failure.get("failed_checks"), err=err)
    cause = failure.get("cause")
    if isinstance(cause, str) and cause:
        typer.echo(f"cause: {_display(cause[:MAX_FAILURE_CAUSE_TEXT])}", err=err)
    for line in _failure_lines(failure, record):
        typer.echo(_display(line[: MAX_FAILURE_CAUSE_TEXT * 2]), err=err)
    next_action = failure.get("next_action")
    if isinstance(next_action, str) and next_action:
        typer.echo(f"hint: {_display(next_action[:MAX_FAILURE_CAUSE_TEXT])}", err=err)
        return
    # A record written before the service recorded every next action (an older Sync API)
    # carries only the error type and, for a refused registered plan, its recovery signal.
    hint: str | None = None
    if error_type == "PlanSchemaChangedError":
        hint = SCHEMA_CHANGED_NEXT_ACTION
    elif error_type == "RegisteredPlanVerificationError":
        recovery_action = failure.get("recovery_action")
        if isinstance(recovery_action, str):
            hint = RECOVERY_NEXT_ACTIONS.get(cast("RecoveryAction", recovery_action))
    if hint is not None:
        typer.echo(f"hint: {hint}", err=err)


# The `failure_type` of a `sync` stage that stopped after a plan that leaves out records.
_LEFT_OUT_STOP_FAILURE_TYPE = "left_out_review_required"
_LEFT_OUT_CONFIRMATION_REQUIRED = "left-out-confirmation-required"
# The refusal of a stage on a run that already admitted a write, or that has an unresolved
# submission or a running execution (spec 007 FR-023 keeps the code, decision 4).
_RUN_EXECUTION_CONFLICT = "run-execution-conflict"
_VERIFY_REQUIRED = "verify-required"
_CHECKSUM_CONFLICT = "checksum-conflict"
# The refusal of a verify, an apply or a resume of a plan whose adapter version an administrator
# removed (spec 031, decision of the product owner of 2026-12-08).
_ADAPTER_VERSION_REMOVED = "adapter-version-removed"
_ADAPTER_VERSION_REMOVED_HINT = (
    "the adapter version that this plan was made with was removed; create and review a new plan with "
    "`infrahub-sync plan`"
)
_RESUME_REFUSAL_HINTS = {
    _VERIFY_REQUIRED: "run infrahub-sync verify {run_id} first",
    _ADAPTER_VERSION_REMOVED: _ADAPTER_VERSION_REMOVED_HINT,
}
# The CLI does not know here whether the run can be resumed, so the hint names the line of
# `runs show` that tells (spec 016): a resumable run continues with `verify` and `runs resume`.
_RUN_EXECUTION_CONFLICT_NEXT_ACTION = (
    "If this run already admitted a write, `apply` does not apply its plan again: review the run "
    "with `infrahub-sync runs show`. When it prints `resumable: yes`, run `infrahub-sync verify RUN_ID`, "
    "then `infrahub-sync runs resume RUN_ID --expected-checksum CHECKSUM`; otherwise create and review a new plan with "
    "`infrahub-sync plan`. If a stage of this run is still running, wait for it to finish."
)


def _removed_adapter_version_hint(error: SyncClientError) -> str | None:
    """The next step of a verify or an apply refused because the adapter version of its plan was removed."""
    if isinstance(error, APIError) and error.code == _ADAPTER_VERSION_REMOVED:
        return _ADAPTER_VERSION_REMOVED_HINT
    return None


def _echo_left_out_stop(failure: Mapping[str, Any], *, stage: str, err: bool) -> bool:
    """Print a stage result's `failure` for a stop that waits for the left-out review.

    `<stage> stopped: left_out_review_required (<n> records left out)`, then the `hint:` the
    worker recorded (spec 007 FR-012, contracts/cli.md). Returns whether it printed the stop.
    """
    if failure.get("failure_type") != _LEFT_OUT_STOP_FAILURE_TYPE or failure.get("stage") != stage:
        return False
    left_out = failure.get("left_out")
    count = f" ({left_out} records left out)" if type(left_out) is int else ""  # pylint: disable=unidiomatic-typecheck
    typer.echo(f"{stage} stopped: {_LEFT_OUT_STOP_FAILURE_TYPE}{count}", err=err)
    next_action = failure.get("next_action")
    if isinstance(next_action, str) and next_action:
        typer.echo(f"hint: {_display(next_action[:MAX_FAILURE_CAUSE_TEXT])}", err=err)
    return True


def _echo_stopped_stage(client: SyncClient, run_id: str, *, stage: str) -> bool:
    """Print the stop a completed stage recorded in its result's `failure`, if any."""
    try:
        failure = client.get_results(run_id).results.get("failure")
    except SyncClientError:
        return False
    return isinstance(failure, dict) and _echo_left_out_stop(failure, stage=stage, err=True)


def _left_out_refusal_count(client: SyncClient, run_id: str, error: APIError) -> int | None:
    """The count of records the refused apply's plan leaves out: the refusal's, else the plan's."""
    if error.left_out is not None:
        return error.left_out
    try:
        return client.get_plan(run_id).summary.left_out
    except SyncClientError:
        return None


def _checksum_conflict_hint(client: SyncClient, run_id: str, given: str) -> str:
    """The hint of a resume refused for its checksum: the saved plan's checksum and the one given.

    The saved checksum is read with one more request. When that request fails, the hint names
    the command that prints it, so the refusal already printed stays the error this command reports.
    """
    try:
        saved = client.get_plan(run_id).checksum
    except SyncClientError:
        return f"you gave {given}; `infrahub-sync runs plan {run_id}` prints the saved plan's checksum"
    return f"the saved plan's checksum is {saved}; you gave {given}"


def _echo_failed_checks(recorded: object, *, err: bool = True) -> None:
    """Print one `failed_check:` line per pre-write check a failed `verify` or `apply` recorded (SC-004).

    The names come from this repository's own check vocabulary; a recorded value that is not a
    short ASCII identifier is skipped, so the record cannot reach the terminal as free text.
    """
    if not isinstance(recorded, list):
        return
    for name in recorded:
        if isinstance(name, str) and len(name) <= 128 and name.isascii() and name.isidentifier():
            typer.echo(f"failed_check: {name}", err=err)


def _waiting_client(ctx: typer.Context, *, wait_timeout: float, poll_interval: float) -> SyncClient:
    """Refuse a wait duration that is not positive before any I/O, then return the client."""
    _positive_duration(wait_timeout, "wait_timeout")
    _positive_duration(poll_interval, "poll_interval")
    return _client(ctx)


def _submit_and_wait(
    client: SyncClient,
    submit: Callable[[str], RunResource],
    *,
    idempotency_key: str | None,
    wait: bool,
    wait_timeout: float,
    poll_interval: float,
) -> RunResource:
    """Print the retry key, submit the run with it, print the accepted run and wait for it."""
    key = _idempotency_key(idempotency_key)
    _echo_idempotency_key(key)
    accepted = submit(key)
    _echo_run(accepted)
    return _wait(client, accepted, wait=wait, wait_timeout=wait_timeout, poll_interval=poll_interval)


def _admit_run(
    ctx: typer.Context,
    *,
    operation: str,
    config: str,
    version: int,
    branch: str | None,
    reason: str | None,
    idempotency_key: str | None,
    wait: bool,
    wait_timeout: float,
    poll_interval: float,
    confirm: Callable[[SyncClient, str], None] | None = None,
) -> tuple[SyncClient, RunResource]:
    client = _waiting_client(ctx, wait_timeout=wait_timeout, poll_interval=poll_interval)
    config_id = _config_id(ctx, config)
    if confirm is not None:
        confirm(client, config_id)

    def submit(key: str) -> RunResource:
        request = _operation_request(
            operation=operation,
            config_id=config_id,
            version=version,
            branch=branch,
            reason=reason,
        )
        return client.plan(request, key) if operation == "plan" else client.sync(request, key)

    try:
        completed = _submit_and_wait(
            client,
            submit,
            idempotency_key=idempotency_key,
            wait=wait,
            wait_timeout=wait_timeout,
            poll_interval=poll_interval,
        )
    except RunTerminalError as error:
        _echo_stage_failure(client, error.run_id, stage=operation)
        raise
    return client, completed


def _sync_confirmation(client: SyncClient, config_id: str, version: int, branch: str | None) -> str:
    """Name the destination and the branch that a sync of this version writes to, as the web interface does.

    The branch resolves as the worker resolves it: the branch the version declares, then --branch,
    then ``main``. A destination without branches has none, and the prompt names no branch (spec 036,
    FR-012).
    """
    declared = client.get_config_version(config_id, version).declared_content
    configuration = declared.get("configuration")
    destination = configuration.get("destination") if isinstance(configuration, dict) else None
    destination = destination if isinstance(destination, dict) else {}
    settings = destination.get("settings")
    settings = settings if isinstance(settings, dict) else {}
    adapter_name = destination.get("name")
    name = adapter_name or "the destination"
    target = destination_branch(settings, adapter_name if isinstance(adapter_name, str) else "", branch)
    address = settings.get("url") or settings.get("base_url")
    where = f"{name} at {address}" if isinstance(address, str) and address else str(name)
    written = _display(where) if target is None else f"branch {_display(target)} of {_display(where)}"
    return f"Write to {written}? The sync plans and writes in one run, with no review of the plan."


@app.command("plan")
def plan_cmd(
    ctx: typer.Context,
    *,
    config: str = typer.Option(..., "--config", "--config-id", help=_CONFIG_HELP),
    version: int = typer.Option(..., "--version", help="Registered configuration version."),
    reason: str | None = typer.Option(None, "--reason", help="Optional audit reason for the plan."),
    branch: str | None = typer.Option(None, "--branch", help="Destination branch admitted by the Sync API."),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help="Retry key."),
    wait: bool = typer.Option(True, "--wait/--no-wait", help="Wait for this run's execution."),  # noqa: FBT003
    wait_timeout: float = typer.Option(DEFAULT_WAIT_TIMEOUT, "--wait-timeout", help="Bounded wait in seconds."),
    poll_interval: float = typer.Option(DEFAULT_POLL_INTERVAL, "--poll-interval", help="Poll interval in seconds."),
) -> None:
    """Create a plan run and review its saved summary after completion."""
    with _client_errors():
        client, completed = _admit_run(
            ctx,
            operation="plan",
            config=config,
            version=version,
            branch=branch,
            reason=reason,
            idempotency_key=idempotency_key,
            wait=wait,
            wait_timeout=wait_timeout,
            poll_interval=poll_interval,
        )
        if wait:
            plan = client.get_plan(completed.run.run_id)
            _echo_plan(plan)
            _echo_first_problems(client, plan)


@app.command("diff", hidden=True, help="Deprecated alias of `plan`; it will be removed in a later release.")
@wraps(plan_cmd)
def diff_cmd(*args: Any, **kwargs: Any) -> None:
    """Deprecated alias of `plan`; it will be removed in a later release.

    `wraps` gives Typer the signature of `plan`, so the alias takes exactly the options
    `plan` takes and cannot fall behind when `plan` gains one.
    """
    typer.echo(_DIFF_DEPRECATION, err=True)
    plan_cmd(*args, **kwargs)


@app.command("sync")
def sync_cmd(
    ctx: typer.Context,
    *,
    config: str = typer.Option(..., "--config", "--config-id", help=_CONFIG_HELP),
    version: int = typer.Option(..., "--version", help="Registered configuration version."),
    reason: str | None = typer.Option(None, "--reason", help="Optional audit reason for the synchronization."),
    branch: str | None = typer.Option(None, "--branch", help="Destination branch admitted by the Sync API."),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help="Retry key."),
    wait: bool = typer.Option(True, "--wait/--no-wait", help="Wait for this run's execution."),  # noqa: FBT003
    wait_timeout: float = typer.Option(DEFAULT_WAIT_TIMEOUT, "--wait-timeout", help="Bounded wait in seconds."),
    poll_interval: float = typer.Option(DEFAULT_POLL_INTERVAL, "--poll-interval", help="Poll interval in seconds."),
    yes: bool = typer.Option(False, "--yes", help="Write without asking for confirmation."),  # noqa: FBT003
) -> None:
    """Plan and write to the destination in one run, after a confirmation that names the destination branch."""

    def confirm(client: SyncClient, config_id: str) -> None:
        if yes:
            return
        if not _stdin_is_interactive():
            typer.echo(
                "error: sync needs --yes when standard input is not interactive, "
                "because it writes to the destination without a reviewed plan",
                err=True,
            )
            raise typer.Exit(2)
        if not typer.confirm(_sync_confirmation(client, config_id, version, branch), default=False):
            typer.echo("nothing written", err=True)
            raise typer.Exit(1)

    with _client_errors():
        client, completed = _admit_run(
            ctx,
            operation="sync",
            config=config,
            version=version,
            branch=branch,
            reason=reason,
            idempotency_key=idempotency_key,
            wait=wait,
            wait_timeout=wait_timeout,
            poll_interval=poll_interval,
            confirm=confirm,
        )
        if wait:
            _echo_run(completed)
            _echo_completed_destination_branch(client, completed.run.run_id)
            # A `sync` whose plan leaves out records ends completed, without writing, and
            # waits for the team to review the plan and apply it (spec 007 FR-012).
            # The exit status follows the outcome; the stop's details are printed when they can be read.
            if completed.run.outcome == "left-out-review-required":
                _echo_stopped_stage(client, completed.run.run_id, stage="sync")
                raise typer.Exit(1)


@app.command("apply")
def apply_cmd(
    ctx: typer.Context,
    *,
    run_id: str = typer.Argument(..., help="Service-issued run ID whose plan was reviewed."),
    expected_checksum: str = typer.Option(..., "--expected-checksum", help="Checksum printed by `runs plan`."),
    reason: str | None = typer.Option(None, "--reason", help="Optional audit reason for the apply."),
    branch: str | None = typer.Option(None, "--branch", help="Destination branch admitted by the Sync API."),
    confirm_left_out: bool = typer.Option(
        False,  # noqa: FBT003
        "--confirm-left-out",
        help="Confirm that you reviewed the records the plan leaves out; required when it leaves out any.",
    ),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help="Retry key."),
    wait: bool = typer.Option(True, "--wait/--no-wait", help="Wait for this run's apply execution."),  # noqa: FBT003
    wait_timeout: float = typer.Option(DEFAULT_WAIT_TIMEOUT, "--wait-timeout", help="Bounded wait in seconds."),
    poll_interval: float = typer.Option(DEFAULT_POLL_INTERVAL, "--poll-interval", help="Poll interval in seconds."),
) -> None:
    """Apply a service-owned plan after binding its reviewed checksum."""
    with _client_errors(hint=_removed_adapter_version_hint):
        client = _waiting_client(ctx, wait_timeout=wait_timeout, poll_interval=poll_interval)

        def submit(key: str) -> RunResource:
            request = cast(
                "ApplyRunRequest",
                _request(
                    ApplyRunRequest,
                    expected_checksum=expected_checksum,
                    confirm_writes=True,
                    confirm_left_out=confirm_left_out,
                    branch=branch,
                    reason=reason,
                ),
            )
            return client.apply(run_id, request, key)

        try:
            # Only the wait raises RunTerminalError; submitting the apply cannot.
            completed = _submit_and_wait(
                client,
                submit,
                idempotency_key=idempotency_key,
                wait=wait,
                wait_timeout=wait_timeout,
                poll_interval=poll_interval,
            )
        except APIError as error:
            if error.code == _RUN_EXECUTION_CONFLICT:
                # The run already admitted a write or is still running: its plan is never
                # applied again (spec 007 FR-023). Print the refusal as for any API refusal,
                # then the next step.
                label, fields = _error_fields(error)
                typer.echo(f"error: {label}", err=True)
                _echo_fields(fields, err=True)
                typer.echo(f"hint: {_RUN_EXECUTION_CONFLICT_NEXT_ACTION}", err=True)
                raise typer.Exit(1) from None
            if error.code != _LEFT_OUT_CONFIRMATION_REQUIRED:
                raise
            # Refused before any write: the plan leaves out records (spec 007 FR-010).
            left_out = _left_out_refusal_count(client, run_id, error)
            count = "" if left_out is None else f" {left_out}"
            typer.echo(f"apply refused: this plan leaves out{count} records; confirm with --confirm-left-out", err=True)
            raise typer.Exit(1) from None
        except RunTerminalError as error:
            _echo_stage_failure(client, error.run_id, stage="apply")
            raise
        if wait:
            _echo_run(completed)
            _echo_completed_destination_branch(client, completed.run.run_id)


@app.command("verify")
def verify_cmd(
    ctx: typer.Context,
    *,
    run_id: str = typer.Argument(..., help="Service-issued run ID whose saved plan is verified."),
    reason: str | None = typer.Option(None, "--reason", help="Optional audit reason for the verification."),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help="Retry key."),
    wait: bool = typer.Option(True, "--wait/--no-wait", help="Wait for this run's verification."),  # noqa: FBT003
    wait_timeout: float = typer.Option(DEFAULT_WAIT_TIMEOUT, "--wait-timeout", help="Bounded wait in seconds."),
    poll_interval: float = typer.Option(DEFAULT_POLL_INTERVAL, "--poll-interval", help="Poll interval in seconds."),
) -> None:
    """Check that the named run's saved plan would apply now, without writing."""
    with _client_errors(hint=_removed_adapter_version_hint):
        client = _waiting_client(ctx, wait_timeout=wait_timeout, poll_interval=poll_interval)
        try:
            # Only the wait raises RunTerminalError; submitting the verification cannot.
            completed = _submit_and_wait(
                client,
                lambda key: client.verify(
                    run_id, cast("VerifyRunRequest", _request(VerifyRunRequest, reason=reason)), key
                ),
                idempotency_key=idempotency_key,
                wait=wait,
                wait_timeout=wait_timeout,
                poll_interval=poll_interval,
            )
        except RunTerminalError as error:
            _echo_stage_failure(client, error.run_id, stage="verify")
            raise
        if wait:
            _echo_run(completed)
            _echo_verification_checks(completed)


def _echo_verification_checks(resource: RunResource) -> None:
    """Print one line per pre-write check the run's verification passed, in the order it ran them."""
    verification = resource.run.results.get("verification")
    checks = verification.get("checks") if isinstance(verification, dict) else None
    if not isinstance(checks, list):
        return
    for check in checks:
        if isinstance(check, str):
            typer.echo(_display(f"check: {check} passed"))
    if isinstance(verification, dict):
        _echo_verification_operations(verification)


def _echo_verification_operations(verification: dict[str, Any]) -> None:
    """Print the state of each uncertain operation of an interrupted run (spec 016 FR-006).

    One `operation ID KIND ACTION: STATE` line per reported operation, the count the report
    left out when it was truncated, and, whenever there is a report, the note that a resume
    writes the plan's values over every update reported as differs, and over the node of a
    create only when this import wrote that node.
    """
    operations = verification.get("operations")
    if not isinstance(operations, list):
        return
    for entry in operations:
        if isinstance(entry, dict):
            typer.echo(
                _display(
                    f"operation {entry.get('operation_id')} {entry.get('kind')} "
                    f"{entry.get('action')}: {entry.get('state')}"
                )
            )
    truncated = verification.get("operations_truncated")
    if isinstance(truncated, int) and not isinstance(truncated, bool) and truncated > 0:
        typer.echo(f"operations not reported: {truncated}")
    typer.echo(
        "note: runs resume writes the plan's values over every update reported as differs, "
        "and over the node of a create only when this import wrote that node"
    )


@app.command("whoami")
def whoami_cmd(ctx: typer.Context) -> None:
    """Show the account of the API token or the saved session, and the settings of the Sync API that it reads.

    The command prints the account and whether it is an administrator.
    """
    with _client_errors():
        principal = _client(ctx).me()
        _echo_fields(
            (
                ("actor", principal.actor),
                ("administrator", principal.administrator),
                ("roles", ", ".join(role.value for role in principal.roles) or "none"),
                ("permissions", ", ".join(permission.value for permission in principal.permissions) or "none"),
                *cli_accounts.handoff_fields(principal.handoff_required_for),
            )
        )


# The failure type of a run that could not load its adapter (spec 031).
_ADAPTER_UNAVAILABLE = "adapter_unavailable"


def _run_row(run: PublicRunResource) -> str:
    configuration = f"{run.config_id}@{run.registry_version}" if run.config_id is not None else "-"
    columns = (
        run.run_id,
        configuration,
        run.destination_branch or "-",
        run.trigger_type,
        run.phase,
        run.outcome or "-",
        run.actor or "-",
        run.started_at.isoformat(),
    )
    # Only a run that Sync resumed without a person has the column (spec 030).
    if run.automatic_resume_count:
        columns = (*columns, f"auto resumes: {run.automatic_resume_count}")
    # Only a run refused because it could not load its adapter has the column (spec 031, FR-026c).
    reason = _adapter_refusal_reason(run.results)
    if reason is not None:
        columns = (*columns, f"reason: {reason}")
    return _display("  ".join(columns))


def _adapter_refusal_reason(results: Mapping[str, Any]) -> str | None:
    """Return the cause code of a run refused because it could not load its adapter, or ``None``.

    The code is the ``reason`` of the ``plan_failure`` or ``sync_failure`` record with the failure
    type ``adapter_unavailable``, for example ``adapter-checksum-mismatch``. Only a plan and a sync
    load the source adapter, and a run whose stage failed that way does not continue.
    """
    for stage in ("plan", "sync"):
        record = stage_failure_resource(results.get(f"{stage}_failure"))
        if record is not None and record.failure_type == _ADAPTER_UNAVAILABLE and record.reason:
            return record.reason[:MAX_FAILURE_CAUSE_TEXT]
    return None


class TriggerTypeOption(str, Enum):
    """The trigger types `runs list --trigger-type` filters on."""

    MANUAL = "manual"
    SCHEDULED = "scheduled"


@runs_app.command("list")
def runs_list(  # pylint: disable=too-many-arguments
    ctx: typer.Context,
    *,
    config: str | None = typer.Option(None, "--config", "--config-id", help=_CONFIG_HELP),
    version: int | None = typer.Option(
        None, "--version", min=1, help="Only runs of this version; requires a configuration ID or name."
    ),
    trigger_type: TriggerTypeOption | None = typer.Option(
        None, "--trigger-type", help="Only runs that a person started (manual) or that a schedule started (scheduled)."
    ),
    schedule: str | None = typer.Option(None, "--schedule", help=f"Only runs this schedule started. {_SCHEDULE_HELP}"),
    limit: int | None = typer.Option(None, "--limit", min=1, max=MAX_LIMIT, help=_LIMIT_HELP),
    all_pages: bool = typer.Option(False, "--all", help=_ALL_HELP),  # noqa: FBT003
) -> None:
    """List runs, newest first: run, configuration@version, branch, trigger type, phase, outcome, actor, start time.

    A run that Sync resumed without a person adds `auto resumes: N`, the number of automatic resumes.
    A run refused because it could not load its adapter adds `reason: CODE`, the cause code.
    """
    with _client_errors():
        if version is not None and config is None:
            raise ClientInputError(_VERSION_ARG)
        client = _client(ctx)
        filters: dict[str, Any] = {
            "config_id": _config_id(ctx, config) if config is not None else None,
            "registry_version": version,
            "limit": limit,
        }
        # The schedule filters are sent only when given.
        if trigger_type is not None:
            filters["trigger_type"] = trigger_type.value
        if schedule is not None:
            filters["schedule_id"] = _resolve_schedule(client, schedule).schedule_id
        _echo_list(
            "runs",
            all_pages=all_pages,
            every_item=lambda: client.iter_runs(**filters),
            first_page=lambda: client.list_runs(**filters),
            write=lambda runs: _echo_rows(runs, _run_row),
        )


def _echo_artifact(artifact: ArtifactReferenceResource) -> None:
    _echo_fields(
        (
            ("artifact_id", artifact.artifact_id),
            ("kind", artifact.kind),
            ("media_type", artifact.media_type),
            ("size", artifact.size),
            ("digest", artifact.digest),
            ("created_at", artifact.created_at.isoformat()),
            ("expires_at", artifact.expires_at.isoformat() if artifact.expires_at is not None else None),
        )
    )


@runs_app.command("artifacts")
def runs_artifacts(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Service-issued run ID."),
) -> None:
    """List the artifacts one run recorded."""
    with _client_errors():
        _echo_blocks(_client(ctx).list_artifacts(run_id).artifacts, _echo_artifact)


@runs_app.command("cancel")
def runs_cancel(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Service-issued run ID."),
    reason: str | None = typer.Option(None, "--reason", help="Optional audit reason for the cancellation."),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help="Retry key."),
    yes: bool = typer.Option(False, "--yes", help="Cancel without asking for confirmation."),  # noqa: FBT003
) -> None:
    """Cancel a run. Cancelling a finished plan withdraws it so it cannot be applied;
    cancelling a write can leave its outcome ambiguous.
    """
    with _client_errors():
        if not yes:
            if not _stdin_is_interactive():
                typer.echo(
                    "error: runs cancel needs --yes when standard input is not interactive, "
                    "because cancelling a write can leave an ambiguous outcome",
                    err=True,
                )
                raise typer.Exit(2)
            if not typer.confirm(
                f"Cancel run {_display(run_id)}? A finished plan is withdrawn; "
                "cancelling a write can leave an ambiguous outcome.",
                default=False,
            ):
                typer.echo("not cancelled", err=True)
                raise typer.Exit(1)
        client = _client(ctx)
        key = _idempotency_key(idempotency_key)
        _echo_idempotency_key(key)
        request = cast("CancelRunRequest", _request(CancelRunRequest, reason=reason))
        _echo_run(client.cancel_run(run_id, request, key))


@runs_app.command("resume")
def runs_resume(
    ctx: typer.Context,
    *,
    run_id: str = typer.Argument(..., help="Service-issued run ID whose write was interrupted."),
    expected_checksum: str = typer.Option(..., "--expected-checksum", help="Checksum printed by `runs plan`."),
    confirm_left_out: bool = typer.Option(
        False,  # noqa: FBT003
        "--confirm-left-out",
        help="Confirm that you reviewed the records the plan leaves out; required when it leaves out any.",
    ),
    reason: str | None = typer.Option(None, "--reason", help="Optional audit reason for the resume."),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help="Retry key."),
    wait: bool = typer.Option(True, "--wait/--no-wait", help="Wait for this run's resume execution."),  # noqa: FBT003
    wait_timeout: float = typer.Option(DEFAULT_WAIT_TIMEOUT, "--wait-timeout", help="Bounded wait in seconds."),
    poll_interval: float = typer.Option(DEFAULT_POLL_INTERVAL, "--poll-interval", help="Poll interval in seconds."),
) -> None:
    """Resume an interrupted apply from the run's saved position, after a `verify` passed.

    The resume applies the rest of the run's saved plan in a new execution on the same run. It writes
    the plan's values over every update that `verify` reported as differing from the plan. On an
    Infrahub destination, it reads before each create whether a node already holds the create's
    key: it creates the node when none does, writes over the node when this import wrote it, and
    otherwise refuses the create before it writes anything.
    """
    with _client_errors():
        client = _waiting_client(ctx, wait_timeout=wait_timeout, poll_interval=poll_interval)
        key = _idempotency_key(idempotency_key)
        _echo_idempotency_key(key)
        request = cast(
            "ResumeRunRequest",
            _request(
                ResumeRunRequest,
                expected_checksum=expected_checksum,
                confirm_writes=True,
                confirm_left_out=confirm_left_out,
                reason=reason,
            ),
        )
        try:
            accepted = client.resume(run_id, request, key)
        except APIError as error:
            if error.code == _LEFT_OUT_CONFIRMATION_REQUIRED:
                left_out = _left_out_refusal_count(client, run_id, error)
                count = "" if left_out is None else f" {left_out}"
                typer.echo(
                    f"resume refused: this plan leaves out{count} records; confirm with --confirm-left-out", err=True
                )
                raise typer.Exit(1) from None
            template = _RESUME_REFUSAL_HINTS.get(error.code)
            hint = None if template is None else template.format(run_id=run_id, expected_checksum=expected_checksum)
            if hint is None and error.code != _CHECKSUM_CONFLICT:
                raise
            label, fields = _error_fields(error)
            typer.echo(f"error: {label}", err=True)
            _echo_fields(fields, err=True)
            if hint is None:
                # Scenario 3: the error shows the given checksum and the saved plan's checksum.
                hint = _checksum_conflict_hint(client, run_id, expected_checksum)
            typer.echo(_display(f"hint: {hint}"), err=True)
            raise typer.Exit(1) from None
        _echo_run(accepted)
        # The run's position when the resume was accepted is where the resume starts.
        position = accepted.apply_progress.position if accepted.apply_progress is not None else None
        _echo_fields((("start_after", position),))
        try:
            completed = _wait(client, accepted, wait=wait, wait_timeout=wait_timeout, poll_interval=poll_interval)
        except RunTerminalError as error:
            _echo_stage_failure(client, error.run_id, stage="resume")
            raise
        if wait:
            _echo_run(completed)
            _echo_apply_progress(completed)


@runs_app.command("show")
def runs_show(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Service-issued run ID."),
) -> None:
    """Show one run's service record and its selected execution.

    `prefect_flow_run_url` links the flow run in the Prefect UI; it reads <none> when the Sync API has no UI address.
    For a run with a `plan` or `sync` stage, `source_read` and `destination_read` show the read state of each side
    in that stage's latest execution: `state`, `mode`, `started_at`, `ended_at`, `nodes` and `error`, without the
    keys that have no value. A side with no read state to return reads <none>. Neither line is printed when that
    execution has no read state: a run recorded before the read state, a stage the worker has not started, or a
    stage whose read state the worker could not store.
    After them, one `plan_<part>` line per part of that execution's plan step that started: `plan_waiting`,
    `plan_preparing`, `plan_comparing`, `plan_checking` and `plan_saving`. A part that ended shows its duration in
    seconds, the part that runs shows `running`, and a part that was running when the stage failed, was cancelled or
    was interrupted shows `stopped after <seconds>s`, or `stopped` when no stop time exists. No plan line is printed
    for a run recorded before these timings. The plan step lines are subject to change in a later release.
    A failed stage adds its error type and, when the run recorded them, a `cause:` and a `hint:` line.
    A `sync` that stopped after a plan that leaves out records adds a `sync stopped:` and a `hint:` line.
    A run with a write adds a `progress:` line, a `resumable:` line, one `kind` line per kind with its committed,
    uncertain and not reached operations, and one `resume` line per resume of the run. The counts are over the
    plan's positions, recorded deletes included. The uncertain operations follow the saved position: through the
    failed operation when the worker recorded it, and every remaining operation when the worker was killed or its
    last save is not known to have succeeded. While a resume runs, they are the next 500 creates and updates
    and the recorded deletes between them; while a first apply or `sync` runs, none are uncertain. A `resume`
    line counts the creates and updates that resume wrote; the `written:` line of a failed write counts those of
    every execution of the run.
    Then one `Automatic resume N:` block per decision of Sync on resuming the run's interrupted write without a
    person: whether it started, its cause, the result of its check, where it resumed, and why it did not start.
    Then `trigger_type` is `manual` for a run a person started and `scheduled` for a run a schedule started; a
    scheduled run also shows its `schedule_id` and `scheduled_start_at`, the start time of the cadence.
    A run that loaded the adapter of its source adds an `adapter:` line after `prefect_flow_run_url`, with the
    name, the version and the SHA-256 of the installed adapter directory that the run verified. The line stays as it is after
    the adapter version is removed.
    A run with a stage that received the values of a stored credential adds a `Credentials used:` section, with one
    line per stage and block: `<stage> <block>: <name> revision <number>`. The name and the revision are the ones
    recorded when the stage received the values, so a plan and its apply can show two revisions of one credential,
    and a credential that was deleted since still shows. No line holds a value.
    """
    with _client_errors():
        resource = _client(ctx).get_run(run_id)
    _echo_run(resource)
    _echo_reads(resource)
    _echo_apply_progress(resource)
    _echo_automatic_resumes(resource)
    scheduled_start = resource.run.scheduled_start_at
    _echo_fields(
        (
            ("trigger_type", resource.run.trigger_type),
            ("schedule_id", resource.run.schedule_id),
            ("scheduled_start_at", scheduled_start.isoformat() if scheduled_start is not None else None),
        )
    )
    _echo_credentials_used(resource)
    # The latest execution of each stage; the orchestration list is in run order.
    latest_by_stage = {execution.purpose: execution for execution in resource.orchestration}
    # A failed stage's cause and next action, as the run's results recorded them (FR-002).
    for key, failure in resource.run.results.items():
        if not key.endswith("_failure") or not isinstance(failure, dict):
            continue
        stage = key.removesuffix("_failure")
        latest = latest_by_stage.get(stage)
        # A verify merges its result into the run's results, so a failed verify's record stays
        # after a later verify succeeds; that record no longer describes the stage.
        if latest is not None and latest.terminal_outcome == "succeeded":
            continue
        _echo_failure_record(failure, stage=stage, err=False)
    # A `sync` that stopped after a plan that leaves out records records no `<stage>_failure`:
    # its stage result carries `failure` (spec 007 FR-012).
    stop = resource.run.results.get("failure")
    if isinstance(stop, dict):
        _echo_left_out_stop(stop, stage="sync", err=False)


@runs_app.command("results")
def runs_results(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Service-issued run ID."),
) -> None:
    """Print the results the service recorded for one run, as JSON."""
    # The API owns what a result says and what is safe to say, so this renders
    # the typed response and adds no structure of its own. `json.dumps` escapes
    # every control character it emits, which keeps recorded provider text from
    # reaching a terminal as an escape sequence.
    with _client_errors():
        resource = _client(ctx).get_results(run_id)
        typer.echo(json.dumps(resource.model_dump(mode="json"), sort_keys=True, indent=2))


class PlanActionOption(str, Enum):
    """The action of a saved plan operation, for `runs plan --detail --action`."""

    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"


@runs_app.command("plan")
def runs_plan(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Service-issued run ID."),
    *,
    detail: bool = typer.Option(
        False,  # noqa: FBT003
        "--detail",
        help="Render every saved operation, with each peer printed by its kind and identity values.",
    ),
    kind: str | None = typer.Option(
        None,
        "--kind",
        help="Filter the operations of --detail or --samples, or the problem, left-out or kept list, by destination kind.",
    ),
    action: PlanActionOption | None = typer.Option(
        None, "--action", help="Filter the operations by action; requires --detail or --samples."
    ),
    samples: int | None = typer.Option(
        None,
        "--samples",
        min=1,
        help=(
            "For each destination kind and action, print the operation count and this number of its "
            "first operations; cannot be combined with --detail, --problems, --left-out, --kept or --json."
        ),
    ),
    as_json: bool = typer.Option(
        False,  # noqa: FBT003
        "--json",
        help="Print the saved plan as one JSON object, with every peer in full; cannot be combined with another option.",
    ),
    problems: bool = typer.Option(False, "--problems", help="List every problem the plan found."),  # noqa: FBT003
    left_out: bool = typer.Option(False, "--left-out", help="List every record the plan leaves out."),  # noqa: FBT003
    kept: bool = typer.Option(
        False,  # noqa: FBT003
        "--kept",
        help="List every record the plan keeps without one optional relationship.",
    ),
    problem_type: str | None = typer.Option(
        None, "--type", help="List only the problems of this problem type; requires --problems."
    ),
) -> None:
    """Review a saved plan summary, checksum, and operations, or list its problems, left-out or kept records.

    The operations count holds only creates, updates and deletes.
    A plan with 0 operations can still leave out records: problems, left-out and kept records are not operations.
    """
    with _client_errors():
        lists = [name for name, chosen in (("problems", problems), ("left_out", left_out), ("kept", kept)) if chosen]
        if len(lists) > 1 or (lists and detail):
            raise ClientInputError(lists[1] if len(lists) > 1 else "detail")
        # Each option that cannot be combined with the others given; the first one is reported.
        refused = (
            (_TYPE_ARG, problem_type is not None and not problems),
            (_SAMPLES_ARG, samples is not None and (detail or bool(lists))),
            (_JSON_ARG, as_json and (detail or bool(lists) or (kind, action, samples) != (None, None, None))),
            (_ACTION_ARG, action is not None and bool(lists)),
        )
        for argument, is_refused in refused:
            if is_refused:
                raise ClientInputError(argument)
        client = _client(ctx)
        if as_json:
            # `json.dumps` escapes every control character, so a source value cannot reach the
            # terminal as an escape sequence, and the output keeps the real values.
            plan = client.get_plan(run_id)
            typer.echo(json.dumps(plan.model_dump(mode="json"), sort_keys=True, indent=2))
        elif problems:
            for entry in _report_pages(
                client.get_plan_problems, run_id, "get_plan_problems", problem_type=problem_type, kind=kind
            ):
                typer.echo(_problem_line(entry))
        elif left_out:
            for entry in _report_pages(client.get_plan_left_out, run_id, "get_plan_left_out", kind=kind):
                typer.echo(_left_out_line(entry))
        elif kept:
            for entry in _report_pages(client.get_plan_kept, run_id, "get_plan_kept", kind=kind):
                typer.echo(_kept_line(entry))
        else:
            _echo_plan(
                client.get_plan(run_id),
                detail=detail,
                kind=kind,
                action=action.value if action is not None else None,
                samples=samples,
            )


# A run's phase while its first execution is submitted and has not ended.
_UNFINISHED_RUN_PHASE = "accepted"
# Empty reads, one poll interval apart, after which `runs logs --follow` stops once the run has
# ended. The orchestrator stores the last lines of an execution in batches after it ends, so the
# first empty read after the end can come before them (spec 012 quickstart, scenario 3).
_FINAL_EMPTY_READS = 3
# Client operation names a protocol error reports.
_READ_RUN_LOGS = "read_run_logs"
_LIST_EVENTS = "list_events"


def _row(*columns: str) -> str:
    """Join columns with tabs, each made safe for a terminal so no value adds a column."""
    return "\t".join(_display(column) for column in columns)


def _log_row(line: RunLogLine) -> str:
    return _row(line.timestamp.isoformat(), line.stage, line.level, line.message)


def _run_ended(client: SyncClient, page: RunLogPage) -> bool:
    """Report whether the run whose log page this is can write no further line.

    The verdict of the run's latest execution decides, not the phase: an apply or a verify of a
    planned run keeps the phase `planned` while it runs. A run with no execution yet has ended
    only when its phase is no longer `accepted`.
    """
    orchestration = client.get_run(page.run_id).orchestration
    if not orchestration:
        return page.run_phase != _UNFINISHED_RUN_PHASE
    return orchestration[-1].terminal_state is not None


@runs_app.command("logs")
def runs_logs(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Service-issued run ID."),
    stage: str | None = typer.Option(None, "--stage", help=f"Only lines of this stage: {', '.join(LOG_STAGES)}."),
    follow: bool = typer.Option(
        False,  # noqa: FBT003
        "--follow",
        help=f"Read new lines every {DEFAULT_POLL_INTERVAL:g} seconds until the run ends.",
    ),
) -> None:
    """Print the lines Sync wrote during one run, oldest first: time, stage, level, message."""
    with _client_errors():
        client = _client(ctx)
        offset = 0
        # Consecutive empty reads since the run ended; `None` until it has ended.
        empty_after_end: int | None = None
        try:
            while True:
                page = client.read_run_logs(run_id, stage=stage, offset=offset)
                _echo_rows(page.items, _log_row)
                offset += len(page.items)
                if page.has_more:
                    # A page that says more follow but holds none would repeat forever.
                    if not page.items:
                        raise ProtocolError(_READ_RUN_LOGS)
                    continue
                if not follow:
                    return
                # The orchestrator stores a run's last lines a moment after its execution ends, so
                # stop only after `_FINAL_EMPTY_READS` empty reads once the run has ended.
                if page.items:
                    empty_after_end = None if empty_after_end is None else 0
                elif empty_after_end is not None or _run_ended(client, page):
                    empty_after_end = 1 if empty_after_end is None else empty_after_end + 1
                    if empty_after_end >= _FINAL_EMPTY_READS:
                        return
                sleep(DEFAULT_POLL_INTERVAL)
        except KeyboardInterrupt:
            raise typer.Exit(130) from None


def _event_details(event: EventResource) -> str | None:
    """Render the facts of an event as `key=value` pairs, or `None` when it records none.

    Each changed setting of a change event is one `<setting>=<before>-><after>` pair, with the
    values written as JSON, so a cadence with spaces stays one value; `changes=none` when the
    change altered no stored value.
    """
    if event.details is None:
        return None
    pairs = []
    for key, value in event.details.model_dump().items():
        if value is None:
            continue
        if key == "changes":
            pairs.extend(
                f"{change['field']}={json.dumps(change['before'])}->{json.dumps(change['after'])}" for change in value
            )
            if not value:
                pairs.append("changes=none")
        else:
            pairs.append(f"{key}={value.isoformat() if isinstance(value, datetime) else value}")
    return " ".join(pairs) or None


def _event_row(event: EventResource) -> str:
    primary = event.primary_resource
    columns = [
        event.occurred_at.isoformat(),
        event.event_type,
        f"{primary.kind}:{primary.id}" if primary is not None else "-",
        event.actor,
        event.outcome,
    ]
    details = _event_details(event)
    if details is not None:
        columns.append(details)
    return _row(*columns)


@app.command("events")
def events_cmd(
    ctx: typer.Context,
    *,
    run_id: str | None = typer.Option(None, "--run-id", help="Only events about this run."),
    config: str | None = typer.Option(None, "--config-id", "--config", help=_CONFIG_HELP),
    event_types: list[str] | None = typer.Option(
        None, "--type", help="Only events of this type, such as infrahub_sync.run.planned. Repeat for several."
    ),
    schedule: str | None = typer.Option(
        None, "--schedule", help=f"Only events that name this schedule. {_SCHEDULE_HELP}"
    ),
    follow: bool = typer.Option(
        False,  # noqa: FBT003
        "--follow",
        help=f"Read new events every {DEFAULT_POLL_INTERVAL:g} seconds until interrupted.",
    ),
) -> None:
    """List typed events, oldest first: time, type, resource, actor, outcome, and the facts the event records."""
    with _client_errors():
        client = _client(ctx)
        filters: dict[str, Any] = {
            "run_id": run_id,
            "config_id": _config_id(ctx, config) if config is not None else None,
            "event_types": tuple(event_types or ()),
        }
        # The related-schedule filter is sent only when given.
        if schedule is not None:
            filters["related"] = (("schedule", _resolve_schedule(client, schedule).schedule_id),)
        if not follow:
            _echo_rows(client.iter_events(**filters), _event_row)
            return
        # Events are listed oldest first and never removed, so the count printed so far is the
        # offset of the first event not yet printed. An event saved late with an earlier time
        # moves the later ones down by one, so this can skip or repeat one event.
        offset = 0
        try:
            while True:
                page = client.list_events(**filters, offset=offset)
                _echo_rows(page.items, _event_row)
                offset += len(page.items)
                if page.has_more:
                    if not page.items:
                        raise ProtocolError(_LIST_EVENTS)
                    continue
                sleep(DEFAULT_POLL_INTERVAL)
        except KeyboardInterrupt:
            raise typer.Exit(130) from None


# The action each reason of a stopped schedule needs (data-model.md, state transitions).
_STOPPED_ACTIONS = {
    "owner-not-found": (
        "another account takes the schedule over with `schedules take-over`; or an administrator or an Account "
        "Manager enables the owner's account and the schedule is resumed"
    ),
    "repeated-failures": "check the last runs of the schedule, then resume it",
}
_REASON_HELP = "Optional audit reason."
_IDEMPOTENCY_KEY_HELP = "Retry key."
_OVERLAP_POLICY_HELP = (
    "What a start does while a run of the configuration is in progress: reject skips the start, queue makes "
    "one start wait and run when the run in progress ends."
)
_START_LATE_HELP_BASE = (
    "How late the most recent start may begin after a time when the Sync service was not running, such as "
    "30m or 2h (from 1m to 7d)."
)
_START_LATE_HELP = f"{_START_LATE_HELP_BASE} The Sync API uses 1h when the option is not given."
_CHANGE_START_LATE_HELP = f"{_START_LATE_HELP_BASE} When the option is not given, the duration does not change."
_DURATION = re.compile(r"(\d+)([smhd])")
_DURATION_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


class OverlapPolicyOption(str, Enum):
    """The overlap policies of a schedule."""

    REJECT = "reject"
    QUEUE = "queue"


def _start_late_seconds(value: str | None) -> int | None:
    """Parse a duration such as `30m` or `2h` into seconds; the client sends seconds.

    Raises:
        typer.BadParameter: The value is not a whole number with one unit of `s`, `m`, `h` or `d`,
            or it is outside one minute to seven days.
    """
    if value is None:
        return None
    match = _DURATION.fullmatch(value.strip())
    if match is None:
        msg = "give a whole number with one unit: s, m, h or d, such as 30m or 2h"
        raise typer.BadParameter(msg)
    seconds = int(match.group(1)) * _DURATION_UNITS[match.group(2)]
    if not MIN_START_LATE_SECONDS <= seconds <= MAX_START_LATE_SECONDS:
        msg = "the duration must be from 1m to 7d"
        raise typer.BadParameter(msg)
    return seconds


def _resolve_schedule(client: SyncClient, value: str) -> ScheduleResource:
    """Resolve a schedule identifier or name, trying the identifier first.

    The name is matched among the schedules that are not deleted, where names are unique.
    """
    try:
        return client.get_schedule(value)
    except ClientInputError:
        # The value cannot be an identifier, so it can only be a name.
        pass
    except APIError as error:
        if not _is_not_found(error):
            raise
    matches = [schedule for schedule in client.iter_schedules() if schedule.name == value]
    if len(matches) == 1:
        return matches[0]
    if matches:
        typer.echo(_display(f"error: name '{value}' matches several schedules:"), err=True)
        for match in matches:
            typer.echo(_display(match.schedule_id), err=True)
    else:
        typer.echo(_display(f"error: no schedule has the id or name '{value}'"), err=True)
    raise typer.Exit(2)


def _time(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _echo_schedule(schedule: ScheduleResource) -> None:
    """Print every field of a schedule, one `name: value` line each."""
    open_branch = schedule.open_branch
    fields: tuple[tuple[str, object], ...] = (
        ("schedule_id", schedule.schedule_id),
        ("name", schedule.name),
        ("config_id", schedule.config_id),
        ("registry_version", schedule.registry_version),
        ("cron", schedule.cron),
        ("timezone", schedule.timezone),
        ("write_target", schedule.write_target),
        ("write_when_left_out", schedule.write_when_left_out),
        ("left_out_set_by", schedule.left_out_set_by),
        ("left_out_set_at", _time(schedule.left_out_set_at)),
        ("overlap_policy", schedule.overlap_policy),
        ("state", schedule.state),
        ("state_reason", schedule.state_reason),
        ("owner", schedule.owner),
        ("next_start_at", _time(schedule.next_start_at)),
        ("last_run_id", schedule.last_run_id),
        ("consecutive_failures", schedule.consecutive_failures),
        ("prefect_synced", schedule.prefect_synced),
        ("open_branch", open_branch.branch if open_branch is not None else None),
        ("open_branch_run_id", open_branch.run_id if open_branch is not None else None),
        ("open_proposed_change_id", open_branch.proposed_change_id if open_branch is not None else None),
        ("created_at", schedule.created_at.isoformat()),
        ("updated_at", schedule.updated_at.isoformat()),
    )
    # Fields that a Sync API without them does not return are printed only when it returns them.
    optional: tuple[tuple[str, object], ...] = (
        ("newer_version", schedule.newer_version),
        ("start_late_by_at_most_seconds", schedule.start_late_by_at_most_seconds),
        ("waiting_start_at", _time(schedule.waiting_start_at)),
    )
    _echo_fields(
        (*fields, *((name, value) for name, value in optional if value is not None), *_refusal_fields(schedule))
    )


def _refusal_fields(schedule: ScheduleResource) -> tuple[tuple[str, object], ...]:
    """Return the lines of a schedule whose runs are refused for their adapter; none when they are not (spec 031)."""
    wait = schedule.waiting_for_adapter_action
    if wait is not None:
        return (
            ("waiting_for_adapter_action", wait.configuration_name or wait.config_id),
            ("adapter_action_adapter", _adapter_label(wait)),
            ("adapter_action_reason", wait.reason),
            ("adapter_action_refused_run_id", wait.run_id),
        )
    refused = schedule.refused_for_adapter
    if refused is not None:
        return (
            ("refused_for_adapter", refused.configuration_name or refused.config_id),
            ("adapter_refusal_adapter", _adapter_label(refused)),
            ("adapter_refusal_reason", refused.reason),
            ("adapter_refusal_run_id", refused.run_id),
        )
    return ()


def _adapter_label(wait: ScheduleAdapterRefusalResource) -> str | None:
    """Return the adapter that a refused run could not load: its name, and its version when it has one."""
    if wait.adapter_name is None:
        return None
    return f"{wait.adapter_name} {wait.adapter_version}" if wait.adapter_version else wait.adapter_name


def _refusal_text(refusal: ScheduleAdapterRefusalResource) -> str:
    """Return which configuration's runs are refused, and for which adapter and cause."""
    configuration = (
        f"{refusal.configuration_name} ({refusal.config_id})"
        if refusal.configuration_name is not None
        else refusal.config_id
    )
    adapter = _adapter_label(refusal)
    refused = f"the adapter {adapter}" if adapter is not None else "their adapter"
    reason = f" ({refusal.reason})" if refusal.reason is not None else ""
    return (
        f"the runs of the configuration {configuration} are refused because they cannot load {refused}{reason}; "
        "these runs do not count as failed runs"
    )


def _adapter_refusal_warnings(refusal: ScheduleAdapterRefusalResource) -> list[str]:
    """Return the warning and the hint of a schedule whose runs are refused for a cause that no adapter action repairs.

    For ``adapter-version-not-validated``, the hint also names `configs version` and
    `schedules change`: a corrected configuration version, named by the schedule, repairs it.
    """
    hint = f"hint: `infrahub-sync runs show {refusal.run_id}` gives the cause and the next action"
    if refusal.reason == "adapter-version-not-validated":
        hint += (
            "; register a corrected configuration version with `infrahub-sync configs version`, and change the "
            "schedule to it with `infrahub-sync schedules change`"
        )
    return [f"warning: the runs of this schedule are refused for their adapter: {_refusal_text(refusal)}", hint]


def _adapter_action_warnings(wait: ScheduleAdapterRefusalResource) -> list[str]:
    """Return the warning and the hint of a schedule whose runs wait for an install (spec 031, FR-026c)."""
    return [
        f"warning: this schedule waits for an install of its adapter: {_refusal_text(wait)}",
        f"hint: `infrahub-sync runs show {wait.run_id}` gives the cause and the next action; an Adapter Manager "
        "installs another version, or an earlier version again, with `infrahub-sync adapters install`",
    ]


def _echo_schedule_warnings(schedule: ScheduleResource, *, name_it: bool = False) -> None:
    """Write the warnings that apply to a schedule to standard error; they do not change the exit code."""
    warnings: list[str] = []
    if schedule.newer_version is not None:
        warnings.append(
            f"warning: a newer version of this configuration exists: {schedule.config_id} version "
            f"{schedule.newer_version}"
        )
    if schedule.state == "stopped":
        warnings.append(f"warning: this schedule is stopped: {schedule.state_reason or 'unknown'}")
        action = _STOPPED_ACTIONS.get(schedule.state_reason or "")
        if action is not None:
            warnings.append(f"hint: {action}")
    if schedule.waiting_for_adapter_action is not None:
        warnings.extend(_adapter_action_warnings(schedule.waiting_for_adapter_action))
    elif schedule.refused_for_adapter is not None:
        warnings.extend(_adapter_refusal_warnings(schedule.refused_for_adapter))
    if not schedule.prefect_synced:
        warnings.append("warning: this schedule is not yet handed to the task manager")
    if warnings and name_it:
        # In a list, the line before the warnings names the schedule they apply to.
        warnings.insert(0, f"schedule: {schedule.schedule_id} {schedule.name}")
    for line in warnings:
        typer.echo(_display(line), err=True)


def _schedule_row(schedule: ScheduleResource) -> str:
    return _row(
        schedule.schedule_id,
        schedule.name,
        f"{schedule.config_id}@{schedule.registry_version}",
        schedule.state,
        schedule.cron,
        schedule.timezone,
        _time(schedule.next_start_at) or "-",
    )


def _echo_schedule_rows(schedules: Iterable[ScheduleResource]) -> None:
    for schedule in schedules:
        typer.echo(_schedule_row(schedule))
        _echo_schedule_warnings(schedule, name_it=True)


@schedules_app.command("create")
def schedules_create(  # pylint: disable=too-many-arguments
    ctx: typer.Context,
    *,
    name: str = typer.Option(..., "--name", help="Schedule name, unique among the schedules that are not deleted."),
    config: str = typer.Option(..., "--config", help=_CONFIG_HELP),
    version: int = typer.Option(..., "--version", min=1, help="The configuration version each run synchronizes."),
    cron: str = typer.Option(..., "--cron", help='Cron expression with five fields, such as "0 2 * * *".'),
    timezone: str = typer.Option("UTC", "--timezone", help="Time zone of the cron expression, such as Europe/Paris."),
    plan_only: bool = typer.Option(
        False,  # noqa: FBT003
        "--plan-only",
        help=_PLAN_ONLY_HELP,
    ),
    write_to_default_branch: bool = typer.Option(
        False,  # noqa: FBT003
        "--write-to-default-branch",
        help=_WRITE_TO_DEFAULT_BRANCH_HELP,
    ),
    write_when_left_out: bool | None = typer.Option(
        None, "--write-when-left-out/--no-write-when-left-out", help=_WRITE_WHEN_LEFT_OUT_HELP
    ),
    overlap_policy: OverlapPolicyOption | None = typer.Option(None, "--overlap-policy", help=_OVERLAP_POLICY_HELP),
    start_late_by_at_most: str | None = typer.Option(
        None, "--start-late-by-at-most", callback=_start_late_seconds, help=_START_LATE_HELP
    ),
    reason: str | None = typer.Option(None, "--reason", help=_REASON_HELP),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_IDEMPOTENCY_KEY_HELP),
) -> None:
    """Create a schedule that starts a `sync` run of one configuration version on a cron cadence.

    By default each run writes to a new branch and opens a proposed change for review in Infrahub.
    With `--write-to-default-branch`, each run writes to the branch that a `sync` run of the
    configuration writes to. With `--plan-only`,
    each run saves a plan and writes nothing, and the command takes no write option. The Sync API
    validates the cron expression and the time zone. The output shows the schedule with `next_start_at`.
    """
    if plan_only and (write_to_default_branch or write_when_left_out is not None):
        typer.echo(
            "error: --plan-only takes no --write-to-default-branch, --write-when-left-out or "
            "--no-write-when-left-out, because a plan schedule writes nothing",
            err=True,
        )
        raise typer.Exit(2)
    with _client_errors():
        client = _client(ctx)
        config_id = _config_id(ctx, config)
        # Sent only when given, so a request without the option keeps its body.
        given: dict[str, object] = {
            name: value
            for name, value in (
                ("operation", "plan" if plan_only else None),
                ("write_target", "default-branch" if write_to_default_branch else None),
                ("write_when_left_out", write_when_left_out),
                ("overlap_policy", None if overlap_policy is None else overlap_policy.value),
                # The callback has already turned the duration into seconds.
                ("start_late_by_at_most_seconds", start_late_by_at_most),
            )
            if value is not None
        }
        request = cast(
            "CreateScheduleRequest",
            _request(
                CreateScheduleRequest,
                name=name,
                config_id=config_id,
                registry_version=version,
                cron=cron,
                timezone=timezone,
                reason=reason,
                **given,
            ),
        )
        key = _idempotency_key(idempotency_key)
        _echo_idempotency_key(key)
        _echo_schedule(client.create_schedule(request, key))


@schedules_app.command("list")
def schedules_list(  # pylint: disable=too-many-arguments
    ctx: typer.Context,
    *,
    config: str | None = typer.Option(None, "--config", help=f"Only schedules of this configuration. {_CONFIG_HELP}"),
    state: str | None = typer.Option(
        None, "--state", help="Only schedules in this state: active, paused, stopped or deleted."
    ),
    plan_only: bool | None = typer.Option(
        None,
        "--plan-only/--plan-and-write",
        help="Only plan schedules, or only write schedules. Without either, every schedule the account may view.",
    ),
    limit: int | None = typer.Option(None, "--limit", min=1, max=MAX_LIMIT, help=_LIMIT_HELP),
    all_pages: bool = typer.Option(False, "--all", help=_ALL_HELP),  # noqa: FBT003
) -> None:
    """List schedules, newest first: schedule, name, configuration@version, state, cron, time zone, next start.

    Deleted schedules are left out unless `--state deleted` is given. A schedule that is stopped, whose runs are
    refused for their adapter, or that is not yet handed to the task manager adds warning lines on standard error.
    """
    operation = None if plan_only is None else ("plan" if plan_only else "sync")
    with _client_errors():
        client = _client(ctx)
        config_id = _config_id(ctx, config) if config is not None else None
        _echo_list(
            "schedules",
            all_pages=all_pages,
            every_item=lambda: client.iter_schedules(
                config_id=config_id, state=state, operation=operation, limit=limit
            ),
            first_page=lambda: client.list_schedules(
                config_id=config_id, state=state, operation=operation, limit=limit
            ),
            write=_echo_schedule_rows,
        )


@schedules_app.command("show")
def schedules_show(
    ctx: typer.Context,
    schedule: str = typer.Argument(..., metavar="SCHEDULE", help=_SCHEDULE_HELP),
) -> None:
    """Show every field of a schedule: its state, the reason of a stopped schedule, its last run and the count of
    consecutive failed runs. A stopped schedule adds a warning with the action its reason needs. A schedule whose
    latest run was refused for its adapter adds a warning that names the configuration and the cause, and says
    that the schedule waits for an install when an install repairs that cause.
    """
    with _client_errors():
        resource = _resolve_schedule(_client(ctx), schedule)
    _echo_schedule(resource)
    _echo_schedule_warnings(resource)


@schedules_app.command("change")
def schedules_change(  # pylint: disable=too-many-arguments
    ctx: typer.Context,
    *,
    schedule: str = typer.Argument(..., metavar="SCHEDULE", help=_SCHEDULE_HELP),
    version: int | None = typer.Option(None, "--version", min=1, help="The configuration version each run uses."),
    cron: str | None = typer.Option(None, "--cron", help="New cron expression with five fields."),
    timezone: str | None = typer.Option(None, "--timezone", help="New time zone of the cron expression."),
    plan_only: bool | None = typer.Option(
        None,
        "--plan-only/--plan-and-write",
        help=(
            "Make each run save a plan only, or plan and write (needs a write target: "
            "--write-to-branch-review or --write-to-default-branch)."
        ),
    ),
    write_to_default_branch: bool | None = typer.Option(
        None, "--write-to-default-branch/--write-to-branch-review", help=_WRITE_TARGET_CHANGE_HELP
    ),
    write_when_left_out: bool | None = typer.Option(
        None, "--write-when-left-out/--no-write-when-left-out", help=_WRITE_WHEN_LEFT_OUT_HELP
    ),
    overlap_policy: OverlapPolicyOption | None = typer.Option(None, "--overlap-policy", help=_OVERLAP_POLICY_HELP),
    start_late_by_at_most: str | None = typer.Option(
        None, "--start-late-by-at-most", callback=_start_late_seconds, help=_CHANGE_START_LATE_HELP
    ),
    reason: str | None = typer.Option(None, "--reason", help=_REASON_HELP),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_IDEMPOTENCY_KEY_HELP),
) -> None:
    """Change one or more settings of a schedule. The output shows the schedule with its new `next_start_at`.

    A change makes you the owner: the next runs record you as their actor.
    """
    changes = {
        "operation": None if plan_only is None else ("plan" if plan_only else "sync"),
        "registry_version": version,
        "cron": cron,
        "timezone": timezone,
        "write_target": None
        if write_to_default_branch is None
        else ("default-branch" if write_to_default_branch else "branch-review"),
        "write_when_left_out": write_when_left_out,
        "overlap_policy": None if overlap_policy is None else overlap_policy.value,
        # The callback has already turned the duration into seconds.
        "start_late_by_at_most_seconds": start_late_by_at_most,
    }
    if all(value is None for value in changes.values()):
        typer.echo(
            "error: schedules change needs at least one of --plan-only or --plan-and-write, --version, --cron, "
            "--timezone, "
            "--write-to-default-branch or --write-to-branch-review, "
            "--write-when-left-out or --no-write-when-left-out, --overlap-policy and --start-late-by-at-most",
            err=True,
        )
        raise typer.Exit(2)
    with _client_errors():
        client = _client(ctx)
        schedule_id = _resolve_schedule(client, schedule).schedule_id
        request = cast(
            "ChangeScheduleRequest",
            _request(
                ChangeScheduleRequest,
                **{name: value for name, value in changes.items() if value is not None},
                reason=reason,
            ),
        )
        key = _idempotency_key(idempotency_key)
        _echo_idempotency_key(key)
        _echo_schedule(client.change_schedule(schedule_id, request, key))


def _schedule_action(
    ctx: typer.Context,
    schedule: str,
    method: str,
    *,
    reason: str | None,
    idempotency_key: str | None,
) -> ScheduleResource:
    """Resolve the schedule, print the idempotency key, and send one pause, resume, delete or take-over."""
    client = _client(ctx)
    schedule_id = _resolve_schedule(client, schedule).schedule_id
    request = cast("ScheduleActionRequest", _request(ScheduleActionRequest, reason=reason))
    key = _idempotency_key(idempotency_key)
    _echo_idempotency_key(key)
    act = cast("Callable[[str, ScheduleActionRequest, str], ScheduleResource]", getattr(client, method))
    resource = act(schedule_id, request, key)
    _echo_schedule(resource)
    return resource


@schedules_app.command("pause")
def schedules_pause(
    ctx: typer.Context,
    schedule: str = typer.Argument(..., metavar="SCHEDULE", help=_SCHEDULE_HELP),
    reason: str | None = typer.Option(None, "--reason", help=_REASON_HELP),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_IDEMPOTENCY_KEY_HELP),
) -> None:
    """Pause a schedule: it starts no run until it is resumed."""
    with _client_errors():
        _schedule_action(ctx, schedule, "pause_schedule", reason=reason, idempotency_key=idempotency_key)


@schedules_app.command("resume")
def schedules_resume(
    ctx: typer.Context,
    schedule: str = typer.Argument(..., metavar="SCHEDULE", help=_SCHEDULE_HELP),
    reason: str | None = typer.Option(None, "--reason", help=_REASON_HELP),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_IDEMPOTENCY_KEY_HELP),
) -> None:
    """Make a paused schedule active, or a stopped schedule whose reason no longer holds."""
    with _client_errors():
        _schedule_action(ctx, schedule, "resume_schedule", reason=reason, idempotency_key=idempotency_key)


@schedules_app.command("delete")
def schedules_delete(
    ctx: typer.Context,
    schedule: str = typer.Argument(..., metavar="SCHEDULE", help=_SCHEDULE_HELP),
    reason: str | None = typer.Option(None, "--reason", help=_REASON_HELP),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_IDEMPOTENCY_KEY_HELP),
    yes: bool = typer.Option(False, "--yes", help="Delete without asking for confirmation."),  # noqa: FBT003
) -> None:
    """Delete a schedule. Its record and its runs are kept, and a run in progress is not cancelled.

    The open branch and proposed change of the schedule stay in Infrahub; the output names them.
    """
    with _client_errors():
        if not yes:
            if not _stdin_is_interactive():
                typer.echo("error: schedules delete needs --yes when standard input is not interactive", err=True)
                raise typer.Exit(2)
            if not typer.confirm(f"Delete schedule {_display(schedule)}? It starts no further run.", default=False):
                typer.echo("not deleted", err=True)
                raise typer.Exit(1)
        resource = _schedule_action(ctx, schedule, "delete_schedule", reason=reason, idempotency_key=idempotency_key)
    open_branch = resource.open_branch
    if open_branch is not None:
        kept = (
            f"the branch {open_branch.branch} stays in Infrahub"
            if open_branch.proposed_change_id is None
            else f"the branch {open_branch.branch} and the proposed change {open_branch.proposed_change_id} "
            "stay in Infrahub"
        )
        typer.echo(_display(kept))


@schedules_app.command("take-over")
def schedules_take_over(
    ctx: typer.Context,
    schedule: str = typer.Argument(..., metavar="SCHEDULE", help=_SCHEDULE_HELP),
    reason: str | None = typer.Option(None, "--reason", help=_REASON_HELP),
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_IDEMPOTENCY_KEY_HELP),
) -> None:
    """Become the owner of a schedule.

    Its runs then record you as their actor, and the Sync API checks at each start that your account is active.
    A schedule that stopped because its owner's account is disabled or deleted becomes active again.
    """
    with _client_errors():
        _schedule_action(ctx, schedule, "take_over_schedule", reason=reason, idempotency_key=idempotency_key)


INFRAHUB_TOKEN_VARIABLE = "INFRAHUB_API_TOKEN"
_DEMO_RERUN_NOTE = "note: the demo schema is already loaded; run the command again to complete the registration"


def _echo_preparation(result: demo_prepare.PreparationResult) -> None:
    typer.echo(_display(f"schema: {result.schema} ({result.schema_files} files)"))
    typer.echo(
        _display(
            f"configuration: {result.configuration} {result.name}, "
            f"config_id {result.config_id}, version {result.version}"
        )
    )
    if result.same_name > 1:
        typer.echo(
            _display(
                f"note: {result.same_name} configurations are named {result.name}; "
                f"the newest, {result.config_id}, was used"
            )
        )
    typer.echo(_display(f"netbox: {result.netbox_url}"))
    typer.echo(_display(f"infrahub: {result.infrahub_url}"))
    if result.branch is not None:
        typer.echo(_display(f"branch: {result.branch_state} {result.branch}"))


@demo_prepare_app.command("netbox")
def demo_prepare_netbox_cmd(
    ctx: typer.Context,
    *,
    netbox_url: str = typer.Option(
        ..., "--netbox-url", help="NetBox address written into the sync configuration: the address the worker uses."
    ),
    infrahub_url: str = typer.Option(
        ..., "--infrahub-url", help="Infrahub address written into the sync configuration: the address the worker uses."
    ),
    infrahub_address: str | None = typer.Option(
        None,
        "--infrahub-address",
        help="Infrahub address this command uses to load the schema. Defaults to --infrahub-url.",
    ),
    schema_timeout: float = typer.Option(
        demo_prepare.DEFAULT_SCHEMA_TIMEOUT,
        "--schema-timeout",
        help="Seconds to wait for Infrahub to apply the schema.",
    ),
    branch: str | None = typer.Option(
        None,
        "--branch",
        help=(
            "Infrahub branch to create for the import, after the schema load. An existing branch is kept "
            "when it holds the schema of main, and refused otherwise."
        ),
    ),
    reason: str | None = typer.Option(None, "--reason", help="Optional audit reason for the registration."),
    as_json: bool = typer.Option(False, "--json", help="Print the result as one JSON object."),  # noqa: FBT003
) -> None:
    """Prepare the NetBox demo import: load its schema, create the import branch, register `from-netbox`.

    Before you run it, a Credential Manager stores the credentials that the configuration names:

    infrahub-sync credentials create netbox-token

    infrahub-sync credentials create infrahub-token

    An administrator also installs the NetBox adapter from an adapter source, for example:

    infrahub-sync adapters install --source <adapter source> --ref <tag or commit> --directory adapters/netbox --reason "NetBox demo"

    The registration of the configuration is refused while no version of the NetBox adapter is installed.

    Use an Infrahub that holds no other schema.

    Set INFRAHUB_API_TOKEN to an Infrahub API token that can load a schema and create a branch.

    --netbox-url and --infrahub-url are the addresses the Sync worker uses, not the ones this machine uses.

    A worker in a container reaches a server on the Docker host through host.docker.internal, not localhost.

    Docker Desktop, OrbStack and the development stack resolve host.docker.internal to the Docker host.

    On Linux, the worker of the root Compose file does not resolve it.

    Add `host.docker.internal:host-gateway` to the worker's `extra_hosts`, or give an address the worker resolves.

    A second run with the same addresses changes nothing. It never plans or applies.
    """
    token = os.environ.get(INFRAHUB_TOKEN_VARIABLE, "")
    if not token:
        typer.echo(f"error: {INFRAHUB_TOKEN_VARIABLE} is not set", err=True)
        typer.echo(f"hint: set {INFRAHUB_TOKEN_VARIABLE} to an Infrahub API token that can load a schema", err=True)
        raise typer.Exit(2)
    refused = demo_prepare.refused_address_option(netbox_url, infrahub_url, infrahub_address)
    if refused is not None:
        typer.echo(f"error: {refused} must not carry a user name or password (user:password@)", err=True)
        typer.echo(f"hint: give {refused} as scheme://host[:port], without user:password@", err=True)
        raise typer.Exit(2)
    if branch is not None and not branch.strip():
        typer.echo("error: --branch must not be empty", err=True)
        typer.echo("hint: give --branch the name of the Infrahub branch to create, or leave the option out", err=True)
        raise typer.Exit(2)
    with _client_errors():
        _positive_duration(schema_timeout, "schema_timeout")
        client = _client(ctx)
        try:
            result = demo_prepare.prepare(
                client,
                netbox_url=netbox_url,
                infrahub_url=infrahub_url,
                infrahub_address=infrahub_address,
                token=token,
                schema_timeout=schema_timeout,
                reason=reason,
                branch=branch,
            )
        except DemoError as error:
            typer.echo("error: demo preparation stopped", err=True)
            typer.echo(_display(f"cause: {error}"), err=True)
            raise typer.Exit(1) from None
        except SyncClientError as error:
            # The schema load runs first and raises `DemoError`, so a Sync client error here
            # comes from the registration, after the schema was loaded.
            exit_code = _echo_client_error(error)
            _forget_refused_session(error)
            if not isinstance(error, ClientInputError):
                typer.echo(_DEMO_RERUN_NOTE, err=True)
            raise typer.Exit(exit_code) from None
    if as_json:
        typer.echo(json.dumps(result.as_dict(), sort_keys=True))
    else:
        _echo_preparation(result)
