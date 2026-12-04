"""Exercise the configuration commands against a role-aware Sync API on loopback."""

from __future__ import annotations

import socket
from pathlib import Path
from threading import Thread

import pytest
from typer.testing import CliRunner

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

import uvicorn
from fastapi import FastAPI

from infrahub_sync.account_roles import Role
from infrahub_sync.cli import app
from tests.helpers.stored_credentials import create_stored_credential_names
from tests.service.account_api import build_account_api


@pytest.mark.integration
def test_cli_checks_registers_and_validates_with_current_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = build_account_api(tmp_path, monkeypatch, alice_roles=(Role.CONFIGURATION_MANAGER,))
    create_stored_credential_names(api.store, "netbox-token", "infrahub-token")
    site = FastAPI()
    site.mount("/api", api.client.app)
    server = uvicorn.Server(uvicorn.Config(site, log_config=None, access_log=False))
    runner = CliRunner()
    package = str(Path(__file__).resolve().parents[2] / "examples/netbox_to_infrahub/package.yml")
    monkeypatch.setenv("INFRAHUB_SYNC_API_TOKEN", api.token("alice"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        monkeypatch.setenv("INFRAHUB_SYNC_API_URL", f"http://127.0.0.1:{listener.getsockname()[1]}")
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            checked = runner.invoke(app, ["configs", "check", package])
            assert checked.exit_code == 0, checked.output
            register = ["configs", "register", package, "--idempotency-key", "cli-role"]
            registered = runner.invoke(app, register)
            assert registered.exit_code == 0, registered.output
            config_id = api.store.list_configuration_page().items[0].config_id
            validated = runner.invoke(app, ["configs", "validate", config_id, "1"])
            assert validated.exit_code == 0, validated.output
            versions = runner.invoke(app, ["configs", "versions", config_id])
            assert "registered_by: alice" in versions.output
            api.store.set_account_role(api.identifier("alice"), Role.CONFIGURATION_MANAGER, granted=False)
            for args in (["configs", "check", package], register, ["configs", "validate", config_id, "1"]):
                refused = runner.invoke(app, args)
                assert refused.exit_code != 0
                assert "403" in refused.output
        finally:
            server.should_exit = True
            thread.join(timeout=10)
        assert not thread.is_alive()
