"""The `adapters` commands that call the Sync API (spec 031, T137, T157, contracts/cli.md).

`list`, `show`, `history`, `install --source` and `remove`, and the removal of the commands of the
move (T138), of `activate` (T214, FR-056), of `build-status` (T248) and of `build` (T248, T284).
`remove` stays (decision of the product owner of 2026-12-08).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import pytest
from typer.testing import CliRunner

from infrahub_sync.cli import app
from infrahub_sync.cli_adapters import ADAPTER_ERROR_MESSAGES
from infrahub_sync.cli_session import SavedSession, write_session

if TYPE_CHECKING:
    from typer.testing import Result

    from tests.cli.conftest import FakeSyncAPI

URL = "http://127.0.0.1:8001"
SESSION_TOKEN = "ifs_session_canary"  # noqa: S105 - a canary that must never be printed.
NOW = datetime(2026, 11, 24, 10, tzinfo=timezone.utc)
CHECKSUM = "ab" * 32
FILE_BYTES = b"the bytes of an adapter file"
RUNNER = CliRunner()
REASON = "NetBox adapter fix"


def _adapter(name: str = "netbox", version: str = "1.5.0", **extra: object) -> dict[str, object]:
    """Return the answer of the version route for one adapter version."""
    return {
        "name": name,
        "version": version,
        "state": "registered",
        "kept": True,
        "active": True,
        "origin": "api",
        "sha256": CHECKSUM,
        "sync_versions": ">=3.0.0a6,<4",
        "supports_this_sync_version": True,
        "registered_by": "root",
        "registered_at": NOW.isoformat(),
        **extra,
    }


def _listed(name: str = "netbox", version: str = "1.5.0", **active: object) -> dict[str, object]:
    """Return one item of the list of adapters, with ``active`` replacing fields of its active version."""
    return {
        "name": name,
        "active": {
            "version": version,
            "sha256": CHECKSUM,
            "origin": "api",
            "origin_text": "installed through the Sync API",
            "source": {"kind": "adapter-source", "adapter_source": "acme", "reference": "v1.5.0"},
            "supports_this_sync_version": True,
            "activated_by": "root",
            "activated_at": NOW.isoformat(),
            **active,
        },
        "kept_versions": ["1.4.0", version],
        "configurations": 40,
    }


def _action(**extra: object) -> dict[str, object]:
    """Return the answer of an install, with one configuration that is not valid."""
    return {
        "adapter": {"name": "netbox", "version": "1.5.0", "sha256": CHECKSUM},
        "previous_version": "1.4.0",
        "check": False,
        "history_id": "h-1",
        "configurations_not_valid": [
            {
                "config_id": "c-1",
                "name": "netbox-lab",
                "versions": [
                    {"registry_version": 3, "latest": True, "schedules": []},
                    {"registry_version": 2, "latest": False, "schedules": [{"schedule_id": "s-1", "name": "nightly"}]},
                ],
                "findings": [
                    {
                        "registry_version": 3,
                        "severity": "error",
                        "code": "unknown-setting",
                        "location": "/configuration/source/settings/x",
                    }
                ],
            }
        ],
        "summary": {"validated": 40, "not_valid": 1},
        "libraries_checked": True,
        **extra,
    }


def _refusal(status: int, code: str, details: dict[str, object] | None = None) -> httpx.Response:
    error: dict[str, object] = {"code": code, "message": "text of the Sync API", "status": status}
    if details is not None:
        error["details"] = details
    return httpx.Response(status, json={"error": error})


@pytest.fixture(autouse=True)
def _signed_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INFRAHUB_SYNC_API_URL", URL)
    monkeypatch.delenv("INFRAHUB_SYNC_API_TOKEN", raising=False)
    write_session(URL, SavedSession(account="root", token=SESSION_TOKEN))


# Typer forces a color terminal when GITHUB_ACTIONS is set, so a usage error
# reaches stderr with escape sequences in CI and without them on a workstation.
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _invoke(*args: str) -> Result:
    result = RUNNER.invoke(app, list(args))
    shown = SESSION_TOKEN in result.output
    assert not shown
    return result


# --- list ----------------------------------------------------------------------------------


def test_list_prints_one_row_for_each_adapter(sync_api: FakeSyncAPI) -> None:
    source = {
        "kind": "adapter-source",
        "adapter_source": "opsmill",
        "address": "https://github.com/opsmill/infrahub-sync.git",
        "reference": "adapter-aci/1.0.0",
        "directory": "adapters/aci",
        "commit": "d" * 40,
    }
    sync_api.answers["GET /adapters"] = httpx.Response(
        200,
        json={
            "items": [
                _listed("aci", "1.0.0", source=source, ready_workers=3),
                {**_listed("nautobot", "2.0.0", supports_this_sync_version=False), "kept_versions": ["2.0.0"]},
                _listed(),
                {
                    "name": "webex",
                    "active": None,
                    "kept_versions": [],
                    "configurations": 0,
                },
            ],
            "next_cursor": None,
        },
    )

    result = _invoke("adapters", "list")

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        f"aci\t1.0.0\tinstalled through the Sync API adapter-source opsmill adapter-aci/1.0.0 adapters/aci {'d' * 40}"
        "\tsupported\tready on 3 workers\t2 kept\t40 configurations",
        "nautobot\t2.0.0\tinstalled through the Sync API adapter-source acme v1.5.0 - -\tnot-supported"
        "\tready on 0 workers\t1 kept\t40 configurations",
        "netbox\t1.5.0\tinstalled through the Sync API adapter-source acme v1.5.0 - -\tsupported\tready on 0 workers"
        "\t2 kept\t40 configurations",
        "webex\t-\t-\t-\t-\t0 kept\t0 configurations",
    ]
    assert not result.stderr
    assert dict(sync_api.requests[-1].url.params) == {}


_PENDING = {
    "kind": "migration",
    "version": "1.6.0",
    "tag": "netbox/v1.6.0",
    "commit": "c" * 40,
    "cause": "adapter-git-unavailable",
    "recorded_at": NOW.isoformat(),
}


def test_list_and_show_print_the_pending_install_of_an_adapter_with_its_cause(sync_api: FakeSyncAPI) -> None:
    """FR-097, T267, T273: the row ends with the pending install; the adapter page has a field for it."""
    sync_api.answers["GET /adapters"] = httpx.Response(
        200, json={"items": [{**_listed(), "pending_install": _PENDING}], "next_cursor": None}
    )
    sync_api.answers["GET /adapters/netbox"] = httpx.Response(
        200,
        json={**_listed(), "pending_install": _PENDING, "versions": [_adapter()], "configurations_not_valid": []},
    )

    listed = _invoke("adapters", "list")
    shown = _invoke("adapters", "show", "netbox")

    assert listed.exit_code == 0, listed.output
    assert listed.stdout.splitlines()[0].endswith(
        "\t40 configurations\tpending migration 1.6.0: adapter-git-unavailable"
    )
    assert shown.exit_code == 0, shown.output
    assert (
        f"pending_install: migration 1.6.0 (netbox/v1.6.0, {'c' * 40}): adapter-git-unavailable"
        in shown.stdout.splitlines()
    )


def test_list_sends_its_filters_and_prints_the_cursor_of_the_next_page(sync_api: FakeSyncAPI) -> None:
    sync_api.answers["GET /adapters"] = httpx.Response(200, json={"items": [_listed()], "next_cursor": "next-page"})

    result = _invoke("adapters", "list", "--name", "netbox", "--limit", "1", "--cursor", "this-page")

    assert result.exit_code == 0, result.output
    assert result.stderr.splitlines() == ["more adapters: rerun with --cursor next-page"]
    assert dict(sync_api.requests[-1].url.params) == {"name": "netbox", "limit": "1", "cursor": "this-page"}


def test_list_says_that_no_adapter_is_installed_and_exits_0(sync_api: FakeSyncAPI) -> None:
    sync_api.answers["GET /adapters"] = httpx.Response(200, json={"items": [], "next_cursor": None})

    result = _invoke("adapters", "list")

    assert result.exit_code == 0, result.output
    assert not result.stdout
    assert result.stderr.splitlines() == ["no adapter is installed"]


def test_list_prints_the_page_as_json(sync_api: FakeSyncAPI) -> None:
    sync_api.answers["GET /adapters"] = httpx.Response(200, json={"items": [_listed()], "next_cursor": None})

    result = _invoke("adapters", "list", "--json")

    assert result.exit_code == 0, result.output
    page = json.loads(result.stdout)
    assert [(item["name"], item["active"]["version"]) for item in page["items"]] == [("netbox", "1.5.0")]
    assert page["next_cursor"] is None


def test_list_refuses_a_name_that_no_adapter_can_have_before_any_request(sync_api: FakeSyncAPI) -> None:
    result = _invoke("adapters", "list", "--name", "Net Box")

    assert result.exit_code == 2
    assert "argument: name" in result.stderr
    assert sync_api.requests == []


# --- show ----------------------------------------------------------------------------------


def _detail(**extra: object) -> dict[str, object]:
    return {**_adapter(), "declaration": {"format_version": 1, "name": "netbox", "version": "1.5.0"}, **extra}


def test_show_prints_the_adapter_its_versions_and_the_configurations_that_are_not_valid(sync_api: FakeSyncAPI) -> None:
    sync_api.answers["GET /adapters/netbox"] = httpx.Response(
        200,
        json={
            **_listed(ready_workers=2),
            "versions": [
                _adapter(version="1.4.0", state="removed", kept=False, active=False),
                _adapter(ready_workers=2),
            ],
            "configurations_not_valid": [{"config_id": "c-1", "name": "netbox-lab", "registry_version": 3}],
        },
    )

    result = _invoke("adapters", "show", "netbox")

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "adapter: netbox",
        "active_version: 1.5.0",
        f"sha256: {CHECKSUM}",
        "origin: installed through the Sync API adapter-source acme v1.5.0 - -",
        "supports_this_sync_version: true",
        "ready_workers: 2",
        "activated_by: root",
        "activated_at: 2026-11-24T10:00:00+00:00",
        "configurations: 40",
        "version: 1.4.0 removed ready on 0 workers",
        "version: 1.5.0 kept active ready on 2 workers",
        "not_valid: netbox-lab (c-1, version 3)",
    ]


def test_show_prints_the_fields_of_a_version(sync_api: FakeSyncAPI) -> None:
    sync_api.answers["GET /adapters/netbox/versions/1.5.0"] = httpx.Response(200, json=_detail(ready_workers=1))

    result = _invoke("adapters", "show", "netbox", "1.5.0")

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "adapter: netbox",
        "version: 1.5.0",
        "state: registered",
        "kept: true",
        "active: true",
        "origin: api",
        f"sha256: {CHECKSUM}",
        "sync_versions: >=3.0.0a6,<4",
        "supports_this_sync_version: true",
        "ready_workers: 1",
        "registered_by: root",
        "registered_at: 2026-11-24T10:00:00+00:00",
    ]
    assert "format_version" not in result.stdout


def test_show_prints_the_declaration_as_json_after_the_fields(sync_api: FakeSyncAPI) -> None:
    sync_api.answers["GET /adapters/netbox/versions/1.5.0"] = httpx.Response(200, json=_detail())

    result = _invoke("adapters", "show", "netbox", "1.5.0", "--declaration")

    assert result.exit_code == 0, result.output
    fields, _, document = result.stdout.partition("{")
    assert fields.splitlines()[-1] == "registered_at: 2026-11-24T10:00:00+00:00"
    assert json.loads("{" + document) == {"format_version": 1, "name": "netbox", "version": "1.5.0"}


def test_show_prints_the_refusal_for_a_version_that_does_not_exist(sync_api: FakeSyncAPI) -> None:
    sync_api.answers["GET /adapters/netbox/versions/9.9.9"] = _refusal(404, "adapter-version-not-found")

    result = _invoke("adapters", "show", "netbox", "9.9.9")

    assert result.exit_code == 1
    assert "code: adapter-version-not-found" in result.stderr
    assert f"message: {ADAPTER_ERROR_MESSAGES['adapter-version-not-found']}" in result.stderr
    assert "text of the Sync API" not in result.output


# --- history -------------------------------------------------------------------------------


def test_history_prints_one_row_for_each_entry_newest_first(sync_api: FakeSyncAPI) -> None:
    entry = {
        "history_id": "h-2",
        "action": "install",
        "version": "1.4.0",
        "previous_version": "1.5.0",
        "sha256": CHECKSUM,
        "actor": "root",
        "recorded_at": NOW.isoformat(),
        "reason": "1.5.0 breaks netbox-lab",
        "source": {"kind": "adapter-source", "adapter_source": "acme", "reference": "v1.4.0"},
        "invalid_configurations": 1,
        "file_kept": False,
    }
    sync_api.answers["GET /adapters/netbox/history"] = httpx.Response(
        200, json={"items": [entry], "next_cursor": "next-page"}
    )

    result = _invoke("adapters", "history", "netbox", "--limit", "1")

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "2026-11-24T10:00:00+00:00\tinstall\t1.4.0\tbefore 1.5.0\troot\tadapter-source acme v1.4.0 - -\tremoved\t1 not valid"
        "\t1.5.0 breaks netbox-lab"
    ]
    assert result.stderr.splitlines() == ["more entries: rerun with --cursor next-page"]
    assert dict(sync_api.requests[-1].url.params) == {"limit": "1"}


def test_history_prints_nothing_for_an_entry_without_a_reason(sync_api: FakeSyncAPI) -> None:
    """The reason is optional (product owner, 2026-12-08): a missing reason prints as an empty column."""
    entry = {
        "history_id": "h-1",
        "action": "install",
        "version": "1.5.0",
        "previous_version": None,
        "sha256": CHECKSUM,
        "actor": "root",
        "recorded_at": NOW.isoformat(),
        "reason": None,
        "source": {"kind": "adapter-source", "adapter_source": "acme", "reference": "v1.5.0"},
        "invalid_configurations": 0,
        "file_kept": True,
    }
    sync_api.answers["GET /adapters/netbox/history"] = httpx.Response(200, json={"items": [entry]})

    result = _invoke("adapters", "history", "netbox")

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "2026-11-24T10:00:00+00:00\tinstall\t1.5.0\tbefore -\troot\tadapter-source acme v1.5.0 - -\tkept\t0 not valid\t"
    ]
    assert "None" not in result.output


# --- install -------------------------------------------------------------------------------

_INSTALL = ("adapters", "install", "--reason", REASON)


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        pytest.param(("--file", "FILE", "--source", "acme", "--ref", "v1"), "No such option: --file", id="file"),
        pytest.param(
            ("DIRECTORY", "--source", "acme", "--ref", "v1", "--directory", "adapters/a"),
            "Got unexpected extra argument",
            id="directory",
        ),
        pytest.param(
            ("--source", "acme", "--ref", "v1", "--allow-reserved-name"),
            "No such option: --allow-reserved-name",
            id="allow-reserved-name",
        ),
        pytest.param(("--ref", "v1"), "Missing option '--source'", id="no-source"),
        pytest.param(("--source", "acme"), "Missing option '--ref'", id="no-ref"),
    ],
)
def test_install_refuses_a_file_a_directory_and_the_option_of_a_reserved_name_before_any_request(
    sync_api: FakeSyncAPI, tmp_path: Path, arguments: tuple[str, ...], message: str
) -> None:
    """T218: an install names an adapter source only (FR-060 and FR-063 removed, FR-020 removed)."""
    adapter_file = tmp_path / "netbox-1.5.0-py3-any.adapter.zip"
    adapter_file.write_bytes(b"the bytes of an adapter file")
    replaced = {"FILE": str(adapter_file), "DIRECTORY": str(tmp_path)}
    given = [replaced.get(argument, argument) for argument in arguments]

    result = _invoke(*_INSTALL, *given, "--yes")

    assert result.exit_code == 2, result.output
    assert message in _ANSI.sub("", result.stderr)
    assert sync_api.requests == []


# --- install --source (T237: the install answers in the request) -----------------------------------

ADAPTER_SOURCE_ROUTE = "POST /adapters/install/adapter-source"
_FROM_ACME = ("--source", "acme", "--ref", "v1.0.0", "--directory", "adapters/marker")


def test_install_from_a_source_prints_the_answer_of_the_install(sync_api: FakeSyncAPI) -> None:
    """T237: the Sync API fetches and installs in the request and answers with the install; nothing is polled."""
    installed = _action(adapter={"name": "marker", "version": "1.0.0", "sha256": CHECKSUM})
    sync_api.answers[ADAPTER_SOURCE_ROUTE] = httpx.Response(201, json=installed)

    result = _invoke(*_INSTALL, *_FROM_ACME, "--yes", "--idempotency-key", "one-key")

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[:4] == ["idempotency_key: one-key", "adapter: marker", "version: 1.0.0", f"sha256: {CHECKSUM}"]
    assert "history_id: h-1" in lines
    assert "finding: version 3: unknown-setting: /configuration/source/settings/x" in lines
    assert not [line for line in lines if line.startswith(("build_job_id", "state:"))]
    assert result.stderr.startswith("warning: 1 configuration is not valid with version 1.0.0")
    assert sync_api.routes == [ADAPTER_SOURCE_ROUTE]
    assert sync_api.requests[0].headers["Idempotency-Key"] == "one-key"


def test_install_from_a_source_with_json_prints_the_answer(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[ADAPTER_SOURCE_ROUTE] = httpx.Response(200, json=_action())

    result = _invoke(*_INSTALL, *_FROM_ACME, "--yes", "--json")

    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert (document["history_id"], document["adapter"]["name"]) == ("h-1", "netbox")
    assert sync_api.routes == [ADAPTER_SOURCE_ROUTE]


def test_install_has_no_option_to_leave_before_the_install_ends(sync_api: FakeSyncAPI) -> None:
    """T237: there is no build job to wait for, so `--no-wait` is removed."""
    result = _invoke(*_INSTALL, *_FROM_ACME, "--yes", "--no-wait")

    assert result.exit_code == 2
    assert "No such option: --no-wait" in _ANSI.sub("", result.stderr)
    assert sync_api.requests == []


def test_install_needs_the_directory_of_the_project(sync_api: FakeSyncAPI) -> None:
    """FR-061: the directory of the repository that holds the project is required."""
    result = _invoke(*_INSTALL, "--source", "acme", "--ref", "v1.0.0", "--yes")

    assert result.exit_code == 2
    assert "Missing option '--directory'" in _ANSI.sub("", result.stderr)
    assert sync_api.requests == []


@pytest.mark.parametrize(
    ("code", "details", "lines"),
    [
        ("adapter-source-local-path", {"library": "acme-lib"}, ["library: acme-lib"]),
        ("adapter-name-reserved", {"name": "infrahub"}, ["name: infrahub"]),
        ("adapter-source-invalid", {"field": "README.md"}, ["field: README.md"]),
        ("adapter-source-installer-arguments", None, []),
    ],
)
def test_install_from_a_source_prints_the_refusal_of_the_sync_api_and_exits_1(
    sync_api: FakeSyncAPI, code: str, details: dict[str, object] | None, lines: list[str]
) -> None:
    sync_api.answers[ADAPTER_SOURCE_ROUTE] = _refusal(422, code, details)

    result = _invoke(*_INSTALL, *_FROM_ACME, "--yes")

    assert result.exit_code == 1
    printed = result.stderr.splitlines()
    assert f"code: {code}" in printed
    assert printed[-len(lines) - 1 :] == [f"message: {ADAPTER_ERROR_MESSAGES[code]}", *lines]
    assert "text of the Sync API" not in result.output


def test_the_refusal_of_an_account_without_manage_adapters_exits_1(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[ADAPTER_SOURCE_ROUTE] = _refusal(403, "forbidden", {"permission": "manage-adapters"})

    result = _invoke(*_INSTALL, *_FROM_ACME, "--yes")

    assert result.exit_code == 1
    assert "code: forbidden" in result.stderr
    assert "Adapter Manager" in result.stderr


def test_install_of_a_version_with_another_checksum_prints_the_refusal_and_exits_1(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[ADAPTER_SOURCE_ROUTE] = _refusal(409, "adapter-version-exists")

    result = _invoke(*_INSTALL, *_FROM_ACME, "--yes")

    assert result.exit_code == 1
    printed = result.stderr.splitlines()
    assert "code: adapter-version-exists" in printed
    assert printed[-1] == f"message: {ADAPTER_ERROR_MESSAGES['adapter-version-exists']}"


# --- install --source (T163, T237) -------------------------------------------------------------------


def test_install_source_sends_the_name_the_reference_and_the_directory(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[ADAPTER_SOURCE_ROUTE] = httpx.Response(201, json=_action())

    result = _invoke(
        *_INSTALL,
        "--source",
        "opsmill",
        "--ref",
        "adapter-netbox/1.5.0",
        "--directory",
        "adapters/netbox",
        "--yes",
        "--idempotency-key",
        "one-key",
    )

    assert result.exit_code == 0, result.output
    assert "adapter: netbox" in result.stdout.splitlines()
    request = sync_api.requests[0]
    assert sync_api.routes == [ADAPTER_SOURCE_ROUTE]
    assert request.headers["Idempotency-Key"] == "one-key"
    # The request names the adapter source; it holds no token and no address.
    assert json.loads(request.content) == {
        "adapter_source": "opsmill",
        "reference": "adapter-netbox/1.5.0",
        "directory": "adapters/netbox",
        "reason": REASON,
        "check": False,
    }


@pytest.mark.parametrize("check", [False, True], ids=["install", "check"])
def test_install_without_a_reason_sends_null(sync_api: FakeSyncAPI, *, check: bool) -> None:
    """The reason is optional (product owner, 2026-12-08): a missing reason is sent as null, never as a text."""
    sync_api.answers[ADAPTER_SOURCE_ROUTE] = httpx.Response(200, json=_action(check=check))

    result = _invoke(
        "adapters",
        "install",
        "--source",
        "opsmill",
        "--ref",
        "adapter-netbox/1.5.0",
        "--directory",
        "adapters/netbox",
        "--check" if check else "--yes",
    )

    assert result.exit_code == 0, result.output
    body = json.loads(sync_api.requests[0].content)
    assert "reason" in body
    assert (body["reason"], body["check"]) == (None, check)


@pytest.mark.parametrize("reason", ["", " padded ", "line\nbreak", "x" * 513])
def test_install_refuses_a_given_reason_outside_the_rules_before_any_request(
    sync_api: FakeSyncAPI, reason: str
) -> None:
    result = _invoke("adapters", "install", "--reason", reason, *_FROM_ACME, "--yes")

    assert result.exit_code != 0
    assert sync_api.requests == []


def test_install_help_does_not_mark_the_reason_as_required() -> None:
    result = RUNNER.invoke(
        app, ["adapters", "install", "--help"], env={"NO_COLOR": "1", "COLUMNS": "200", "TERM": "dumb"}
    )

    assert result.exit_code == 0, result.output
    reason_line = next(line for line in result.output.splitlines() if "--reason" in line)
    assert "required" not in reason_line.lower()


def test_install_source_with_check_prints_the_answer_and_changes_nothing(
    sync_api: FakeSyncAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T231: a check fetches the source and runs every check, libraries included, and stores nothing."""
    monkeypatch.setattr("infrahub_sync.cli._stdin_is_interactive", lambda: False)
    checked = _action(adapter={"name": "netbox", "version": "1.5.0", "sha256": None}, check=True, history_id=None)
    sync_api.answers[ADAPTER_SOURCE_ROUTE] = httpx.Response(200, json=checked)

    result = _invoke(
        *_INSTALL, "--source", "opsmill", "--ref", "adapter-netbox/1.5.0", "--directory", "adapters/netbox", "--check"
    )

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert "check: true" in lines
    assert not [line for line in lines if line.startswith("libraries not checked")]
    body = json.loads(sync_api.requests[0].content)
    assert (body["check"], body["directory"]) == (True, "adapters/netbox")
    assert sync_api.routes == [ADAPTER_SOURCE_ROUTE]


def test_install_source_of_an_unknown_adapter_source_exits_1(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[ADAPTER_SOURCE_ROUTE] = _refusal(404, "adapter-source-not-found", {"name": "missing"})

    result = _invoke(*_INSTALL, "--source", "missing", "--ref", "v1.0.0", "--directory", "adapters/a", "--yes")

    assert result.exit_code == 1
    assert "code: adapter-source-not-found" in result.stderr.splitlines()
    assert sync_api.routes == [ADAPTER_SOURCE_ROUTE]


@pytest.mark.parametrize(
    "arguments",
    [
        ("--ref=--upload-pack=x", "--directory=adapters/a"),
        ("--ref=v1..2", "--directory=adapters/a"),
        ("--ref=v1", "--directory=../up"),
    ],
)
def test_install_source_refuses_a_reference_or_a_directory_before_any_request(
    sync_api: FakeSyncAPI, arguments: tuple[str, ...]
) -> None:
    result = _invoke(*_INSTALL, "--source", "opsmill", *arguments, "--yes")

    assert result.exit_code == 2
    assert result.stderr.startswith("error: a ")
    assert sync_api.requests == []


# --- Commands that are removed ---------------------------------------------------------------------------


def test_package_index_is_an_unknown_command(sync_api: FakeSyncAPI) -> None:
    result = _invoke("adapters", "package-index", "show")

    assert result.exit_code == 2
    assert "No such command 'package-index'" in result.stderr
    assert sync_api.requests == []


# --- activate, removed --------------------------------------------------------------------


def test_activate_is_an_unknown_command_and_sends_no_request(sync_api: FakeSyncAPI) -> None:
    """FR-056 is removed: an earlier version is made active again by an install of its tag (FR-051)."""
    result = _invoke("adapters", "activate", "netbox", "1.4.0", "--reason", "1.5.0 breaks netbox-lab", "--yes")

    assert result.exit_code == 2
    assert "No such command 'activate'" in result.output
    assert sync_api.requests == []


def test_no_message_names_the_activation_or_a_kept_version() -> None:
    assert "adapter-version-not-kept" not in ADAPTER_ERROR_MESSAGES
    assert all("adapters activate" not in message for message in ADAPTER_ERROR_MESSAGES.values())


# --- remove (decision of the product owner of 2026-12-08) ---------------------------------------

REMOVE_ROUTE = "DELETE /adapters/netbox/versions/1.5.0"
_REMOVE = ("adapters", "remove", "netbox", "1.5.0", "--reason", "the version has a defect")


def test_remove_sends_the_reason_and_prints_the_removed_version(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[REMOVE_ROUTE] = httpx.Response(200, json=_adapter(state="removed"))

    result = _invoke(*_REMOVE, "--yes")

    assert result.exit_code == 0, result.output
    key, *lines = result.stdout.splitlines()
    assert key.startswith("idempotency_key: ")
    assert lines == ["adapter: netbox", "version: 1.5.0", "state: removed", f"sha256: {CHECKSUM}"]
    assert sync_api.routes == [REMOVE_ROUTE]
    request = sync_api.requests[-1]
    assert dict(request.url.params) == {"reason": "the version has a defect"}
    assert request.headers["Idempotency-Key"] == key.removeprefix("idempotency_key: ")


def test_remove_sends_the_key_that_it_was_given(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[REMOVE_ROUTE] = httpx.Response(200, json=_adapter(state="removed"))

    result = _invoke(*_REMOVE, "--yes", "--idempotency-key", "one-key")

    assert result.exit_code == 0, result.output
    assert sync_api.requests[-1].headers["Idempotency-Key"] == "one-key"
    assert result.stdout.splitlines()[0] == "idempotency_key: one-key"


def test_remove_needs_yes_when_standard_input_is_not_a_terminal(
    sync_api: FakeSyncAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("infrahub_sync.cli._stdin_is_interactive", lambda: False)

    result = _invoke(*_REMOVE)

    assert result.exit_code == 2
    assert "pass --yes to remove" in result.stderr
    assert sync_api.requests == []


@pytest.mark.parametrize(("answer", "exit_code"), [("y\n", 0), ("n\n", 1)])
def test_remove_asks_for_confirmation_on_a_terminal(
    sync_api: FakeSyncAPI, monkeypatch: pytest.MonkeyPatch, answer: str, exit_code: int
) -> None:
    monkeypatch.setattr("infrahub_sync.cli._stdin_is_interactive", lambda: True)
    sync_api.answers[REMOVE_ROUTE] = httpx.Response(200, json=_adapter(state="removed"))

    result = RUNNER.invoke(app, list(_REMOVE), input=answer)

    assert result.exit_code == exit_code, result.output
    assert "Remove version 1.5.0 of the adapter netbox?" in result.stderr
    assert sync_api.routes == ([REMOVE_ROUTE] if exit_code == 0 else [])
    if exit_code:
        assert "no adapter version removed" in result.stderr


def test_remove_without_a_reason_sends_no_reason(sync_api: FakeSyncAPI) -> None:
    """The reason is optional (product owner, 2026-12-08): a removal without one sends no reason parameter."""
    sync_api.answers[REMOVE_ROUTE] = httpx.Response(200, json=_adapter(state="removed"))

    result = _invoke("adapters", "remove", "netbox", "1.5.0", "--yes")

    assert result.exit_code == 0, result.output
    assert sync_api.routes == [REMOVE_ROUTE]
    assert dict(sync_api.requests[-1].url.params) == {}


@pytest.mark.parametrize("reason", ["", " padded ", "line\nbreak", "x" * 513])
def test_remove_refuses_a_given_reason_outside_the_rules_before_any_request(sync_api: FakeSyncAPI, reason: str) -> None:
    result = _invoke("adapters", "remove", "netbox", "1.5.0", "--reason", reason, "--yes")

    assert result.exit_code != 0
    assert sync_api.requests == []


def test_remove_of_the_active_version_names_the_install_and_exits_1(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[REMOVE_ROUTE] = _refusal(409, "adapter-version-active")

    result = _invoke(*_REMOVE, "--yes")

    assert result.exit_code == 1
    assert "code: adapter-version-active" in result.stderr
    assert f"message: {ADAPTER_ERROR_MESSAGES['adapter-version-active']}" in result.stderr
    assert "adapters install" in ADAPTER_ERROR_MESSAGES["adapter-version-active"]
    assert "text of the Sync API" not in result.output
    assert "state:" not in result.stdout


@pytest.mark.parametrize(("status", "code"), [(404, "adapter-version-not-found"), (403, "forbidden")])
def test_remove_prints_the_code_of_another_refusal_and_exits_1(sync_api: FakeSyncAPI, status: int, code: str) -> None:
    sync_api.answers[REMOVE_ROUTE] = _refusal(status, code)

    result = _invoke(*_REMOVE, "--yes")

    assert result.exit_code == 1
    assert f"code: {code}" in result.stderr
    assert "text of the Sync API" not in result.output


# --- the commands of the move, removed --------------------------------------------------------


def test_the_adapters_and_configs_groups_hold_no_command_of_the_move() -> None:
    """An install changes the active version for every configuration (spec 031, T138)."""
    from infrahub_sync.cli import configs_app  # pylint: disable=import-outside-toplevel
    from infrahub_sync.cli_adapters import adapters_app  # pylint: disable=import-outside-toplevel

    assert sorted(command.name or "" for command in adapters_app.registered_commands) == [
        "history",
        "install",
        "list",
        "remove",
        "show",
    ]
    assert sorted(command.name or "" for command in configs_app.registered_commands) == [
        "check",
        "convert",
        "list",
        "register",
        "show",
        "validate",
        "version",
        "versions",
    ]


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param(("register", "netbox-1.5.0-py3-any.adapter.zip"), id="register"),
        pytest.param(("move", "netbox", "--to", "1.5.0", "--reason", "the fix", "--yes"), id="move"),
    ],
)
def test_a_removed_command_is_refused_as_an_unknown_command(sync_api: FakeSyncAPI, arguments: tuple[str, ...]) -> None:
    """`adapters register` and `adapters move` are removed (contracts/cli.md, T138)."""
    result = _invoke("adapters", *arguments)

    assert result.exit_code == 2
    assert "No such command" in result.stderr
    assert sync_api.requests == []


# --- build-status and build, removed (T248, T284) ----------------------------------------------------


@pytest.mark.parametrize("arguments", [("build-status", "build-1"), ("build", ".")], ids=["build-status", "build"])
def test_a_build_command_is_an_unknown_command(sync_api: FakeSyncAPI, arguments: tuple[str, ...]) -> None:
    """No adapter file is built: an install fetches and checks the source in the request (spec 031, T248, T284)."""
    result = _invoke("adapters", *arguments)

    assert result.exit_code == 2
    assert "No such command" in result.stderr
    assert sync_api.requests == []


def test_no_message_names_a_build_job() -> None:
    assert "adapter-build-not-found" not in ADAPTER_ERROR_MESSAGES
    assert all(
        "build-status" not in message and "build job" not in message for message in ADAPTER_ERROR_MESSAGES.values()
    )
