"""The Sync API with the key of stored credentials, and the CLI sent to it in process (spec 031, T159 to T161).

The tests of the package index setting, of the adapter sources and of the release of their values
to the worker share this module. ``build_access_api`` returns the API of ``account_api`` with the
test key, so the routes encrypt. ``Cli`` runs one CLI command against that API through a
transport, so no network call is possible, and keeps its output.
"""

from __future__ import annotations

import contextlib
import logging
import sqlite3
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import httpx
from typer.testing import CliRunner

from infrahub_sync.cli import app as cli_app
from infrahub_sync.client import SyncClient
from tests.helpers.stored_credentials import TEST_ENCRYPTION_KEY
from tests.service.account_api import ADMIN_TOKEN, AccountApi, bearer, build_account_api

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

API_URL = "http://sync-api.test:8000"


def build_access_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, key: bytes = TEST_ENCRYPTION_KEY
) -> AccountApi:
    """Return the API with ``admin``, ``root`` and ``alice``, whose routes encrypt with ``key``."""
    return build_account_api(tmp_path, monkeypatch, credential_key=key)


def admin_headers(key: str | None = None) -> dict[str, str]:
    """Return the headers of ``admin``, with an idempotency key when one is given."""
    return bearer(ADMIN_TOKEN) if key is None else {**bearer(ADMIN_TOKEN), "Idempotency-Key": key}


def store_dump(root: Path) -> str:
    """Return the SQL text of every row of the one SQLite store below ``root``."""
    databases = sorted(root.rglob("*.sqlite3"))
    assert len(databases) == 1, [path.name for path in databases]
    with sqlite3.connect(databases[0]) as connection:
        return "\n".join(connection.iterdump())


class InProcessApi(httpx.BaseTransport):
    """Send a request of the CLI or of the worker to the in-process Sync API, served without the ``/api`` prefix."""

    def __init__(self, api: AccountApi) -> None:
        self._api = api

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        headers = {
            name: value
            for name, value in request.headers.items()
            if name.lower() in {"authorization", "content-type", "idempotency-key", "accept", "x-sync-claim-proof"}
        }
        answer = self._api.client.request(
            request.method,
            request.url.path.removeprefix("/api"),
            params=dict(request.url.params),
            headers=headers,
            content=request.read(),
        )
        return httpx.Response(
            answer.status_code,
            headers={"Content-Type": answer.headers.get("content-type", "application/json")},
            content=answer.content,
        )


@dataclass
class Cli:
    """Run CLI commands as ``admin`` against the in-process Sync API, and keep every output."""

    api: AccountApi
    monkeypatch: pytest.MonkeyPatch
    root: Path
    outputs: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        api = self.api

        class _Client(SyncClient):
            def __init__(
                self,
                service_url: str,
                token: str,
                *,
                timeout: float = 30.0,
                transport: httpx.BaseTransport | None = None,
            ) -> None:
                del transport
                super().__init__(service_url, token, timeout=timeout, transport=InProcessApi(api))

        self.monkeypatch.setattr("infrahub_sync.cli.SyncClient", _Client)
        self.monkeypatch.setattr("infrahub_sync.cli_session.default_directory", lambda: self.root / "cli-session")
        self.monkeypatch.setenv("INFRAHUB_SYNC_API_URL", API_URL)
        self.monkeypatch.setenv("INFRAHUB_SYNC_API_TOKEN", ADMIN_TOKEN)

    def __call__(self, *arguments: str, stdin: str | None = None, exit_code: int = 0) -> str:
        """Run one command, check its exit code, and return its standard output and standard error."""
        root_logger = logging.getLogger()
        package_logger = logging.getLogger("infrahub_sync")
        handlers = list(root_logger.handlers)
        package_handlers = list(package_logger.handlers)
        level = package_logger.level
        result = CliRunner().invoke(cli_app, list(arguments), input=stdin)
        # A command adds handlers that write to the runner's streams, which close when it returns.
        for handler in [handler for handler in root_logger.handlers if handler not in handlers]:
            root_logger.removeHandler(handler)
        for handler in [handler for handler in package_logger.handlers if handler not in package_handlers]:
            package_logger.removeHandler(handler)
        package_logger.setLevel(level)
        output = result.output
        # A runner that mixes the two streams keeps standard error in `output` only.
        with contextlib.suppress(ValueError):
            output += result.stderr
        self.outputs.append(output)
        label = "infrahub-sync " + " ".join(arguments)
        assert result.exit_code == exit_code, f"`{label}` ended with code {result.exit_code}: {output}"
        return output
