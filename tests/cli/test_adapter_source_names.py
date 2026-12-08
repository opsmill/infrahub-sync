"""The name that `adapters sources create` computes from the address (decision of 2026-12-01).

The web interface computes the same name (`frontend/src/domain/adapters.ts`). Both test suites read
`tests/fixtures/adapter_source_names.json`, so the two implementations cannot drift.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import pytest
from typer.testing import CliRunner

from infrahub_sync.cli import app
from infrahub_sync.cli_adapter_access import source_name_of
from infrahub_sync.cli_session import SavedSession, write_session

if TYPE_CHECKING:
    from tests.cli.conftest import FakeSyncAPI

URL = "http://127.0.0.1:8001"
SESSION_TOKEN = "ifs_session_canary"  # noqa: S105 - a canary that must never be printed.
RUNNER = CliRunner()
EXAMPLES = json.loads((Path(__file__).parents[1] / "fixtures" / "adapter_source_names.json").read_text())["examples"]
OPSMILL = "https://github.com/opsmill/infrahub-sync-adapters"


def _source(name: str, address: str) -> dict[str, object]:
    return {
        "name": name,
        "address": address,
        "token_set": False,
        "created_by": "alice",
        "created_at": "2026-12-01T10:00:00+00:00",
        "updated_by": None,
        "updated_at": None,
    }


@pytest.fixture(autouse=True)
def _signed_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INFRAHUB_SYNC_API_URL", URL)
    monkeypatch.delenv("INFRAHUB_SYNC_API_TOKEN", raising=False)
    write_session(URL, SavedSession(account="alice", token=SESSION_TOKEN))


@pytest.mark.parametrize(
    ("address", "taken", "name"),
    [(example["address"], example["taken"], example["name"]) for example in EXAMPLES],
    ids=[f"{example['address'][:60]}-taken{len(example['taken'])}" for example in EXAMPLES],
)
def test_source_name_of_follows_the_examples_shared_with_the_web_interface(
    address: str, taken: list[str], name: str
) -> None:
    assert source_name_of(address, taken) == name


def test_the_shared_examples_hold_the_four_of_the_decision_and_a_taken_name() -> None:
    pairs = {(example["address"], example["name"]) for example in EXAMPLES}

    assert {
        ("https://github.com/Acme/repo-x.git", "acme-repo-x"),
        ("https://gitlab.com/acme/network/sync-adapters/", "acme-sync-adapters"),
        (OPSMILL, "opsmill-infrahub-sync-adapters"),
        ("https://git.example.com/42net/Adapters_Repo.git", "repo-42net-adapters-repo"),
        ("https://github.com/Acme/repo-x.git", "acme-repo-x-2"),
    } <= pairs


def test_a_computed_name_always_matches_the_rule_of_the_sync_api() -> None:
    long_address = f"https://git.example.com/{'a' * 50}/{'b' * 50}"
    for address in (long_address, "https://h.example/9/9", "https://h.example/--a--/__"):
        assert len(source_name_of(address, [])) <= 63
        assert source_name_of(address, [])[0].isalpha()


def test_create_without_a_name_computes_it_from_the_address_and_the_names_taken(sync_api: FakeSyncAPI) -> None:
    address = "https://github.com/Acme/repo-x.git"
    sync_api.answers["GET /adapter-sources"] = httpx.Response(
        200, json={"items": [_source("acme-repo-x", "https://github.com/acme/repo-x")]}
    )
    sync_api.answers["POST /adapter-sources"] = httpx.Response(201, json=_source("acme-repo-x-2", address))

    result = RUNNER.invoke(app, ["adapters", "sources", "create", "--address", address, "--public"])

    assert result.exit_code == 0, result.output
    assert sync_api.routes == ["GET /adapter-sources", "POST /adapter-sources"]
    assert sync_api.body() == {"name": "acme-repo-x-2", "address": address}
    assert result.output.splitlines()[0] == "name_from_address: acme-repo-x-2"
    assert "adapter_source: acme-repo-x-2" in result.output


def test_create_with_a_name_sends_it_as_given_and_reads_no_list(sync_api: FakeSyncAPI) -> None:
    sync_api.answers["POST /adapter-sources"] = httpx.Response(201, json=_source("opsmill", OPSMILL))

    result = RUNNER.invoke(app, ["adapters", "sources", "create", "opsmill", "--address", OPSMILL, "--public"])

    assert result.exit_code == 0, result.output
    assert sync_api.routes == ["POST /adapter-sources"]
    assert sync_api.body() == {"name": "opsmill", "address": OPSMILL}
    assert "name_from_address" not in result.output


def test_create_without_a_name_refuses_an_address_with_no_repository(sync_api: FakeSyncAPI) -> None:
    sync_api.answers["GET /adapter-sources"] = httpx.Response(200, json={"items": []})

    result = RUNNER.invoke(app, ["adapters", "sources", "create", "--address", "https://git.example.com/", "--public"])

    assert result.exit_code == 2
    assert "give NAME" in result.stderr
    assert sync_api.routes == ["GET /adapter-sources"]


def test_create_without_a_name_reads_the_token_after_it_prints_the_name(sync_api: FakeSyncAPI) -> None:
    address = "https://git.example.com/acme/adapters.git"
    sync_api.answers["GET /adapter-sources"] = httpx.Response(200, json={"items": []})
    sync_api.answers["POST /adapter-sources"] = httpx.Response(
        201, json={**_source("acme-adapters", address), "token_set": True}
    )

    result = RUNNER.invoke(
        app,
        ["adapters", "sources", "create", "--address", address, "--token-stdin"],
        input="glpat-canary\n",
    )

    assert result.exit_code == 0, result.output
    assert sync_api.body() == {"name": "acme-adapters", "address": address, "token": "glpat-canary"}
    assert "glpat-canary" not in result.output
    assert "glpat-canary" not in result.stderr
