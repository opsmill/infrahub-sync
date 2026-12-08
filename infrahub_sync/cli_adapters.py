# pylint: disable=too-many-lines  # every adapter command, its refusal messages and the printing of its answers
"""The CLI commands of the adapters: build, install, build-status, activate, list, show, history and remove.

`infrahub_sync/cli.py` calls `register` once, with the helpers that every command shares. This
module imports nothing from `cli.py`, so the two modules do not import each other.

To add an `adapters` subcommand, define a function decorated with `@adapters_app.command(...)` in
this module.

`adapters build` works with no Sync API, no session and no token: it reads an adapter project on the
computer of the author and writes an adapter file. It reads neither `--api-url` nor
`INFRAHUB_SYNC_API_URL`. Every other command is a Sync API client command.

The client keeps no message text of an answer (see the secret-redaction guideline), so a refusal of
an adapter route is printed with a fixed text for its code and with the cause that the Sync API
states in `details`: the field, the limit, or each finding.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn, cast
from uuid import uuid4

import typer

from infrahub_sync import cli_adapter_access
from infrahub_sync.adapter_files.git_references import directory_refusal, reference_refusal
from infrahub_sync.client import APIError, ConfigsAPIError
from infrahub_sync.client.models import MAX_LIMIT, AdapterActionResource

if TYPE_CHECKING:
    from infrahub_sync.cli_accounts import CommandSupport
    from infrahub_sync.client import (
        AdapterActiveVersionResource,
        AdapterBuildResource,
        AdapterDetailResource,
        AdapterResource,
        AdapterSourceResource,
        AdapterVersionResource,
        SyncClient,
        SyncClientError,
    )

adapters_app = typer.Typer(
    help=(
        "Build an adapter file, and list and view the adapters of the Sync API with their active version, their "
        "history and their build jobs. Installing and activating require Adapter Manager or an administrator. "
        "Removing a kept version requires an administrator."
    )
)
# Fixed text for each refusal of the adapter routes, by code.
ADAPTER_ERROR_MESSAGES = {
    "adapter-file-unreadable": "the file is not a zip archive that follows the rules of an adapter file",
    "adapter-file-too-large": "the file passes a limit of the deployment; nothing was stored",
    "adapter-declaration-missing": "the file has no infrahub-sync-adapter.json at its root",
    "adapter-declaration-invalid": "the declaration of the file breaks a rule of its format",
    "adapter-format-unsupported": "the declaration has a format version that this Sync release does not read",
    "adapter-sync-version-unsupported": "the adapter does not support the version of this Sync API",
    "adapter-platform-mismatch": (
        "the file was built for another Python version or processor type than the Sync API runs on, or its "
        "declaration states another platform than its content has"
    ),
    "adapter-library-provided": "the file carries a library that Sync provides",
    "adapter-library-version": "the file requires a library version that is neither provided by Sync nor carried",
    "adapter-library-missing": "the file requires a library that is neither provided by Sync nor carried",
    "adapter-module-collision": "the file holds a module with the name of a module of Sync, of a provided library "
    "or of the Python standard library",
    "adapter-file-unexpected-member": "the file holds a member that no carried library and no part of the adapter "
    "accounts for, or that Python would run by itself",
    "adapter-file-record-mismatch": "a RECORD file of the file states a SHA-256 that differs from the content of "
    "the member it names",
    "adapter-entry-outside-file": "the declaration names an adapter class in a module that the file does not hold",
    "adapter-compiled-code-not-supported": (
        "the package of the adapter holds compiled code; an adapter with compiled code of its own is not supported, "
        "and compiled code is accepted only in a library that the file carries"
    ),
    "adapter-version-active": (
        "the version is the active version of its adapter, so nothing changed; to remove it, make another version "
        "active with `infrahub-sync adapters activate` or install a new version with `infrahub-sync adapters install`"
    ),
    "adapter-version-not-kept": (
        "the file of this version was removed, so it cannot be made active; an install of the same version stores "
        "it again (`infrahub-sync adapters install`)"
    ),
    "adapter-not-found": "no adapter has this name: it has no installed or removed version",
    "adapter-version-exists": (
        "this adapter version is installed with another checksum; an adapter version does not change, so give "
        "the file another version"
    ),
    "adapter-version-not-found": "no adapter version has this name and this version",
    "object-store-unavailable": "the Sync API could not store the file, and nothing was recorded; run the command again",
    "adapter-name-reserved": (
        "the declaration names a reserved adapter name: `infrahub`, `genericrestapi` or an adapter of the Sync image; "
        "an adapter of the image is installed from an adapter source of https://github.com/opsmill/infrahub-sync at "
        "one of its tags, or from a prebuilt file with `infrahub-sync adapters install --file FILE "
        "--allow-reserved-name`, which takes the origin of the file on trust; `infrahub` and `genericrestapi` are "
        "never installed"
    ),
    "adapter-source-invalid": "the source archive breaks a rule of an adapter project; nothing was stored",
    "adapter-source-too-large": "the source archive passes a limit of the deployment; nothing was stored",
    "adapter-source-lock-missing": "the project has no uv.lock; run `uv lock` in the project directory",
    "adapter-source-lock-unreadable": "the uv.lock of the project cannot be read, or does not agree with pyproject.toml",
    "adapter-source-local-path": (
        "the uv.lock takes a library from a local path, a Git repository or an address; publish the library to the "
        "package index, and lock the project again"
    ),
    "adapter-source-installer-arguments": (
        "the project states installer-arguments, which a build does not accept; the deployment adds an index in "
        "INFRAHUB_SYNC_BUILD_EXTRA_INDEX_URLS of the build worker"
    ),
    "adapter-source-compiled-code": (
        "the package of the adapter holds compiled code; an adapter with compiled code of its own is not supported"
    ),
    "adapter-source-builds-disabled": (
        "building from source is turned off on this deployment (INFRAHUB_SYNC_SOURCE_BUILDS is false), so the Sync "
        "API accepts no project directory and no adapter source, --check included; build the prebuilt adapter file "
        "with `infrahub-sync adapters build` on a computer with network, and install it with "
        "`infrahub-sync adapters install --file`"
    ),
    "adapter-build-not-found": "no build job has this identifier",
    "adapter-source-address-invalid": (
        "the address of an adapter source must be an https:// address with a host, and with no user, no password, "
        "no query and no fragment; the token is read on its own"
    ),
    "adapter-source-token-invalid": "a token holds printable characters only",
    "adapter-source-exists": (
        "an adapter source already has this name; change its token with `infrahub-sync adapters sources set-token`, "
        "or delete it and create another to change its address"
    ),
    "adapter-source-not-found": "no adapter source has this name",
    "adapter-source-in-use": (
        "a build job of the adapter source is waiting or building, so it was not deleted; delete it once the job "
        "ended (`infrahub-sync adapters build-status`)"
    ),
    "schedule-version-not-valid-for-adapter": (
        "the configuration version has an error finding with the active version of its adapter, so nothing was "
        "stored; name a configuration version that is valid with it (`infrahub-sync configs version`), or install "
        "or activate another version of the adapter"
    ),
}
# The most findings of one refusal that the command prints, and the most characters of each.
_MAX_FINDINGS = 20
_MAX_FINDING_LENGTH = 500
_ARGUMENT_EXIT = 2
_JSON_HELP = "Print the answer of the Sync API as JSON."
_NAME_HELP = "Name of the adapter, as a configuration package names it in `source.name`."
_KEY_HELP = (
    "Key of this request. A new key is generated and printed when omitted. Running the command again with the "
    "same key returns the first answer."
)


class _Registered:
    """Hold the helpers that `register` received, for the commands of this module."""

    support: CommandSupport | None = None


def _support() -> CommandSupport:
    support = _Registered.support
    if support is None:
        message = "the adapter commands are not registered"
        raise RuntimeError(message)
    return support


def _fail(message: str) -> NoReturn:
    """Print one error line and end a command that sent no request."""
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(_ARGUMENT_EXIT)


def _finding_text(finding: object) -> str | None:
    """Return one finding of a refusal as `code: message`, bounded, or nothing for another shape.

    A finding of a configuration version starts with `version N:`, so the line says which version
    of the configuration it comes from.
    """
    if not isinstance(finding, dict):
        return None
    document = cast("dict[str, object]", finding)
    code, message = document.get("code"), document.get("message")
    if not isinstance(code, str) or not isinstance(message, str):
        return None
    version = document.get("registry_version")
    prefix = f"version {version}: " if isinstance(version, int) and not isinstance(version, bool) else ""
    return f"{prefix}{code}: {message}"[:_MAX_FINDING_LENGTH]


def _use_fields(details: dict[str, object]) -> tuple[tuple[str, object], ...]:
    """Return one field for each configuration and each schedule of a refusal `adapter-version-in-use`.

    At most twenty of each are printed, then the number of the others.
    """
    fields: list[tuple[str, object]] = []
    for key, label, identifier in (
        ("configurations", "configuration", "config_id"),
        ("schedules", "schedule", "schedule_id"),
    ):
        uses = details.get(key)
        if not isinstance(uses, list):
            continue
        for use in uses[:_MAX_FINDINGS]:
            if not isinstance(use, dict) or not isinstance(use.get(identifier), str):
                continue
            name = use.get("name")
            shown = f"{name if isinstance(name, str) else '<none>'} ({use[identifier]}"
            version = use.get("registry_version")
            if isinstance(version, int) and not isinstance(version, bool):
                shown += f", version {version}"
            fields.append((label, f"{shown})"[:_MAX_FINDING_LENGTH]))
        if len(uses) > _MAX_FINDINGS:
            fields.append((f"more_{key}", len(uses) - _MAX_FINDINGS))
    return tuple(fields)


def error_fields(error: SyncClientError) -> tuple[tuple[str, object], ...]:
    """Return the fixed message and the cause of a refusal of an adapter route, as more error fields.

    The cause comes from ``details`` of the answer: ``field`` for a declaration, ``limit`` and
    ``maximum`` for a limit, one ``finding`` for each finding of the library checks, and one
    ``configuration`` and one ``schedule`` for each use of an adapter version that cannot be
    removed. Any other error has no such field.
    """
    if not isinstance(error, APIError) or isinstance(error, ConfigsAPIError):
        return ()
    message = ADAPTER_ERROR_MESSAGES.get(error.code)
    if message is None:
        return ()
    fields: list[tuple[str, object]] = [("message", message)]
    details = error.details or {}
    for name in ("field", "limit", "config_id", "library", "name"):
        if isinstance(details.get(name), str):
            fields.append((name, details[name]))
    maximum = details.get("maximum")
    if isinstance(maximum, int) and not isinstance(maximum, bool):
        fields.append(("maximum", maximum))
    fields.extend(_use_fields(details))
    findings = details.get("findings")
    if isinstance(findings, list):
        texts = [text for text in map(_finding_text, findings[:_MAX_FINDINGS]) if text is not None]
        fields.extend(("finding", text) for text in texts)
        if len(findings) > _MAX_FINDINGS:
            fields.append(("more_findings", len(findings) - _MAX_FINDINGS))
    return tuple(fields)


def _version_fields(version: AdapterVersionResource) -> tuple[tuple[str, object], ...]:
    return (
        ("adapter", version.name),
        ("version", version.version),
        ("state", version.state),
        ("kept", version.kept),
        ("active", version.active),
        ("origin", version.origin),
        ("sha256", version.sha256),
        ("size_bytes", version.size_bytes),
        ("python_tag", version.python_tag),
        ("platform", version.platform),
        ("sync_versions", version.sync_versions),
        ("supports_this_sync_version", version.supports_this_sync_version),
        ("registered_by", version.registered_by),
        ("registered_at", version.registered_at.isoformat()),
    )


def _source_text(source: AdapterSourceResource | None, *, reserved_name_override: bool = False) -> str:
    """Return the kind of a source, with the adapter source, the reference, the directory and the commit.

    A prebuilt file installed under a reserved name with --allow-reserved-name reads
    ``file under a reserved name``.
    """
    if source is None:
        return "-"
    if source.kind == "file" and reserved_name_override:
        return "file under a reserved name"
    if source.kind != "adapter-source":
        return source.kind
    parts = (source.adapter_source, source.reference, source.directory, source.commit)
    return " ".join(["adapter-source", *(part or "-" for part in parts)])


def _origin_text(active: AdapterActiveVersionResource) -> str:
    """Return the origin column: who made the version available, and the kind of its source."""
    if active.origin == "image":
        return active.origin_text
    return f"{active.origin_text} {_source_text(active.source, reserved_name_override=active.reserved_name_override)}"


def _adapter_row(adapter: AdapterResource) -> str:
    display = _support().display
    active = adapter.active
    columns: tuple[object, ...] = (
        adapter.name,
        "-" if active is None else active.version,
        "-" if active is None else _origin_text(active),
        "-" if active is None else ("supported" if active.supports_this_sync_version else "not-supported"),
        f"{len(adapter.kept_versions)} kept",
        f"{adapter.configurations} configurations",
        f"newer: {adapter.newer_maintained_version}" if adapter.newer_maintained_version else "",
    )
    return "\t".join(display(column) for column in columns).rstrip("\t")


def _echo_json(document: object) -> None:
    # `json.dumps` escapes control characters, so the output is safe for a terminal as it is.
    typer.echo(json.dumps(document, sort_keys=True, indent=2))


@adapters_app.command("list")
def adapters_list(
    ctx: typer.Context,
    name: str | None = typer.Option(None, "--name", help="List this adapter only."),
    limit: int | None = typer.Option(None, "--limit", min=1, max=MAX_LIMIT, help="Most adapters to print."),
    cursor: str | None = typer.Option(None, "--cursor", help="Start after the page that printed this cursor."),
    as_json: bool = typer.Option(False, "--json", help=_JSON_HELP),  # noqa: FBT003
) -> None:
    """List the adapters, one row for each: the active version, its origin, its support and the counts.

    The columns are the name, the active version, its origin (`from the Sync image`, or `installed through the
    Sync API` with the kind of its source), whether it supports the version of this Sync API
    (`supported` or `not-supported`), the number of kept versions, the number of configurations whose
    latest version names the adapter, and the newer version that a start added, when there is one.
    The rows are ordered by name. When more adapters follow, the command prints the cursor of the
    next page on standard error.
    """
    support = _support()
    with support.client_errors():
        page = support.client(ctx).list_adapters(name, limit=limit, cursor=cursor)
        if as_json:
            _echo_json(page.model_dump(mode="json"))
            return
        if not page.items and cursor is None:
            typer.echo("no adapter is installed", err=True)
        for adapter in page.items:
            typer.echo(_adapter_row(adapter))
        if page.next_cursor is not None:
            # On stderr, so the rows on stdout stay the complete answer to read or parse.
            typer.echo(f"more adapters: rerun with --cursor {support.display(page.next_cursor)}", err=True)


@adapters_app.command("show")
def adapters_show(
    ctx: typer.Context,
    name: str = typer.Argument(..., help=_NAME_HELP),
    version: str | None = typer.Argument(None, help="Version of the adapter, for example 1.5.0."),
    declaration: bool = typer.Option(
        False,  # noqa: FBT003
        "--declaration",
        help="With VERSION, also print the declaration of the adapter file as JSON.",
    ),
    as_json: bool = typer.Option(False, "--json", help=_JSON_HELP),  # noqa: FBT003
) -> None:
    """View an adapter: its active version, its versions, and the configurations that are not valid.

    Without VERSION, the command prints the active version with its origin and source, the newer
    version that a start added, one line for each version, kept or removed, and one line for each
    configuration version that is not valid with the active version. With VERSION, it prints the
    fields of that version, whether it is active and kept, and with --declaration the declaration of
    the adapter file as JSON after the fields.
    """
    support = _support()
    with support.client_errors():
        client = support.client(ctx)
        if version is None:
            if declaration:
                _fail("--declaration needs a VERSION")
            adapter = client.get_adapter(name)
            if as_json:
                _echo_json(adapter.model_dump(mode="json"))
                return
            _echo_adapter(adapter)
            return
        detail = client.get_adapter_version(name, version)
        if as_json:
            _echo_json(detail.model_dump(mode="json"))
            return
        support.echo_fields(_version_fields(detail))
        if declaration:
            _echo_json(detail.declaration)


def _echo_adapter(adapter: AdapterDetailResource) -> None:
    """Print the page of one adapter."""
    support = _support()
    active = adapter.active
    fields: list[tuple[str, object]] = [("adapter", adapter.name)]
    if active is None:
        fields.append(("active_version", None))
    else:
        fields.extend(
            (
                ("active_version", active.version),
                ("sha256", active.sha256),
                ("origin", _origin_text(active)),
                ("supports_this_sync_version", active.supports_this_sync_version),
                ("activated_by", active.activated_by),
                ("activated_at", None if active.activated_at is None else active.activated_at.isoformat()),
            )
        )
    fields.extend(
        (
            ("newer_maintained_version", adapter.newer_maintained_version),
            ("configurations", adapter.configurations),
        )
    )
    fields.extend(
        ("version", f"{item.version} {'kept' if item.kept else 'removed'}{' active' if item.active else ''}")
        for item in adapter.versions
    )
    fields.extend(
        ("not_valid", f"{item.name or '<none>'} ({item.config_id}, version {item.registry_version})")
        for item in adapter.configurations_not_valid
    )
    support.echo_fields(tuple(fields))


@adapters_app.command("history")
def adapters_history(
    ctx: typer.Context,
    name: str = typer.Argument(..., help=_NAME_HELP),
    limit: int | None = typer.Option(None, "--limit", min=1, max=MAX_LIMIT, help="Most entries to print."),
    cursor: str | None = typer.Option(None, "--cursor", help="Start after the page that printed this cursor."),
    as_json: bool = typer.Option(False, "--json", help=_JSON_HELP),  # noqa: FBT003
) -> None:
    """View the history of an adapter: each install, activation and activation by a start, newest first.

    One row for each entry: the time, the action, the version, the version active before, the
    account, the source, whether the file is still kept, the number of configurations that were not
    valid, and the reason. The source of a prebuilt file installed under a reserved name with
    `adapters install --file --allow-reserved-name` reads "file under a reserved name".
    """
    support = _support()
    with support.client_errors():
        page = support.client(ctx).adapter_history(name, limit=limit, cursor=cursor)
        if as_json:
            _echo_json(page.model_dump(mode="json"))
            return
        for entry in page.items:
            columns: tuple[object, ...] = (
                entry.recorded_at.isoformat(),
                entry.action,
                entry.version,
                f"before {entry.previous_version or '-'}",
                entry.actor,
                _source_text(entry.source, reserved_name_override=entry.reserved_name_override),
                "kept" if entry.file_kept else "removed",
                f"{entry.invalid_configurations} not valid",
                entry.reason,
            )
            typer.echo("\t".join(support.display(column) for column in columns))
        if page.next_cursor is not None:
            typer.echo(f"more entries: rerun with --cursor {support.display(page.next_cursor)}", err=True)


_INSTALL_REASON_HELP = "Why the version is installed. The history entry and the event record it."
_ACTIVATE_REASON_HELP = "Why the version is made active. The history entry and the event record it."
_ACTION_CHECK_HELP = "Validate the configurations and print the result, and change nothing."
_ACTION_YES_HELP = "Change the active version without asking for confirmation."
_NOT_VALID_HINT = (
    "the runs of these configuration versions are refused with adapter-version-not-validated until each is "
    "replaced: register a new configuration version with `infrahub-sync configs version`, and change each "
    "schedule to it with `infrahub-sync schedules change`"
)


def _confirm(prompt: str, *, yes: bool, check: bool) -> None:
    """Ask for confirmation before an action that changes the active version, as `adapters remove` does.

    Nothing is asked with --yes or --check. When standard input is not a terminal, the command sends
    no request and exits with the code 2.
    """
    support = _support()
    if yes or check:
        return
    if not support.stdin_is_interactive():
        _fail(
            "standard input is not a terminal, so no confirmation can be asked; pass --yes to go on, or --check to "
            "print the result and change nothing"
        )
    if not typer.confirm(support.display(prompt), default=False, err=True):
        typer.echo("nothing changed", err=True)
        raise typer.Exit(1)


def _echo_action(action: AdapterActionResource) -> None:
    """Print the answer of an install or an activation: the version, the warning and the counts (FR-053)."""
    support = _support()
    support.echo_fields(
        (
            ("adapter", action.adapter.name),
            ("version", action.adapter.version),
            ("sha256", action.adapter.sha256),
            ("previous_version", action.previous_version),
            ("check", action.check),
            ("history_id", action.history_id),
        )
    )
    if not action.libraries_checked:
        typer.echo("libraries not checked: --check reads only the declaration")
    for item in action.configurations_not_valid:
        versions = []
        for version in item.versions:
            notes = (["latest"] if version.latest else []) + [
                f"schedule {schedule.name}" for schedule in version.schedules
            ]
            versions.append(
                f"{version.registry_version} ({', '.join(notes)})" if notes else str(version.registry_version)
            )
        typer.echo(
            support.display(f"not_valid: {item.name or '<none>'} ({item.config_id}): versions {', '.join(versions)}")
        )
        for finding in item.findings[:_MAX_FINDINGS]:
            line = f"finding: version {finding.registry_version}: {finding.code}: {finding.location or '/'}"
            typer.echo(support.display(line[:_MAX_FINDING_LENGTH]))
        if len(item.findings) > _MAX_FINDINGS:
            typer.echo(f"more_findings: {len(item.findings) - _MAX_FINDINGS}")
    support.echo_fields((("validated", action.summary.validated), ("not_valid", action.summary.not_valid)))
    if action.summary.not_valid:
        typer.echo(
            f"warning: {action.summary.not_valid} configuration{'' if action.summary.not_valid == 1 else 's'} "
            f"{'is' if action.summary.not_valid == 1 else 'are'} not valid with version "
            f"{support.display(action.adapter.version)} of the adapter {support.display(action.adapter.name)}; "
            f"{_NOT_VALID_HINT}",
            err=True,
        )


_INSTALL_DIRECTORY_HELP = (
    "Directory of an adapter project to install from its source: pyproject.toml, uv.lock, "
    "infrahub-sync-adapter.json and the package of the adapter."
)
_NO_WAIT_HELP = "Print the identifier of the build job and exit; `infrahub-sync adapters build-status` reads it later."
_SOURCE_HELP = (
    "Name of an adapter source (`infrahub-sync adapters sources list`) to install from, with --ref. The command "
    "sends no token and no address."
)
_REF_HELP = (
    "With --source: the tag or the full commit SHA to read. A reserved adapter name is installed only from the "
    "OpsMill repository at one of its tags."
)
_REPOSITORY_DIRECTORY_HELP = (
    "With --source: the directory of the repository that holds the project; its root by default."
)
_ALLOW_RESERVED_NAME_HELP = (
    "With --file: accept a file whose declaration names an adapter of the Sync image, such as a file attached to "
    "an adapter release, for a site with no network. Sync does not check where the file comes from, so its origin "
    "is taken on trust; the history entry and the event record it. `infrahub` and `genericrestapi` stay refused."
)
_RESERVED_NAME_WARNING = (
    "warning: the adapter name {name} is reserved: the Sync image carries this adapter. Version {version} {verb} "
    "from a prebuilt file because of --allow-reserved-name; Sync does not check where the file comes from, so its "
    "origin is taken on trust"
)
# How long the command waits between two reads of a build job, in seconds.
_POLL_SECONDS = 2.0
_STOPPED_WAITING = "stopped waiting; the build job goes on, and `infrahub-sync adapters build-status {job}` reads it"


_BUILDS_DISABLED = "adapter-source-builds-disabled"
_BUILDS_DISABLED_STATUS = 422


def _require_lock(directory: Path) -> None:
    """End the command with no request sent when the project has no ``uv.lock`` (FR-060)."""
    if not (directory / "uv.lock").is_file():
        typer.echo("error: the project has no uv.lock", err=True)
        typer.echo("hint: run `uv lock` in the project directory, then run the command again", err=True)
        raise typer.Exit(1)


def _require_source_builds(client: SyncClient) -> None:
    """Read ``GET /api/me`` and refuse, as the Sync API would, when source builds are turned off (FR-068a).

    The refusal is printed as a refusal of the install route, with its code and its message, before
    anything is packed or sent.

    Raises:
        APIError: ``422 adapter-source-builds-disabled`` in prebuilt-only mode.
    """
    if not client.me().source_builds:
        raise APIError(_BUILDS_DISABLED_STATUS, _BUILDS_DISABLED)


def _pack(directory: Path) -> bytes:
    """Pack an adapter project into a source archive, or end the command with no request sent (FR-060)."""
    # Imported here, so that starting another command does not read the rules of a source.
    # pylint: disable-next=import-outside-toplevel
    from infrahub_sync.adapter_files.source_archive import SourceArchiveError, pack_project

    display = _support().display
    try:
        return pack_project(directory)
    except SourceArchiveError as error:
        if error.code == "adapter-source-lock-missing":
            typer.echo("error: the project has no uv.lock", err=True)
            typer.echo("hint: run `uv lock` in the project directory, then run the command again", err=True)
        else:
            typer.echo(display(f"error: {error}"), err=True)
            typer.echo(f"code: {error.code}", err=True)
        raise typer.Exit(1) from None


def _echo_job(job: AdapterBuildResource) -> None:
    support = _support()
    fields: list[tuple[str, object]] = [("build_job_id", job.build_job_id), ("state", job.state)]
    if job.adapter is not None:
        fields.extend((("adapter", job.adapter.name), ("version", job.adapter.version)))
    support.echo_fields(tuple(fields))


def _wait(client: SyncClient, job: AdapterBuildResource, *, quiet: bool) -> AdapterBuildResource:
    """Read the build job until it is `built` or `failed`, and print each state once unless `quiet`."""
    support = _support()
    shown = job.state
    try:
        while not job.ended:
            time.sleep(_POLL_SECONDS)
            job = client.get_adapter_build(job.build_job_id)
            if job.state != shown and not quiet:
                support.echo_fields((("state", job.state),))
            shown = job.state
    except KeyboardInterrupt:
        typer.echo(support.display(_STOPPED_WAITING.format(job=job.build_job_id)), err=True)
        raise typer.Exit(130) from None
    return job


def _finish_job(job: AdapterBuildResource, *, as_json: bool) -> None:
    """Print the result of an ended build job, in the form of `adapters install`, and exit 1 for a failure.

    A failed job prints its cause and the fixed message of the Sync API. A refused install raises the
    refusal, which the command prints with its code and its cause, as a refused install of a file.
    """
    support = _support()
    if as_json:
        _echo_json(job.model_dump(mode="json"))
    if job.state == "failed":
        if not as_json:
            typer.echo("error: the build job failed", err=True)
            support.echo_fields((("code", job.cause), ("message", job.message)), err=True)
        raise typer.Exit(1)
    install = job.install
    if not isinstance(install, dict):
        return
    error = install.get("error")
    if isinstance(error, dict):
        if as_json:
            raise typer.Exit(1)
        status, code, details = error.get("status"), error.get("code"), error.get("details")
        raise APIError(
            status if isinstance(status, int) else 422,
            code if isinstance(code, str) else "adapter-install-refused",
            details=details if isinstance(details, dict) else None,
        )
    if not as_json:
        _echo_action(AdapterActionResource.model_validate(install))


def _follow_job(client: SyncClient, job: AdapterBuildResource, *, wait: bool, as_json: bool) -> None:
    """Print a new build job, then wait for it and print its result, unless `wait` is false."""
    if not as_json:
        _echo_job(job)
    if not wait:
        if as_json:
            _echo_json(job.model_dump(mode="json"))
        return
    _finish_job(_wait(client, job, quiet=as_json), as_json=as_json)


def _check_install_arguments(
    directory: Path | None,
    file: Path | None,
    source: str | None,
    *,
    reference: str | None,
    repository_directory: str | None,
    no_wait: bool,
    allow_reserved_name: bool = False,
) -> None:
    """End `adapters install` with the code 2, and send nothing, for arguments that do not name one install."""
    if sum(value is not None for value in (directory, file, source)) != 1:
        _fail(
            "pass exactly one of DIRECTORY, an adapter project, --file FILE, a prebuilt adapter file, and "
            "--source NAME, an adapter source"
        )
    if source is None and (reference is not None or repository_directory is not None):
        _fail("--ref and --directory apply to --source only")
    if source is not None and reference is None:
        _fail("--source needs --ref, the tag or the full commit SHA to read")
    refusal = None if reference is None else reference_refusal(reference)
    if refusal is None and repository_directory is not None:
        refusal = directory_refusal(repository_directory)
    if refusal is not None:
        _fail(refusal)
    if file is not None and no_wait:
        _fail(
            "--no-wait applies to the build job of a DIRECTORY or of --source; an install of --file runs no build job"
        )
    if allow_reserved_name and file is None:
        _fail(
            "--allow-reserved-name applies to --file only: a reserved adapter name is installed from an adapter "
            "source only at a tag of https://github.com/opsmill/infrahub-sync, and never from a DIRECTORY"
        )


def _warn_reserved_name(action: AdapterActionResource) -> None:
    """Print on standard error that a prebuilt file was accepted under a reserved name (decision of 2026-12-01)."""
    if not action.reserved_name_override:
        return
    verb = "would be installed" if action.check else "is installed"
    warning = _RESERVED_NAME_WARNING.format(name=action.adapter.name, version=action.adapter.version, verb=verb)
    typer.echo(_support().display(warning), err=True)


def _install_prompt(directory: Path | None, file: Path | None, source: str | None, reference: str | None) -> str:
    """Return the question that `adapters install` asks before it changes the active version."""
    if file is not None:
        return f"Install the adapter file {file.name} and make its version active?"
    if source is not None:
        return f"Build the adapter from the adapter source {source} at {reference}, install it and make its version active?"
    return f"Build the adapter project {Path(str(directory)).name}, install it and make its version active?"


@adapters_app.command("install")
def adapters_install(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    ctx: typer.Context,
    directory: Path | None = typer.Argument(
        None, exists=True, file_okay=False, resolve_path=True, help=_INSTALL_DIRECTORY_HELP
    ),
    file: Path | None = typer.Option(
        None, "--file", exists=True, dir_okay=False, readable=True, help="A prebuilt adapter file to install."
    ),
    source: str | None = typer.Option(None, "--source", help=_SOURCE_HELP),
    reference: str | None = typer.Option(None, "--ref", help=_REF_HELP),
    repository_directory: str | None = typer.Option(None, "--directory", help=_REPOSITORY_DIRECTORY_HELP),
    reason: str = typer.Option(..., "--reason", help=_INSTALL_REASON_HELP),
    check: bool = typer.Option(False, "--check", help=_ACTION_CHECK_HELP),  # noqa: FBT003
    yes: bool = typer.Option(False, "--yes", help=_ACTION_YES_HELP),  # noqa: FBT003
    no_wait: bool = typer.Option(False, "--no-wait", help=_NO_WAIT_HELP),  # noqa: FBT003
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_KEY_HELP),
    as_json: bool = typer.Option(False, "--json", help=_JSON_HELP),  # noqa: FBT003
    allow_reserved_name: bool = typer.Option(
        False,  # noqa: FBT003
        "--allow-reserved-name",
        help=_ALLOW_RESERVED_NAME_HELP,
    ),
) -> None:
    """Install an adapter version and make it active for every configuration. Requires Adapter Manager or an administrator.

    Give exactly one of DIRECTORY, --file and --source. With DIRECTORY, the command packs the adapter project
    into a source archive (pyproject.toml, uv.lock, infrahub-sync-adapter.json and the package of the
    adapter; nothing else) and sends it. A project with no uv.lock is refused before any request.
    The Sync API stores the archive with a build job, and a worker builds the adapter file and
    installs it. The command prints the identifier of the build job, then waits and prints each
    state of the job once; with --no-wait it exits after the identifier, and `adapters build-status`
    reads the result later.

    With DIRECTORY or --source, with or without --check, the command first reads whether the Sync API
    builds from source (`GET /api/me`). In prebuilt-only mode (INFRAHUB_SYNC_SOURCE_BUILDS=false on the
    Sync API), it exits with the code 1 and adapter-source-builds-disabled, and packs and sends nothing.

    With --file, the command sends a prebuilt adapter file, for example one that `adapters build`
    made for a site with no network. No build job runs. A file whose declaration names an adapter of
    the Sync image, such as a file attached to an adapter release, is refused with
    adapter-name-reserved unless --allow-reserved-name is given. With it, the Sync API accepts the
    file, the history entry and the event record "prebuilt file under a reserved name", and the
    command prints a warning: Sync does not check where the file comes from, so its origin is taken
    on trust. `infrahub` and `genericrestapi` are refused with it too.

    With --source, the command names an adapter source, a tag or a commit with --ref, and with
    --directory the directory of the repository that holds the project. It sends no token: a worker
    reads the repository at the address stored with the adapter source, builds the adapter file and
    installs it, and the command follows the build job as for DIRECTORY. A reserved adapter name,
    one that the Sync image carries, is installed only from the OpsMill repository
    (https://github.com/opsmill/infrahub-sync) at one of its tags; a commit identifier or another
    address ends the job with adapter-name-reserved.

    The Sync API checks the file, validates the configurations whose source names the adapter, and
    makes the version active, also when some configurations are not valid with it. The command
    prints the name, the version, the checksum, the version that was active before, one line for
    each configuration that is not valid with the versions and the schedules that name them, one
    `finding:` line for each finding, and the counts. It exits with the code 0 when the version is
    active, also with configurations that are not valid, and prints the warning on standard error
    too. It exits with the code 1 when the Sync API refuses the install, or the build job fails,
    with the code and the cause. With --check, nothing changes; for a DIRECTORY or --source the
    declaration is read and nothing is built, and for --source a worker runs the check as a build job
    whose record is kept, marked as a check. Without --yes and without --check, the command asks for
    confirmation.
    """
    support = _support()
    _check_install_arguments(
        directory,
        file,
        source,
        reference=reference,
        repository_directory=repository_directory,
        no_wait=no_wait,
        allow_reserved_name=allow_reserved_name,
    )
    if directory is not None:
        _require_lock(directory)
    with support.client_errors():
        client = support.client(ctx)
        if file is None:
            # Before the project is packed and before any install request (FR-068a, contracts/cli.md).
            _require_source_builds(client)
        archive = None if directory is None else _pack(directory)
        _confirm(_install_prompt(directory, file, source, reference), yes=yes, check=check)
        key = uuid4().hex if idempotency_key is None else idempotency_key
        if not as_json:
            # Printed before the request, so a request with no answer can be sent again with the same key.
            support.echo_fields((("idempotency_key", key),))
        if source is not None:
            assert reference is not None
            job = client.install_from_adapter_source(
                source,
                reference,
                reason=reason,
                directory=repository_directory,
                check=check,
                idempotency_key=key,
            )
            _follow_job(client, job, wait=not no_wait, as_json=as_json)
            return
        if file is not None:
            _status, action = client.install_adapter_file(
                file, reason=reason, check=check, idempotency_key=key, allow_reserved_name=allow_reserved_name
            )
            _warn_reserved_name(action)
        else:
            assert archive is not None
            _status, answer = client.install_adapter_source(archive, reason=reason, check=check, idempotency_key=key)
            if not isinstance(answer, AdapterActionResource):
                _follow_job(client, answer, wait=not no_wait, as_json=as_json)
                return
            action = answer
        if as_json:
            _echo_json(action.model_dump(mode="json"))
            return
        _echo_action(action)


@adapters_app.command("build-status")
def adapters_build_status(
    ctx: typer.Context,
    build_job_id: str = typer.Argument(..., help="Identifier of the build job, as `adapters install` printed it."),
    wait: bool = typer.Option(False, "--wait", help="Wait until the build job is built or failed."),  # noqa: FBT003
    as_json: bool = typer.Option(False, "--json", help=_JSON_HELP),  # noqa: FBT003
) -> None:
    """View the state of a build job and, once it has one, the result of its install.

    The command prints the identifier, the state and the adapter of the job. Once the job is built
    or failed, it prints the result as `adapters install` does, and exits the same way: with the
    code 1 when the job failed or the install was refused. With --wait, it waits until the job ends
    and prints each state once.
    """
    support = _support()
    with support.client_errors():
        client = support.client(ctx)
        job = client.get_adapter_build(build_job_id)
        if not as_json:
            _echo_job(job)
        if wait:
            job = _wait(client, job, quiet=as_json)
        if job.ended:
            _finish_job(job, as_json=as_json)
        elif as_json:
            _echo_json(job.model_dump(mode="json"))


@adapters_app.command("activate")
def adapters_activate(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    ctx: typer.Context,
    name: str = typer.Argument(..., help=_NAME_HELP),
    version: str = typer.Argument(..., help="The kept version of the adapter to make active, for example 1.4.0."),
    reason: str = typer.Option(..., "--reason", help=_ACTIVATE_REASON_HELP),
    check: bool = typer.Option(False, "--check", help=_ACTION_CHECK_HELP),  # noqa: FBT003
    yes: bool = typer.Option(False, "--yes", help=_ACTION_YES_HELP),  # noqa: FBT003
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_KEY_HELP),
    as_json: bool = typer.Option(False, "--json", help=_JSON_HELP),  # noqa: FBT003
) -> None:
    """Make a kept version of an adapter active for every configuration. Requires Adapter Manager or an administrator.

    The version can be an earlier one, a newer one, or one that a start added. The Sync API builds
    nothing and reads no address outside the deployment. The command prints the result as `adapters
    install` does, and exits the same way. When the file of the version was removed, an install of
    the same version stores it again. With --check, nothing changes. Without --yes and without
    --check, the command asks for confirmation.
    """
    support = _support()
    with support.client_errors():
        client = support.client(ctx)
        _confirm(f"Make version {version} of the adapter {name} active for every configuration?", yes=yes, check=check)
        key = uuid4().hex if idempotency_key is None else idempotency_key
        if not as_json:
            # Printed before the request, so a request with no answer can be sent again with the same key.
            support.echo_fields((("idempotency_key", key),))
        action = client.activate_adapter(name, version, reason=reason, check=check, idempotency_key=key)
        if as_json:
            _echo_json(action.model_dump(mode="json"))
            return
        _echo_action(action)


_REMOVE_REASON_HELP = "Why the adapter version is removed. The event of the removal records it."
_REMOVE_YES_HELP = "Remove without asking for confirmation."


@adapters_app.command("remove")
def adapters_remove(  # pylint: disable=too-many-positional-arguments
    ctx: typer.Context,
    name: str = typer.Argument(..., help=_NAME_HELP),
    version: str = typer.Argument(..., help="Version of the adapter to remove, for example 1.4.0."),
    reason: str = typer.Option(..., "--reason", help=_REMOVE_REASON_HELP),
    yes: bool = typer.Option(False, "--yes", help=_REMOVE_YES_HELP),  # noqa: FBT003
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_KEY_HELP),
) -> None:
    """Remove the file of a kept adapter version that is not active. Needs an administrator.

    The Sync API keeps the record of the version and its history, so earlier runs and
    configuration versions still show its name and version, and deletes the adapter file. The
    removal cannot be reversed without the file: installing the same file again stores it again.

    The active version is refused: the command prints that it cannot be removed, names
    `infrahub-sync adapters activate` and `infrahub-sync adapters install`, and exits with the
    code 1; nothing is removed.

    Without --yes, the command asks for confirmation. When standard input is not a terminal, it
    sends no request and exits with the code 2.
    """
    support = _support()
    with support.client_errors():
        client = support.client(ctx)
        if not yes:
            if not support.stdin_is_interactive():
                _fail("standard input is not a terminal, so no confirmation can be asked; pass --yes to remove")
            prompt = support.display(
                f"Remove version {version} of the adapter {name}? It cannot be reversed without the adapter file."
            )
            if not typer.confirm(prompt, default=False, err=True):
                typer.echo("no adapter version removed", err=True)
                raise typer.Exit(1)
        key = uuid4().hex if idempotency_key is None else idempotency_key
        # Printed before the request, so a request with no answer can be sent again with the same key.
        support.echo_fields((("idempotency_key", key),))
        removed = client.remove_adapter_version(name, version, reason=reason, idempotency_key=key)
        support.echo_fields(
            (
                ("adapter", removed.name),
                ("version", removed.version),
                ("state", removed.state),
                ("sha256", removed.sha256),
            )
        )


_DIRECTORY_HELP = (
    "Directory of the adapter project: pyproject.toml, uv.lock, infrahub-sync-adapter.json and the package that "
    "entry of the declaration names."
)
_OUTPUT_HELP = "Directory that the adapter file is written into. Defaults to the current directory."
_PLATFORM_HELP = (
    "Processor type of the Sync image that the file is built for: linux_x86_64 or linux_aarch64. Defaults to "
    "the processor type of this computer. A file with no compiled library states `any`."
)
_PYTHON_TAG_HELP = (
    "Python of the Sync image that the file is built for, as a CPython tag such as cp313. Defaults to the tag "
    "of the Sync image of this release. A file with no compiled library states `py3`."
)
_INDEX_HELP = (
    "Main package index of the download step, an https:// address with no user name and no password. "
    "Defaults to the public Python Package Index."
)
_ADDITIONAL_INDEX_HELP = (
    "Additional package index of the download step, an https:// address with no user name and no password. "
    "Repeat the option for several indexes. A project cannot name an index."
)


@adapters_app.command("build")
def build(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    directory: Path = typer.Argument(..., exists=True, file_okay=False, resolve_path=True, help=_DIRECTORY_HELP),
    output: Path = typer.Option(Path(), "--output", file_okay=False, help=_OUTPUT_HELP),
    platform: str | None = typer.Option(None, "--platform", help=_PLATFORM_HELP),
    python_tag: str | None = typer.Option(None, "--python-tag", help=_PYTHON_TAG_HELP),
    index: str | None = typer.Option(None, "--index", help=_INDEX_HELP),
    additional_index: list[str] = typer.Option([], "--additional-index", help=_ADDITIONAL_INDEX_HELP),
) -> None:
    """Build the adapter file of an adapter project, with the build code of a worker, on this computer.

    The command makes a prebuilt adapter file on a computer with network, for a site with no network.
    It needs the program `uv`, and no Sync API. It reads the project with the rules of a source
    archive, and refuses a project with no `uv.lock`, a lock that does not agree with
    `pyproject.toml`, a local path dependency, `installer-arguments` and compiled code in the package
    of the adapter. It installs the wheels of the lock with `uv`, each checked against the SHA-256 that
    the lock records, for the target of `--platform` and `--python-tag`, then writes the file in a new
    process with no network and no environment. No code of the project runs, and nothing is imported.
    It applies the checks of an install that need no Sync API, then prints the path of the file and
    its SHA-256 checksum. When a step fails, it prints the code and the cause, exits with the code 1
    and writes no file. `uv` trusts the certificates of the file that `SSL_CERT_FILE` names.
    """
    # Imported here, so that starting another command does not read the list of provided libraries.
    # pylint: disable-next=import-outside-toplevel
    from infrahub_sync.adapter_files.build import PUBLIC_PACKAGE_INDEX, AdapterBuildError, build_adapter_file

    display = _support().display
    try:
        built = build_adapter_file(
            directory,
            output,
            platform=platform,
            python_tag=python_tag,
            index=index or PUBLIC_PACKAGE_INDEX,
            additional_indexes=tuple(additional_index),
        )
    except AdapterBuildError as error:
        # Each cause is one line, with its control characters made visible. The output of `uv` keeps
        # its own lines, each made visible in the same way.
        causes = error.lines()[: -1 if error.detail else None]
        for line in causes:
            typer.echo(display(line), err=True)
        for line in error.detail.splitlines():
            typer.echo(display(line), err=True)
        raise typer.Exit(code=1) from None
    typer.echo(display(f"file: {built.path}"))
    typer.echo(f"sha256: {built.sha256}")


def register(app: typer.Typer, support: CommandSupport) -> None:
    """Add the `adapters` group to the CLI, with its `sources` group."""
    _Registered.support = support
    cli_adapter_access.register(adapters_app, support)
    app.add_typer(adapters_app, name="adapters")


__all__ = ["ADAPTER_ERROR_MESSAGES", "adapters_app", "error_fields", "register"]
