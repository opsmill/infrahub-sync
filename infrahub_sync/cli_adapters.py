# pylint: disable=too-many-lines  # every adapter command, its refusal messages and the printing of its answers
"""The CLI commands of the adapters: install, list, show, history and remove.

`infrahub_sync/cli.py` calls `register` once, with the helpers that every command shares. This
module imports nothing from `cli.py`, so the two modules do not import each other.

To add an `adapters` subcommand, define a function decorated with `@adapters_app.command(...)` in
this module.

Every command is a Sync API client command. `adapters build-status` and `adapters build` are
removed with the build code (spec 031, T248, T284): an install fetches and checks the source during
the request, and the adapter projects are in `opsmill/infrahub-sync-adapters`.
`adapters remove` removes a version that is not active, with its stored source (decision of the
product owner of 2026-12-08). The expiry task of the Sync API also removes the stored source of a
version that is not active and that no unfinished run uses (FR-096).

The client keeps no message text of an answer (see the secret-redaction guideline), so a refusal of
an adapter route is printed with a fixed text for its code and with the cause that the Sync API
states in `details`: the field, the limit, or each finding.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, NoReturn, cast
from uuid import uuid4

import typer

from infrahub_sync import cli_adapter_access
from infrahub_sync.adapter_files.git_references import directory_refusal, reference_refusal
from infrahub_sync.client import APIError, ConfigsAPIError
from infrahub_sync.client.models import MAX_LIMIT

if TYPE_CHECKING:
    from infrahub_sync.cli_accounts import CommandSupport
    from infrahub_sync.client import (
        AdapterActiveVersionResource,
        AdapterDetailResource,
        AdapterPendingInstallResource,
        AdapterResource,
        AdapterSourceResource,
        AdapterVersionResource,
        SyncClientError,
    )
    from infrahub_sync.client.models import AdapterActionResource

adapters_app = typer.Typer(
    help=(
        "Install adapters from their Git repositories, and list and view the adapters of the Sync API with their "
        "active version and their history. Installing an adapter version requires the Adapter Manager role or an "
        "administrator. Removing an adapter version requires an administrator."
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
        "the version is the active version of its adapter, so nothing changed; to remove it, install another "
        "version, or an earlier version again, with `infrahub-sync adapters install`"
    ),
    "adapter-not-found": "no adapter has this name: it has no installed or removed version",
    "adapter-version-exists": (
        "this adapter version is installed with another checksum; an adapter version does not change, so give "
        "the file another version"
    ),
    "adapter-version-not-found": "no adapter version has this name and this version",
    "object-store-unavailable": "the Sync API could not store the file, and nothing was recorded; run the command again",
    "adapter-name-reserved": (
        "the declaration names `infrahub`, the adapter that is part of Sync; give the adapter another name"
    ),
    "adapter-source-invalid": "the source breaks a rule of an adapter project; nothing was stored",
    "adapter-source-lock-missing": "the project has no uv.lock; run `uv lock` in the project directory",
    "adapter-source-lock-unreadable": "the uv.lock of the project cannot be read, or does not agree with pyproject.toml",
    "adapter-source-local-path": (
        "the uv.lock takes a library from a local path, a Git repository or an address, or from a directory that "
        "leaves the repository, is not a directory of the commit, or has a build step of its own; depend on another "
        "directory of the same repository "
        "without editable, or publish the library to the package index, and lock the project again"
    ),
    "adapter-source-installer-arguments": (
        "the project states installer-arguments, which an install does not accept; the deployment adds an index in "
        "INFRAHUB_SYNC_RUNTIME_EXTRA_INDEX_URLS of the Sync API and of each sync worker"
    ),
    "adapter-source-compiled-code": (
        "the package of the adapter holds compiled code; an adapter with compiled code of its own is not supported"
    ),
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
    "schedule-version-not-valid-for-adapter": (
        "the configuration version has an error finding with the active version of its adapter, so nothing was "
        "stored; name a configuration version that is valid with it (`infrahub-sync configs version`), or install "
        "another version of the adapter"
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
        ("sync_versions", version.sync_versions),
        ("supports_this_sync_version", version.supports_this_sync_version),
        ("ready_workers", version.ready_workers),
        ("registered_by", version.registered_by),
        ("registered_at", version.registered_at.isoformat()),
    )


def _source_text(source: AdapterSourceResource | None) -> str:
    """Return the kind of a source, with the adapter source, the reference, the directory and the commit."""
    if source is None:
        return "-"
    if source.kind != "adapter-source":
        return source.kind
    parts = (source.adapter_source, source.reference, source.directory, source.commit)
    return " ".join(["adapter-source", *(part or "-" for part in parts)])


def _origin_text(active: AdapterActiveVersionResource) -> str:
    """Return the origin column: who made the version available, and the kind of its source."""
    return f"{active.origin_text} {_source_text(active.source)}"


def _ready_text(workers: int) -> str:
    """Return the readiness column: how many sync workers have the version ready (FR-095)."""
    return f"ready on {workers} workers"


def _pending_text(pending: AdapterPendingInstallResource) -> str:
    """Return the pending install by a start: its kind, the listed version and the cause (FR-097, T267)."""
    return f"pending {pending.kind} {pending.version}: {pending.cause}"


def _adapter_row(adapter: AdapterResource) -> str:
    display = _support().display
    active = adapter.active
    columns: tuple[object, ...] = (
        adapter.name,
        "-" if active is None else active.version,
        "-" if active is None else _origin_text(active),
        "-" if active is None else ("supported" if active.supports_this_sync_version else "not-supported"),
        "-" if active is None else _ready_text(active.ready_workers),
        f"{len(adapter.kept_versions)} kept",
        f"{adapter.configurations} configurations",
        "" if adapter.pending_install is None else _pending_text(adapter.pending_install),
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

    The columns are the name, the active version, its origin (`installed through the Sync API` with
    the kind of its source), whether it supports the version of this Sync API (`supported` or
    `not-supported`), the number of sync workers that have it ready (`ready on N workers`), the
    number of kept versions, and the number of configurations whose latest
    version names the adapter. A row ends with the install of the listed version that a start
    could not make, when there is one (`pending <install|migration> <version>: <cause>`).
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
        help="With VERSION, also print the declaration of that version as JSON.",
    ),
    as_json: bool = typer.Option(False, "--json", help=_JSON_HELP),  # noqa: FBT003
) -> None:
    """View an adapter: its active version, its versions, and the configurations that are not valid.

    Without VERSION, the command prints the active version with its origin and source and the
    number of sync workers that have it ready, the install of the listed version that a start could
    not make with its cause, when there is one, one line for each version, kept or removed, with
    the number of sync workers that have it ready, and one line for each
    configuration version that is not valid with the active version. With VERSION, it prints the
    fields of that version, whether it is active and kept, and with --declaration the declaration of
    that version as JSON after the fields.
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
                ("ready_workers", active.ready_workers),
                ("activated_by", active.activated_by),
                ("activated_at", None if active.activated_at is None else active.activated_at.isoformat()),
            )
        )
    fields.append(("configurations", adapter.configurations))
    pending = adapter.pending_install
    if pending is not None:
        fields.append(
            ("pending_install", f"{pending.kind} {pending.version} ({pending.tag}, {pending.commit}): {pending.cause}")
        )
    fields.extend(
        (
            "version",
            f"{item.version} {'kept' if item.kept else 'removed'}{' active' if item.active else ''} "
            f"{_ready_text(item.ready_workers)}",
        )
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
    """View the history of an adapter: each install and each install by a start, newest first.

    One row for each entry: the time, the action, the version, the version active before, the
    account, the source, whether the file is still kept, the number of configurations that were not
    valid, and the reason, which is empty for an entry without one.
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
                _source_text(entry.source),
                "kept" if entry.file_kept else "removed",
                f"{entry.invalid_configurations} not valid",
                entry.reason or "",
            )
            typer.echo("\t".join(support.display(column) for column in columns))
        if page.next_cursor is not None:
            typer.echo(f"more entries: rerun with --cursor {support.display(page.next_cursor)}", err=True)


_INSTALL_REASON_HELP = "Optional: why the version is installed. The history entry and the event record it."
_ACTION_CHECK_HELP = "Validate the configurations and print the result, and change nothing."
_ACTION_YES_HELP = "Change the active version without asking for confirmation."
_NOT_VALID_HINT = (
    "the runs of these configuration versions are refused with adapter-version-not-validated until each is "
    "replaced: register a new configuration version with `infrahub-sync configs version`, and change each "
    "schedule to it with `infrahub-sync schedules change`"
)


def _confirm(prompt: str, *, yes: bool, check: bool) -> None:
    """Ask for confirmation before an action that changes the active version, as `adapters install` does.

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
    """Print the answer of an install: the version, the warning and the counts (FR-053)."""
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
        typer.echo("libraries not checked")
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


_SOURCE_HELP = (
    "Name of an adapter source (`infrahub-sync adapters sources list`) to install from, with --ref. The command "
    "sends no token and no address."
)
_REF_HELP = "The tag or the full commit SHA to read."
_REPOSITORY_DIRECTORY_HELP = "The directory of the repository that holds the project, for example adapters/netbox."


def _check_install_arguments(reference: str, repository_directory: str) -> None:
    """End `adapters install` with the code 2, and send nothing, for a reference or a directory outside the rules."""
    refusal = reference_refusal(reference)
    if refusal is None:
        refusal = directory_refusal(repository_directory)
    if refusal is not None:
        _fail(refusal)


@adapters_app.command("install")
def adapters_install(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    ctx: typer.Context,
    source: str = typer.Option(..., "--source", help=_SOURCE_HELP),
    reference: str = typer.Option(..., "--ref", help=_REF_HELP),
    repository_directory: str = typer.Option(..., "--directory", help=_REPOSITORY_DIRECTORY_HELP),
    reason: str | None = typer.Option(None, "--reason", help=_INSTALL_REASON_HELP),
    check: bool = typer.Option(False, "--check", help=_ACTION_CHECK_HELP),  # noqa: FBT003
    yes: bool = typer.Option(False, "--yes", help=_ACTION_YES_HELP),  # noqa: FBT003
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_KEY_HELP),
    as_json: bool = typer.Option(False, "--json", help=_JSON_HELP),  # noqa: FBT003
) -> None:
    """Install an adapter version from an adapter source and make it active for every configuration.

    Requires the Adapter Manager role or an administrator.

    The command names an adapter source with --source, a tag or a full commit SHA with --ref, and with
    --directory the directory of the repository that holds the project. It sends no token and no
    address. During the request, the Sync API reads the repository at the address stored with the
    adapter source, with the token stored with it, checks the source and the metadata of each locked
    library, stores the source and installs the version. There is no build job to wait for. An
    adapter named `infrahub` is part of Sync, so the install is refused with adapter-name-reserved.

    The Sync API validates the configurations whose source names the adapter, and makes the version
    active, also when some configurations are not valid with it. The command prints the name, the
    version, the checksum, the version that was active before, one line for each configuration that
    is not valid with the versions and the schedules that name them, one `finding:` line for each
    finding, and the counts. It exits with the code 0 when the version is active, also with
    configurations that are not valid, and prints the warning on standard error too. It exits with
    the code 1 when the Sync API refuses the install, with the code and the cause. With --check, the
    Sync API fetches the source and runs every check, and changes nothing. Without --yes and without
    --check, the command asks for confirmation.
    """
    support = _support()
    _check_install_arguments(reference, repository_directory)
    with support.client_errors():
        client = support.client(ctx)
        _confirm(
            f"Fetch the adapter from the adapter source {source} at {reference}, install it and make its version active?",
            yes=yes,
            check=check,
        )
        key = uuid4().hex if idempotency_key is None else idempotency_key
        if not as_json:
            # Printed before the request, so a request with no answer can be sent again with the same key.
            support.echo_fields((("idempotency_key", key),))
        action = client.install_from_adapter_source(
            source,
            reference,
            directory=repository_directory,
            reason=reason,
            check=check,
            idempotency_key=key,
        )
        if as_json:
            _echo_json(action.model_dump(mode="json"))
            return
        _echo_action(action)


_REMOVE_REASON_HELP = "Optional: why the adapter version is removed. The event of the removal records it."
_REMOVE_YES_HELP = "Remove without asking for confirmation."


@adapters_app.command("remove")
def adapters_remove(  # pylint: disable=too-many-positional-arguments
    ctx: typer.Context,
    name: str = typer.Argument(..., help=_NAME_HELP),
    version: str = typer.Argument(..., help="Version of the adapter to remove, for example 1.4.0."),
    reason: str | None = typer.Option(None, "--reason", help=_REMOVE_REASON_HELP),
    yes: bool = typer.Option(False, "--yes", help=_REMOVE_YES_HELP),  # noqa: FBT003
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_KEY_HELP),
) -> None:
    """Remove an adapter version that is not active, with its stored source. Requires an administrator.

    The Sync API removes the stored source of the version and keeps the record of the version, its
    history and the run records, so earlier runs and configuration versions still show its name and
    version. A saved plan or an interrupted write of the version does not stop the removal: a later
    `verify`, `apply` or `runs resume` of it is refused with `adapter-version-removed`, and a new plan
    is needed. A stage that is running finishes. Installing the same source again stores it again.

    The active version is refused: the command prints that it cannot be removed, names
    `infrahub-sync adapters install`, and exits with the code 1; nothing is removed.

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
                f"Remove version {version} of the adapter {name}? A saved plan of this version can no longer be "
                "applied."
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


def register(app: typer.Typer, support: CommandSupport) -> None:
    """Add the `adapters` group to the CLI, with its `sources` group."""
    _Registered.support = support
    cli_adapter_access.register(adapters_app, support)
    app.add_typer(adapters_app, name="adapters")


__all__ = ["ADAPTER_ERROR_MESSAGES", "adapters_app", "error_fields", "register"]
