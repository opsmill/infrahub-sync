"""Exercise the configuration commands against a role-aware Sync API on loopback."""

from __future__ import annotations

import socket
from collections.abc import Iterator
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
from tests.adapter_files.archives import adapter_members, zip_bytes
from tests.helpers.stored_credentials import TEST_ENCRYPTION_KEY, create_stored_credential_names
from tests.service.account_api import AccountApi, build_account_api
from tests.service.test_http_api import _publish_plan
from tests.service.test_resume_run import _finish_planned


@pytest.fixture
def live_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[AccountApi]:
    api = build_account_api(tmp_path, monkeypatch, credential_key=TEST_ENCRYPTION_KEY)
    site = FastAPI()
    site.mount("/api", api.client.app)
    server = uvicorn.Server(uvicorn.Config(site, log_config=None, access_log=False))
    monkeypatch.setenv("INFRAHUB_SYNC_API_TOKEN", api.token("alice"))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        monkeypatch.setenv("INFRAHUB_SYNC_API_URL", f"http://127.0.0.1:{listener.getsockname()[1]}")
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            yield api
        finally:
            server.should_exit = True
            thread.join(timeout=10)
        assert not thread.is_alive()


@pytest.mark.integration
def test_cli_checks_registers_and_validates_with_current_access(live_api: AccountApi) -> None:
    api = live_api
    api.store.set_account_role(api.identifier("alice"), Role.CONFIGURATION_MANAGER, granted=True)
    create_stored_credential_names(api.store, "netbox-token", "infrahub-token")
    runner = CliRunner()
    package = str(Path(__file__).resolve().parents[2] / "examples/netbox_to_infrahub/package.yml")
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


@pytest.mark.integration
def test_cli_uses_current_software_and_secret_permissions(live_api: AccountApi, tmp_path: Path) -> None:
    runner = CliRunner()
    actor = live_api.identifier("alice")
    first = tmp_path / "sample.zip"
    first.write_bytes(zip_bytes(adapter_members()))
    install = ["adapters", "install", "--file", str(first), "--reason", "release", "--yes"]
    create = ["credentials", "create", "lab", "--token-stdin"]
    marker = "cli-delegation-canary"
    live_api.store.set_account_role(actor, Role.ADAPTER_MANAGER, granted=True)
    denied = runner.invoke(app, create, input=f"{marker}\n")
    assert denied.exit_code == 1
    assert "Credential Manager" in denied.output
    assert marker not in denied.output
    accepted = runner.invoke(app, install)
    assert accepted.exit_code == 0, accepted.output
    live_api.store.set_account_role(actor, Role.ADAPTER_MANAGER, granted=False)
    live_api.store.set_account_role(actor, Role.CREDENTIAL_MANAGER, granted=True)
    denied = runner.invoke(app, install)
    assert denied.exit_code == 1
    assert "Adapter Manager" in denied.output
    accepted = runner.invoke(app, create, input=f"{marker}\n")
    assert accepted.exit_code == 0
    assert marker not in accepted.output


@pytest.mark.integration
def test_cli_refuses_replayed_cross_account_approval_after_revocation(live_api: AccountApi) -> None:
    actor = live_api.identifier("alice")
    live_api.store.set_account_role(actor, Role.APPROVER, granted=True)
    created = live_api.create_run(live_api.token_headers("root"))
    assert created.status_code == 202, created.text
    run_id = created.json()["run"]["run_id"]
    plan = _publish_plan(live_api.store, run_id)
    _finish_planned(live_api.store, run_id)
    runner = CliRunner()
    command = ["approve", run_id, "--expected-checksum", plan.checksum, "--idempotency-key", "review"]
    accepted = runner.invoke(app, command)
    assert accepted.exit_code == 0, accepted.output
    assert "approved_by: alice" in accepted.output
    live_api.store.set_account_role(actor, Role.APPROVER, granted=False)
    refused = runner.invoke(app, command)
    assert refused.exit_code == 1
    assert "status: 403" in refused.output
    assert "this operation requires Approver or an administrator" in refused.output
