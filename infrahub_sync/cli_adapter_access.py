"""The CLI commands of adapter sources (spec 031, contracts/cli.md).

`cli_adapters.register` adds the `adapters sources` group to the
`adapters` group, with the helpers that every command shares. This module imports nothing from
`cli.py`, so the modules do not import each other.

A password or a token is never a command argument or an option value: it is read from a prompt
without echo, or from standard input with `--password-stdin` or `--token-stdin`. No command prints
one, and no error line holds one. Every command needs an administrator.
"""

from __future__ import annotations

import json
import re
import sys
from typing import TYPE_CHECKING, NoReturn
from urllib.parse import urlsplit
from uuid import uuid4

import typer

if TYPE_CHECKING:
    from collections.abc import Collection

    from infrahub_sync.cli_accounts import CommandSupport
    from infrahub_sync.client import AdapterSourceItemResource

_ARGUMENT_EXIT = 2
_JSON_HELP = "Print the answer of the Sync API as JSON. It holds no password and no token."
_KEY_HELP = (
    "Key of this request. A new key is generated and printed when omitted. Running the command again with the "
    "same key returns the first answer."
)

_SOURCE_NAME_HELP = "Name of the adapter source, as `adapters install --source` names it."
_NEW_SOURCE_NAME_HELP = (
    "Name of the new adapter source, as `adapters install --source` names it. It cannot be changed later. When "
    "omitted, the command computes it from --address: the organization and the repository, such as acme-network "
    "for https://github.com/Acme/network.git, with -2 or -3 added when the name is taken."
)
_TOKEN_STDIN_HELP = "Read the token from standard input instead of a prompt."
_PUBLIC_HELP = "Create the adapter source of a public repository, with no token."
_SOURCE_ADDRESS_HELP = (
    "Address of the Git repository: an https:// address with no user, no password, no query and no fragment. It "
    "never changes."
)

sources_app = typer.Typer(
    help=(
        "List, view, create and delete the adapter sources, and change their token. An adapter source is a Git "
        "repository that a build reads: a name, an https:// address and an optional access token. Needs an "
        "administrator. No command prints a token."
    )
)


class _Registered:
    """Hold the helpers that `register` received, for the commands of this module."""

    support: CommandSupport | None = None


def _support() -> CommandSupport:
    support = _Registered.support
    if support is None:
        message = "the adapter source commands are not registered"
        raise RuntimeError(message)
    return support


def _fail(message: str) -> NoReturn:
    """Print one error line and end a command that sent no request. The line never holds a value."""
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(_ARGUMENT_EXIT)


def _stdin_value(flag: str) -> str:
    """Read one line of standard input without its line ending. The value keeps every other character."""
    line = sys.stdin.readline().removesuffix("\n").removesuffix("\r")
    if not line:
        _fail(f"standard input holds no value; with {flag}, give the value on one line of standard input")
    return line


def _prompt_value(label: str, flag: str) -> str:
    """Ask for a value once, without echo, as `credentials create` asks for one."""
    if not _support().stdin_is_interactive():
        _fail(
            f"standard input is not a terminal, so no {label.lower()} can be asked; "
            f"pass {flag} and give the {label.lower()} on standard input"
        )
    return typer.prompt(label, hide_input=True, err=True)


def _key(idempotency_key: str | None) -> str:
    """Return the key of the request, and print it first, so a request with no answer can be sent again."""
    key = uuid4().hex if idempotency_key is None else idempotency_key
    _support().echo_fields((("idempotency_key", key),))
    return key


def _echo_json(document: object) -> None:
    # `json.dumps` escapes control characters, so the output is safe for a terminal as it is.
    typer.echo(json.dumps(document, sort_keys=True, indent=2))


_NOT_LETTER_OR_DIGIT = re.compile(r"[^a-z0-9]+")
# Room for the suffix of a taken name within the 63 characters of the name of an adapter source.
_NAME_BASE_MAX = 60


def source_name_of(address: str, taken: Collection[str]) -> str:
    """Return the name of a new adapter source computed from its address, or ``""`` when none can be.

    The rule of the decision of 2026-12-01 (``adapters-page-decision.md``, "The name of a new adapter
    source"), which the web interface applies too (``frontend/src/domain/adapters.ts``,
    ``sourceNameOf``); both are tested with ``tests/fixtures/adapter_source_names.json``:

    - the organization (the first part of the path) and the repository (the last part, without
      ``.git``), joined with ``-``; one part alone when they are the same;
    - lower case; each run of characters other than a letter or a digit becomes one ``-``, with no
      ``-`` at either end;
    - a name that does not start with a letter starts with ``repo-``; the name is cut to 60 characters;
    - a name of ``taken`` gets ``-2``, then ``-3``.

    An address with no scheme, no host or no path gives ``""``, and so does an address that cannot be
    read, such as one with an unclosed ``[`` or a port that is not a number from 0 to 65535: the web
    interface gives no name for them either. The path is read as it is written, with no decoding.
    """
    try:
        parts = urlsplit(address.strip())
        port = parts.port
    except ValueError:
        return ""
    del port
    if not parts.scheme or not parts.netloc:
        return ""
    path = re.sub(r"\.git$", "", parts.path.rstrip("/"), flags=re.IGNORECASE)
    segments = [segment for segment in path.split("/") if segment]
    if not segments:
        return ""
    owner, repository = segments[0], segments[-1]
    base = repository if owner == repository else f"{owner}-{repository}"
    base = _NOT_LETTER_OR_DIGIT.sub("-", base.lower()).strip("-")
    if not re.match(r"[a-z]", base):
        base = f"repo-{base}"
    base = base[:_NAME_BASE_MAX].rstrip("-")
    name = base
    suffix = 2
    while name in taken:
        name = f"{base}-{suffix}"
        suffix += 1
    return name


def _source_fields(source: AdapterSourceItemResource) -> tuple[tuple[str, object], ...]:
    return (
        ("adapter_source", source.name),
        ("address", source.address),
        ("token_set", source.token_set),
        ("created_by", source.created_by),
        ("created_at", source.created_at.isoformat()),
        ("updated_by", source.updated_by),
        ("updated_at", None if source.updated_at is None else source.updated_at.isoformat()),
    )


def _token(*, token_stdin: bool) -> str:
    """Return a token: from standard input with --token-stdin, otherwise from a prompt without echo."""
    return _stdin_value("--token-stdin") if token_stdin else _prompt_value("Token", "--token-stdin")


@sources_app.command("list")
def sources_list(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json", help=_JSON_HELP),  # noqa: FBT003
) -> None:
    """List the adapter sources by name: the name, the address and whether a token is set. No token is shown."""
    support = _support()
    with support.client_errors():
        sources = support.client(ctx).list_adapter_sources()
        if as_json:
            _echo_json([source.model_dump(mode="json") for source in sources])
            return
        for source in sources:
            columns = (source.name, source.address, f"token_set={str(source.token_set).lower()}")
            typer.echo("\t".join(support.display(column) for column in columns))


@sources_app.command("show")
def sources_show(
    ctx: typer.Context,
    name: str = typer.Argument(..., help=_SOURCE_NAME_HELP),
    as_json: bool = typer.Option(False, "--json", help=_JSON_HELP),  # noqa: FBT003
) -> None:
    """View one adapter source: its address, whether a token is set, and who created and changed it."""
    support = _support()
    with support.client_errors():
        source = support.client(ctx).get_adapter_source(name)
        if as_json:
            _echo_json(source.model_dump(mode="json"))
            return
        support.echo_fields(_source_fields(source))


@sources_app.command("create")
def sources_create(  # pylint: disable=too-many-positional-arguments
    ctx: typer.Context,
    name: str | None = typer.Argument(None, metavar="[NAME]", help=_NEW_SOURCE_NAME_HELP),
    address: str = typer.Option(..., "--address", help=_SOURCE_ADDRESS_HELP),
    token_stdin: bool = typer.Option(False, "--token-stdin", help=_TOKEN_STDIN_HELP),  # noqa: FBT003
    public: bool = typer.Option(False, "--public", help=_PUBLIC_HELP),  # noqa: FBT003
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_KEY_HELP),
) -> None:
    """Create an adapter source. Needs an administrator.

    Without NAME, the command computes the name from the address, as the web interface does, reads
    the existing names to add -2 or -3 to a name that is taken, and prints `name_from_address` first.
    The command asks for the access token without echo, or reads it from standard input with
    --token-stdin; with --public, the adapter source has no token, for a public repository. The
    token is never an argument, and the command prints the adapter source without it.
    """
    if public and token_stdin:
        _fail("pass only one of --public and --token-stdin")
    support = _support()
    with support.client_errors():
        client = support.client(ctx)
        if name is None:
            taken = [source.name for source in client.list_adapter_sources()]
            name = source_name_of(address, taken)
            if not name:
                _fail("no name can be computed from --address, which names no repository; give NAME")
            support.echo_fields((("name_from_address", name),))
        token = None if public else _token(token_stdin=token_stdin)
        key = _key(idempotency_key)
        source = client.create_adapter_source(name, address, token=token, idempotency_key=key)
        support.echo_fields(_source_fields(source))


@sources_app.command("set-token")
def sources_set_token(
    ctx: typer.Context,
    name: str = typer.Argument(..., help=_SOURCE_NAME_HELP),
    token_stdin: bool = typer.Option(False, "--token-stdin", help=_TOKEN_STDIN_HELP),  # noqa: FBT003
    remove: bool = typer.Option(False, "--remove", help="Remove the token of the adapter source."),  # noqa: FBT003
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_KEY_HELP),
) -> None:
    """Change the token of an adapter source, or remove it with --remove. Needs an administrator.

    The token is read as `adapters sources create` reads it. The address does not change: to change
    it, delete the adapter source and create another.
    """
    if remove and token_stdin:
        _fail("pass only one of --remove and --token-stdin")
    support = _support()
    with support.client_errors():
        client = support.client(ctx)
        token = None if remove else _token(token_stdin=token_stdin)
        key = _key(idempotency_key)
        source = client.set_adapter_source_token(name, token, idempotency_key=key)
        support.echo_fields(_source_fields(source))


@sources_app.command("delete")
def sources_delete(
    ctx: typer.Context,
    name: str = typer.Argument(..., help=_SOURCE_NAME_HELP),
    yes: bool = typer.Option(False, "--yes", help="Delete without asking for confirmation."),  # noqa: FBT003
    idempotency_key: str | None = typer.Option(None, "--idempotency-key", help=_KEY_HELP),
) -> None:
    """Delete an adapter source and its token. Needs an administrator.

    The Sync API refuses the deletion while a build job of the adapter source is waiting or
    building. The build jobs and the history keep its name and its address.
    """
    support = _support()
    with support.client_errors():
        client = support.client(ctx)
        if not yes:
            if not support.stdin_is_interactive():
                _fail("standard input is not a terminal, so no confirmation can be asked; pass --yes to delete")
            prompt = support.display(f"Delete the adapter source {name} and its token?")
            if not typer.confirm(prompt, default=False, err=True):
                typer.echo("adapter source not deleted", err=True)
                raise typer.Exit(1)
        key = _key(idempotency_key)
        client.delete_adapter_source(name, idempotency_key=key)
        support.echo_fields((("adapter_source", name), ("deleted", True)))


def register(adapters_app: typer.Typer, support: CommandSupport) -> None:
    """Add the `sources` group to the `adapters` group."""
    _Registered.support = support
    adapters_app.add_typer(sources_app, name="sources")


__all__ = ["register", "source_name_of", "sources_app"]
