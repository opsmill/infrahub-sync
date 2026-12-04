"""The `adapters` commands that call the Sync API (spec 031, T137, T157, contracts/cli.md).

`list`, `show`, `history`, `install --file`, `install DIRECTORY`, `build-status`, `activate` and
`remove`, and the removal of the commands of the move (T138).
"""

from __future__ import annotations

import io
import json
import shutil
import zipfile
from collections import UserDict
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest
from typer.testing import CliRunner

from infrahub_sync import cli_adapters
from infrahub_sync.adapter_files import build as build_module
from infrahub_sync.adapter_files.libraries import LibraryFinding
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
INSTALL_ROUTE = "POST /adapters/install/file"
ME_ROUTE = "GET /me"
ACTIVATE_ROUTE = "POST /adapters/netbox/activate"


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
        "size_bytes": 1234,
        "python_tag": "py3",
        "platform": "any",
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
            "origin_text": "installed by an administrator",
            "source": {"kind": "file"},
            "supports_this_sync_version": True,
            "activated_by": "root",
            "activated_at": NOW.isoformat(),
            **active,
        },
        "kept_versions": ["1.4.0", version],
        "newer_maintained_version": None,
        "configurations": 40,
    }


def _action(**extra: object) -> dict[str, object]:
    """Return the answer of an install or an activation, with one configuration that is not valid."""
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


@pytest.fixture
def sync_api(sync_api: FakeSyncAPI) -> FakeSyncAPI:
    """The fake Sync API of `tests/cli/conftest.py`, which builds from source unless a test says otherwise.

    `adapters install DIRECTORY` and `adapters install --source` read `GET /api/me` first (FR-068a).
    """
    _source_builds(sync_api, enabled=True)
    return sync_api


@pytest.fixture
def adapter_file(tmp_path: Path) -> Path:
    path = tmp_path / "netbox-1.5.0-py3-any.adapter.zip"
    path.write_bytes(FILE_BYTES)
    return path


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
    image = {"origin": "image", "origin_text": "from the Sync image", "source": {"kind": "image"}}
    sync_api.answers["GET /adapters"] = httpx.Response(
        200,
        json={
            "items": [
                _listed("aci", "1.0.0", source=source),
                {**_listed("nautobot", "2.0.0", supports_this_sync_version=False, **image), "kept_versions": ["2.0.0"]},
                {**_listed(), "newer_maintained_version": "1.6.0"},
                {
                    "name": "webex",
                    "active": None,
                    "kept_versions": [],
                    "newer_maintained_version": None,
                    "configurations": 0,
                },
            ],
            "next_cursor": None,
        },
    )

    result = _invoke("adapters", "list")

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        f"aci\t1.0.0\tinstalled by an administrator adapter-source opsmill adapter-aci/1.0.0 adapters/aci {'d' * 40}"
        "\tsupported\t2 kept\t40 configurations",
        "nautobot\t2.0.0\tfrom the Sync image\tnot-supported\t1 kept\t40 configurations",
        "netbox\t1.5.0\tinstalled by an administrator file\tsupported\t2 kept\t40 configurations\tnewer: 1.6.0",
        "webex\t-\t-\t-\t0 kept\t0 configurations",
    ]
    assert not result.stderr
    assert dict(sync_api.requests[-1].url.params) == {}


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
            **_listed(),
            "versions": [_adapter(version="1.4.0", state="removed", kept=False, active=False), _adapter()],
            "configurations_not_valid": [{"config_id": "c-1", "name": "netbox-lab", "registry_version": 3}],
        },
    )

    result = _invoke("adapters", "show", "netbox")

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "adapter: netbox",
        "active_version: 1.5.0",
        f"sha256: {CHECKSUM}",
        "origin: installed by an administrator file",
        "supports_this_sync_version: true",
        "activated_by: root",
        "activated_at: 2026-11-24T10:00:00+00:00",
        "newer_maintained_version: <none>",
        "configurations: 40",
        "version: 1.4.0 removed",
        "version: 1.5.0 kept active",
        "not_valid: netbox-lab (c-1, version 3)",
    ]


def test_show_prints_the_fields_of_a_version(sync_api: FakeSyncAPI) -> None:
    sync_api.answers["GET /adapters/netbox/versions/1.5.0"] = httpx.Response(200, json=_detail())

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
        "size_bytes: 1234",
        "python_tag: py3",
        "platform: any",
        "sync_versions: >=3.0.0a6,<4",
        "supports_this_sync_version: true",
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
        "action": "activate",
        "version": "1.4.0",
        "previous_version": "1.5.0",
        "sha256": CHECKSUM,
        "actor": "root",
        "recorded_at": NOW.isoformat(),
        "reason": "1.5.0 breaks netbox-lab",
        "source": {"kind": "file"},
        "build_job_id": None,
        "invalid_configurations": 1,
        "file_kept": False,
    }
    sync_api.answers["GET /adapters/netbox/history"] = httpx.Response(
        200, json={"items": [entry], "next_cursor": "next-page"}
    )

    result = _invoke("adapters", "history", "netbox", "--limit", "1")

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "2026-11-24T10:00:00+00:00\tactivate\t1.4.0\tbefore 1.5.0\troot\tfile\tremoved\t1 not valid"
        "\t1.5.0 breaks netbox-lab"
    ]
    assert result.stderr.splitlines() == ["more entries: rerun with --cursor next-page"]
    assert dict(sync_api.requests[-1].url.params) == {"limit": "1"}


# --- install -------------------------------------------------------------------------------

_INSTALL = ("adapters", "install", "--reason", REASON)


def test_install_sends_the_file_and_prints_the_version_the_warning_and_the_counts(
    sync_api: FakeSyncAPI, adapter_file: Path
) -> None:
    sync_api.answers[INSTALL_ROUTE] = httpx.Response(201, json=_action())

    result = _invoke(*_INSTALL, "--file", str(adapter_file), "--yes", "--idempotency-key", "one-key")

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "idempotency_key: one-key",
        "adapter: netbox",
        "version: 1.5.0",
        f"sha256: {CHECKSUM}",
        "previous_version: 1.4.0",
        "check: false",
        "history_id: h-1",
        "not_valid: netbox-lab (c-1): versions 3 (latest), 2 (schedule nightly)",
        "finding: version 3: unknown-setting: /configuration/source/settings/x",
        "validated: 40",
        "not_valid: 1",
    ]
    (warning,) = result.stderr.splitlines()
    assert warning.startswith("warning: 1 configuration is not valid with version 1.5.0 of the adapter netbox")
    assert "infrahub-sync configs version" in warning
    assert "infrahub-sync schedules change" in warning
    request = sync_api.requests[-1]
    assert request.content == FILE_BYTES
    assert dict(request.url.params) == {"reason": REASON}
    assert request.headers["Idempotency-Key"] == "one-key"
    assert request.headers["Content-Type"] == "application/zip"


def test_install_with_check_sends_check_asks_for_no_confirmation_and_makes_a_key(
    sync_api: FakeSyncAPI, adapter_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("infrahub_sync.cli._stdin_is_interactive", lambda: False)
    sync_api.answers[INSTALL_ROUTE] = httpx.Response(
        200,
        json=_action(
            check=True, history_id=None, configurations_not_valid=[], summary={"validated": 40, "not_valid": 0}
        ),
    )

    result = _invoke(*_INSTALL, "--file", str(adapter_file), "--check")

    assert result.exit_code == 0, result.output
    key, *lines = result.stdout.splitlines()
    assert sync_api.requests[-1].headers["Idempotency-Key"] == key.removeprefix("idempotency_key: ")
    assert "check: true" in lines
    assert dict(sync_api.requests[-1].url.params) == {"reason": REASON, "check": "true"}
    assert not result.stderr


def test_install_prints_the_answer_as_json(sync_api: FakeSyncAPI, adapter_file: Path) -> None:
    sync_api.answers[INSTALL_ROUTE] = httpx.Response(201, json=_action())

    result = _invoke(*_INSTALL, "--file", str(adapter_file), "--yes", "--json")

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["adapter"] == {"name": "netbox", "version": "1.5.0", "sha256": CHECKSUM}


def test_install_needs_yes_when_standard_input_is_not_a_terminal(
    sync_api: FakeSyncAPI, adapter_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("infrahub_sync.cli._stdin_is_interactive", lambda: False)

    result = _invoke(*_INSTALL, "--file", str(adapter_file))

    assert result.exit_code == 2
    assert "pass --yes" in result.stderr
    assert sync_api.requests == []


@pytest.mark.parametrize(("answer", "exit_code"), [("y\n", 0), ("n\n", 1)])
def test_install_asks_for_confirmation_on_a_terminal(
    sync_api: FakeSyncAPI, adapter_file: Path, monkeypatch: pytest.MonkeyPatch, answer: str, exit_code: int
) -> None:
    monkeypatch.setattr("infrahub_sync.cli._stdin_is_interactive", lambda: True)
    sync_api.answers[INSTALL_ROUTE] = httpx.Response(201, json=_action())

    result = RUNNER.invoke(app, [*_INSTALL, "--file", str(adapter_file)], input=answer)

    assert result.exit_code == exit_code, result.output
    assert f"Install the adapter file {adapter_file.name} and make its version active?" in result.stderr
    assert sync_api.routes == ([INSTALL_ROUTE] if exit_code == 0 else [])


def test_install_needs_a_file_and_a_reason_before_any_request(sync_api: FakeSyncAPI, adapter_file: Path) -> None:
    without_file = _invoke(*_INSTALL, "--yes")
    without_reason = _invoke("adapters", "install", "--file", str(adapter_file), "--yes")

    assert (without_file.exit_code, without_reason.exit_code) == (2, 2)
    assert "pass exactly one of DIRECTORY" in without_file.stderr
    assert "--file FILE" in without_file.stderr
    assert sync_api.requests == []


def test_install_refuses_a_file_that_does_not_exist_before_any_request(sync_api: FakeSyncAPI, tmp_path: Path) -> None:
    result = _invoke(*_INSTALL, "--file", str(tmp_path / "missing.adapter.zip"), "--yes")

    assert result.exit_code == 2
    assert sync_api.requests == []


_FINDINGS = [
    {"code": "adapter-library-version", "message": "httpx<0.1 is required and Sync provides 0.28.1"},
    {"code": "adapter-library-missing", "message": "no library provides other-lib"},
    "another shape",
]
# Each refusal: the answer of the Sync API, and the lines that the command prints after the message.
REFUSALS: dict[str, tuple[int, dict[str, object] | None, list[str]]] = {
    "adapter-declaration-invalid": (422, {"field": "name"}, ["field: name"]),
    "adapter-file-too-large": (
        413,
        {"limit": "file-bytes", "maximum": 67108864},
        ["limit: file-bytes", "maximum: 67108864"],
    ),
    "adapter-library-version": (
        422,
        {"findings": _FINDINGS},
        [
            "finding: adapter-library-version: httpx<0.1 is required and Sync provides 0.28.1",
            "finding: adapter-library-missing: no library provides other-lib",
        ],
    ),
    "adapter-version-exists": (409, None, []),
    "object-store-unavailable": (503, None, []),
}


@pytest.mark.parametrize("code", list(REFUSALS))
def test_install_prints_the_code_and_the_cause_of_a_refusal_and_exits_1(
    sync_api: FakeSyncAPI, adapter_file: Path, code: str
) -> None:
    status, details, lines = REFUSALS[code]
    sync_api.answers[INSTALL_ROUTE] = _refusal(status, code, details)

    result = _invoke(*_INSTALL, "--file", str(adapter_file), "--yes", "--idempotency-key", "one-key")

    assert result.exit_code == 1
    assert result.stdout.splitlines() == ["idempotency_key: one-key"]
    printed = result.stderr.splitlines()
    assert f"code: {code}" in printed
    assert printed[-len(lines) - 1 :] == [f"message: {ADAPTER_ERROR_MESSAGES[code]}", *lines]
    assert "text of the Sync API" not in result.output


def test_install_prints_at_most_twenty_findings_of_a_refusal(sync_api: FakeSyncAPI, adapter_file: Path) -> None:
    findings = [{"code": "adapter-module-collision", "message": f"module {index}"} for index in range(25)]
    sync_api.answers[INSTALL_ROUTE] = _refusal(422, "adapter-module-collision", {"findings": findings})

    result = _invoke(*_INSTALL, "--file", str(adapter_file), "--yes")

    printed = result.stderr.splitlines()
    assert len([line for line in printed if line.startswith("finding: ")]) == 20
    assert printed[-1] == "more_findings: 5"


def test_the_refusal_of_an_account_without_manage_adapters_exits_1(sync_api: FakeSyncAPI, adapter_file: Path) -> None:
    sync_api.answers[INSTALL_ROUTE] = _refusal(403, "forbidden", {"permission": "manage-adapters"})

    result = _invoke(*_INSTALL, "--file", str(adapter_file), "--yes")

    assert result.exit_code == 1
    assert "code: forbidden" in result.stderr
    assert "Adapter Manager" in result.stderr


# --- install --file under a reserved name (decision of 2026-12-01, T181) ------------------------

_RESERVED_WARNING = (
    "warning: the adapter name netbox is reserved: the Sync image carries this adapter. Version 1.5.0 {verb} "
    "from a prebuilt file because of --allow-reserved-name; Sync does not check where the file comes from, so its "
    "origin is taken on trust"
)


@pytest.mark.parametrize(("check", "verb"), [(False, "is installed"), (True, "would be installed")])
def test_install_with_the_option_sends_it_and_warns_when_the_name_is_reserved(
    sync_api: FakeSyncAPI, adapter_file: Path, *, check: bool, verb: str
) -> None:
    answer = _action(configurations_not_valid=[], summary={"validated": 40, "not_valid": 0})
    if check:
        answer = {**answer, "check": True, "history_id": None}
    sync_api.answers[INSTALL_ROUTE] = httpx.Response(
        200 if check else 201, json={**answer, "reserved_name_override": True}
    )
    flags = ("--check",) if check else ("--yes",)

    result = _invoke(*_INSTALL, "--file", str(adapter_file), "--allow-reserved-name", *flags)

    assert result.exit_code == 0, result.output
    assert result.stderr.splitlines() == [_RESERVED_WARNING.format(verb=verb)]
    expected = {"reason": REASON, "allow_reserved_name": "true"} | ({"check": "true"} if check else {})
    assert dict(sync_api.requests[-1].url.params) == expected


def test_install_with_the_option_and_a_name_that_is_not_reserved_prints_no_warning(
    sync_api: FakeSyncAPI, adapter_file: Path
) -> None:
    answer = _action(configurations_not_valid=[], summary={"validated": 40, "not_valid": 0})
    sync_api.answers[INSTALL_ROUTE] = httpx.Response(201, json={**answer, "reserved_name_override": False})

    result = _invoke(*_INSTALL, "--file", str(adapter_file), "--allow-reserved-name", "--yes")

    assert result.exit_code == 0, result.output
    assert not result.stderr


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param(("DIRECTORY",), id="directory"),
        pytest.param(("--source", "opsmill", "--ref", "adapters/netbox/1.5.0"), id="adapter-source"),
    ],
)
def test_the_option_applies_to_a_prebuilt_file_only(
    sync_api: FakeSyncAPI, project: Path, arguments: tuple[str, ...]
) -> None:
    given = [str(project) if argument == "DIRECTORY" else argument for argument in arguments]

    result = _invoke(*_INSTALL, *given, "--allow-reserved-name", "--yes")

    assert result.exit_code == 2
    assert "--allow-reserved-name applies to --file only" in result.stderr
    assert sync_api.requests == []


def test_the_message_of_a_reserved_name_names_the_option_of_a_prebuilt_file() -> None:
    message = ADAPTER_ERROR_MESSAGES["adapter-name-reserved"]

    assert "--allow-reserved-name" in message
    assert "--file" in message


def test_history_and_show_say_that_a_version_was_installed_under_a_reserved_name(sync_api: FakeSyncAPI) -> None:
    entry = {
        "history_id": "h-1",
        "action": "install",
        "version": "1.5.0",
        "previous_version": None,
        "sha256": CHECKSUM,
        "actor": "root",
        "recorded_at": NOW.isoformat(),
        "reason": REASON,
        "source": {"kind": "file"},
        "build_job_id": None,
        "invalid_configurations": 0,
        "file_kept": True,
        "reserved_name_override": True,
    }
    sync_api.answers["GET /adapters/netbox/history"] = httpx.Response(200, json={"items": [entry]})
    sync_api.answers["GET /adapters/netbox"] = httpx.Response(
        200,
        json={**_listed(reserved_name_override=True), "versions": [_adapter()], "configurations_not_valid": []},
    )

    history = _invoke("adapters", "history", "netbox")
    show = _invoke("adapters", "show", "netbox")

    assert history.exit_code == 0, history.output
    assert history.stdout.splitlines() == [
        f"2026-11-24T10:00:00+00:00\tinstall\t1.5.0\tbefore -\troot\tfile under a reserved name\tkept\t0 not valid\t{REASON}"
    ]
    assert show.exit_code == 0, show.output
    assert "origin: installed by an administrator file under a reserved name" in show.stdout.splitlines()


# --- install DIRECTORY and build-status ----------------------------------------------------

SOURCE_ROUTE = "POST /adapters/install/source"
BUILD_ROUTE = "GET /adapter-builds/build-1"
_MARKER_PROJECT = Path(__file__).resolve().parents[1] / "fixtures" / "adapter_projects" / "marker"
_PACKED = [
    "infrahub-sync-adapter.json",
    "infrahub_sync_marker/__init__.py",
    "infrahub_sync_marker/_build_backend.py",
    "infrahub_sync_marker/adapter.py",
    "pyproject.toml",
    "uv.lock",
]


class _Answers(UserDict[str, Any]):
    """The answers of a `FakeSyncAPI`, where a list answers its responses in turn and then repeats the last."""

    def __getitem__(self, key: str) -> Any:  # noqa: ANN401 - an answer, or a list of answers
        value = self.data[key]
        if isinstance(value, list):
            return value.pop(0) if len(value) > 1 else value[0]
        return value


def _answers_in_turn(sync_api: FakeSyncAPI) -> _Answers:
    """Give `sync_api` answers that a list can hold in turn, and return them."""
    answers = _Answers(sync_api.answers)
    sync_api.answers = cast("dict[str, httpx.Response]", answers)
    return answers


def _job(state: str = "waiting", **extra: object) -> dict[str, object]:
    """Return the answer of the build job route for ``build-1``."""
    return {
        "build_job_id": "build-1",
        "state": state,
        "cause": None,
        "message": None,
        "adapter": {"name": "marker", "version": "1.0.0", "sha256": None},
        "source": {"kind": "archive", "sha256": CHECKSUM},
        "check": False,
        "requested_by": "root",
        "requested_at": NOW.isoformat(),
        "started_at": None,
        "ended_at": None,
        "install": None,
        **extra,
    }


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """Return a copy of the marker project, with files that a source archive never holds."""
    directory = tmp_path / "marker"
    shutil.copytree(_MARKER_PROJECT, directory)
    (directory / "tests").mkdir()
    (directory / "tests" / "test_adapter.py").write_text("def test(): ...\n")
    (directory / ".venv").mkdir()
    (directory / ".venv" / "pyvenv.cfg").write_text("home = /usr\n")
    (directory / "infrahub_sync_marker" / "__pycache__").mkdir(exist_ok=True)
    (directory / "infrahub_sync_marker" / "__pycache__" / "adapter.cpython-313.pyc").write_bytes(b"byte code")
    (directory / "infrahub_sync_marker" / "linked.py").symlink_to(directory / "tests" / "test_adapter.py")
    return directory


@pytest.fixture
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_adapters, "_POLL_SECONDS", 0.0)


def test_install_directory_packs_the_project_waits_for_the_job_and_prints_the_result(
    sync_api: FakeSyncAPI, project: Path, no_pause: None
) -> None:
    del no_pause
    answers = _answers_in_turn(sync_api)
    answers[SOURCE_ROUTE] = httpx.Response(202, json=_job())
    built = _action(adapter={"name": "marker", "version": "1.0.0", "sha256": CHECKSUM})
    answers[BUILD_ROUTE] = [
        httpx.Response(200, json=_job()),
        httpx.Response(200, json=_job("building")),
        httpx.Response(200, json=_job("building")),
        httpx.Response(200, json=_job("built", install=built)),
    ]

    result = _invoke(*_INSTALL, str(project), "--yes", "--idempotency-key", "one-key")

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[:8] == [
        "idempotency_key: one-key",
        "build_job_id: build-1",
        "state: waiting",
        "adapter: marker",
        "version: 1.0.0",
        "state: building",
        "state: built",
        "adapter: marker",
    ]
    assert "finding: version 3: unknown-setting: /configuration/source/settings/x" in lines
    assert result.stderr.startswith("warning: 1 configuration is not valid with version 1.0.0")
    request = sync_api.requests[1]
    assert sync_api.routes[:2] == [ME_ROUTE, SOURCE_ROUTE]
    assert dict(request.url.params) == {"reason": REASON}
    assert request.headers["Content-Type"] == "application/zip"
    assert request.headers["Idempotency-Key"] == "one-key"
    with zipfile.ZipFile(io.BytesIO(request.content)) as archive:
        assert sorted(archive.namelist()) == _PACKED
    assert set(sync_api.routes[2:]) == {BUILD_ROUTE}


def test_install_directory_with_no_wait_prints_the_job_and_exits(sync_api: FakeSyncAPI, project: Path) -> None:
    sync_api.answers[SOURCE_ROUTE] = httpx.Response(202, json=_job())

    result = _invoke(*_INSTALL, str(project), "--yes", "--no-wait", "--idempotency-key", "one-key")

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "idempotency_key: one-key",
        "build_job_id: build-1",
        "state: waiting",
        "adapter: marker",
        "version: 1.0.0",
    ]
    assert sync_api.routes == [ME_ROUTE, SOURCE_ROUTE]


def test_install_directory_with_no_wait_and_json_prints_the_job(sync_api: FakeSyncAPI, project: Path) -> None:
    sync_api.answers[SOURCE_ROUTE] = httpx.Response(202, json=_job())

    result = _invoke(*_INSTALL, str(project), "--yes", "--no-wait", "--json")

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["build_job_id"] == "build-1"


def test_install_directory_with_json_prints_only_the_ended_job(
    sync_api: FakeSyncAPI, project: Path, no_pause: None
) -> None:
    del no_pause
    answers = _answers_in_turn(sync_api)
    answers[SOURCE_ROUTE] = httpx.Response(202, json=_job())
    answers[BUILD_ROUTE] = [
        httpx.Response(200, json=_job("building")),
        httpx.Response(200, json=_job("built", install=_action())),
    ]

    result = _invoke(*_INSTALL, str(project), "--yes", "--json")

    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert (document["state"], document["install"]["history_id"]) == ("built", "h-1")


def test_install_directory_with_check_reads_only_the_declaration(
    sync_api: FakeSyncAPI, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("infrahub_sync.cli._stdin_is_interactive", lambda: False)
    sync_api.answers[SOURCE_ROUTE] = httpx.Response(
        200,
        json=_action(
            adapter={"name": "marker", "version": "1.0.0", "sha256": None},
            check=True,
            history_id=None,
            libraries_checked=False,
        ),
    )

    result = _invoke(*_INSTALL, str(project), "--check")

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert "sha256: <none>" in lines
    assert "libraries not checked: --check reads only the declaration" in lines
    assert dict(sync_api.requests[-1].url.params) == {"reason": REASON, "check": "true"}
    assert sync_api.routes == [ME_ROUTE, SOURCE_ROUTE]


def test_install_directory_without_a_lock_exits_1_before_any_request(sync_api: FakeSyncAPI, project: Path) -> None:
    (project / "uv.lock").unlink()

    result = _invoke(*_INSTALL, str(project), "--yes")

    assert result.exit_code == 1
    assert result.stderr.splitlines() == [
        "error: the project has no uv.lock",
        "hint: run `uv lock` in the project directory, then run the command again",
    ]
    assert sync_api.requests == []


@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param(("--file", "FILE"), id="directory-and-file"),
        pytest.param(("--no-wait", "--file-only"), id="no-wait-with-file"),
    ],
)
def test_install_refuses_a_combination_of_arguments_before_any_request(
    sync_api: FakeSyncAPI, project: Path, adapter_file: Path, arguments: tuple[str, ...]
) -> None:
    if arguments[1] == "FILE":
        result = _invoke(*_INSTALL, str(project), "--file", str(adapter_file), "--yes")
        assert "pass exactly one of DIRECTORY" in result.stderr
    else:
        result = _invoke(*_INSTALL, "--file", str(adapter_file), "--no-wait", "--yes")
        assert "--no-wait applies to the build job of a DIRECTORY" in result.stderr

    assert result.exit_code == 2
    assert sync_api.requests == []


def test_a_failed_build_job_prints_its_cause_and_its_message_and_exits_1(
    sync_api: FakeSyncAPI, project: Path, no_pause: None
) -> None:
    del no_pause
    message = (
        "The uv.lock takes a library from a local path, a Git repository or an address; publish it to the package "
        "index and lock the project again. Library: acme-lib."
    )
    sync_api.answers[SOURCE_ROUTE] = httpx.Response(202, json=_job())
    sync_api.answers[BUILD_ROUTE] = httpx.Response(
        200, json=_job("failed", cause="adapter-source-local-path", message=message)
    )

    result = _invoke(*_INSTALL, str(project), "--yes")

    assert result.exit_code == 1
    assert "state: failed" in result.stdout.splitlines()
    assert result.stderr.splitlines() == [
        "error: the build job failed",
        "code: adapter-source-local-path",
        f"message: {message}",
    ]


def test_a_built_job_whose_install_was_refused_prints_the_refusal_and_exits_1(
    sync_api: FakeSyncAPI, project: Path, no_pause: None
) -> None:
    del no_pause
    refusal = {"error": {"code": "adapter-version-exists", "message": "text of the Sync API", "status": 409}}
    sync_api.answers[SOURCE_ROUTE] = httpx.Response(202, json=_job())
    sync_api.answers[BUILD_ROUTE] = httpx.Response(200, json=_job("built", install=refusal))

    result = _invoke(*_INSTALL, str(project), "--yes")

    assert result.exit_code == 1
    printed = result.stderr.splitlines()
    assert "code: adapter-version-exists" in printed
    assert printed[-1] == f"message: {ADAPTER_ERROR_MESSAGES['adapter-version-exists']}"
    assert "text of the Sync API" not in result.output


@pytest.mark.parametrize(
    ("code", "details", "lines"),
    [
        ("adapter-source-local-path", {"library": "acme-lib"}, ["library: acme-lib"]),
        ("adapter-name-reserved", {"name": "netbox"}, ["name: netbox"]),
        ("adapter-source-invalid", {"field": "README.md"}, ["field: README.md"]),
        ("adapter-source-builds-disabled", None, []),
        ("adapter-source-installer-arguments", None, []),
    ],
)
def test_install_directory_prints_the_refusal_of_the_sync_api_and_exits_1(
    sync_api: FakeSyncAPI, project: Path, code: str, details: dict[str, object] | None, lines: list[str]
) -> None:
    sync_api.answers[SOURCE_ROUTE] = _refusal(422, code, details)

    result = _invoke(*_INSTALL, str(project), "--yes")

    assert result.exit_code == 1
    printed = result.stderr.splitlines()
    assert f"code: {code}" in printed
    assert printed[-len(lines) - 1 :] == [f"message: {ADAPTER_ERROR_MESSAGES[code]}", *lines]
    assert "text of the Sync API" not in result.output


# --- install --source (T163) --------------------------------------------------------------------

ADAPTER_SOURCE_ROUTE = "POST /adapters/install/adapter-source"
_GIT_SOURCE = {
    "kind": "adapter-source",
    "adapter_source": "opsmill",
    "address": "https://github.com/opsmill/infrahub-sync",
    "reference": "adapter-netbox/1.5.0",
    "directory": "adapters/netbox",
}


def test_install_source_sends_the_name_the_reference_and_the_directory_and_follows_the_job(
    sync_api: FakeSyncAPI, no_pause: None
) -> None:
    del no_pause
    answers = _answers_in_turn(sync_api)
    answers[ADAPTER_SOURCE_ROUTE] = httpx.Response(202, json=_job(adapter=None, source=_GIT_SOURCE))
    built = _action()
    answers[BUILD_ROUTE] = [
        httpx.Response(200, json=_job("building", source=_GIT_SOURCE)),
        httpx.Response(200, json=_job("built", source={**_GIT_SOURCE, "commit": "d" * 40}, install=built)),
    ]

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
    lines = result.stdout.splitlines()
    assert lines[:5] == [
        "idempotency_key: one-key",
        "build_job_id: build-1",
        "state: waiting",
        "state: building",
        "state: built",
    ]
    assert "adapter: netbox" in lines
    request = sync_api.requests[1]
    assert sync_api.routes[:2] == [ME_ROUTE, ADAPTER_SOURCE_ROUTE]
    assert request.headers["Idempotency-Key"] == "one-key"
    # The request names the adapter source; it holds no token and no address.
    assert json.loads(request.content) == {
        "adapter_source": "opsmill",
        "reference": "adapter-netbox/1.5.0",
        "directory": "adapters/netbox",
        "reason": REASON,
        "check": False,
    }
    assert set(sync_api.routes[2:]) == {BUILD_ROUTE}


def test_install_source_with_check_waits_for_the_check_job_and_changes_nothing(
    sync_api: FakeSyncAPI, monkeypatch: pytest.MonkeyPatch, no_pause: None
) -> None:
    del no_pause
    monkeypatch.setattr("infrahub_sync.cli._stdin_is_interactive", lambda: False)
    checked = _action(
        adapter={"name": "netbox", "version": "1.5.0", "sha256": None},
        check=True,
        history_id=None,
        libraries_checked=False,
    )
    answers = _answers_in_turn(sync_api)
    answers[ADAPTER_SOURCE_ROUTE] = httpx.Response(202, json=_job(adapter=None, source=_GIT_SOURCE, check=True))
    answers[BUILD_ROUTE] = httpx.Response(200, json=_job("built", source=_GIT_SOURCE, check=True, install=checked))

    result = _invoke(*_INSTALL, "--source", "opsmill", "--ref", "adapter-netbox/1.5.0", "--check")

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert "check: true" in lines
    assert "libraries not checked: --check reads only the declaration" in lines
    assert json.loads(sync_api.requests[1].content)["check"] is True
    assert json.loads(sync_api.requests[1].content)["directory"] is None


def test_install_source_prints_the_reserved_name_of_a_failed_job_and_exits_1(
    sync_api: FakeSyncAPI, no_pause: None
) -> None:
    del no_pause
    message = "The declaration names a reserved adapter name."
    sync_api.answers[ADAPTER_SOURCE_ROUTE] = httpx.Response(202, json=_job(adapter=None, source=_GIT_SOURCE))
    sync_api.answers[BUILD_ROUTE] = httpx.Response(
        200, json=_job("failed", source=_GIT_SOURCE, cause="adapter-name-reserved", message=message)
    )

    result = _invoke(*_INSTALL, "--source", "opsmill", "--ref", "d" * 40, "--yes")

    assert result.exit_code == 1
    assert result.stderr.splitlines() == [
        "error: the build job failed",
        "code: adapter-name-reserved",
        f"message: {message}",
    ]


def test_install_source_of_an_unknown_adapter_source_exits_1(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[ADAPTER_SOURCE_ROUTE] = _refusal(404, "adapter-source-not-found", {"name": "missing"})

    result = _invoke(*_INSTALL, "--source", "missing", "--ref", "v1.0.0", "--yes")

    assert result.exit_code == 1
    assert "code: adapter-source-not-found" in result.stderr.splitlines()
    assert sync_api.routes == [ME_ROUTE, ADAPTER_SOURCE_ROUTE]


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        pytest.param(("--source", "opsmill"), "--source needs --ref", id="no-ref"),
        pytest.param(("--ref", "v1.0.0", "--file", "FILE"), "--ref and --directory apply to --source only", id="ref"),
        pytest.param(("--source", "opsmill", "--ref", "v1", "--file", "FILE"), "pass exactly one of", id="two"),
    ],
)
def test_install_source_refuses_a_combination_of_arguments_before_any_request(
    sync_api: FakeSyncAPI, adapter_file: Path, arguments: tuple[str, ...], message: str
) -> None:
    given = [str(adapter_file) if argument == "FILE" else argument for argument in arguments]

    result = _invoke(*_INSTALL, *given, "--yes")

    assert result.exit_code == 2
    assert message in result.stderr
    assert sync_api.requests == []


@pytest.mark.parametrize("arguments", [("--ref=--upload-pack=x",), ("--ref=v1..2",), ("--ref=v1", "--directory=../up")])
def test_install_source_refuses_a_reference_or_a_directory_before_any_request(
    sync_api: FakeSyncAPI, arguments: tuple[str, ...]
) -> None:
    result = _invoke(*_INSTALL, "--source", "opsmill", *arguments, "--yes")

    assert result.exit_code == 2
    assert result.stderr.startswith("error: a ")
    assert sync_api.requests == []


def test_the_message_of_disabled_builds_names_the_setting_and_the_prebuilt_file() -> None:
    message = ADAPTER_ERROR_MESSAGES["adapter-source-builds-disabled"]

    assert "INFRAHUB_SYNC_SOURCE_BUILDS" in message
    assert "prebuilt adapter file" in message
    assert "infrahub-sync adapters build" in message
    assert "infrahub-sync adapters install --file" in message
    assert "package index" not in message


# --- Prebuilt-only mode (T192; FR-068a, FR-068b, SC-019) ------------------------------------------------


def test_package_index_is_an_unknown_command(sync_api: FakeSyncAPI) -> None:
    result = _invoke("adapters", "package-index", "show")

    assert result.exit_code == 2
    assert "No such command 'package-index'" in result.stderr
    assert sync_api.requests == []


def _source_builds(sync_api: FakeSyncAPI, *, enabled: bool) -> None:
    sync_api.answers[ME_ROUTE] = httpx.Response(
        200, json={"actor": "admin", "administrator": True, "approval_required": False, "source_builds": enabled}
    )


def _from_a_source(kind: str, project: Path) -> tuple[str, ...]:
    if kind == "directory":
        return (*_INSTALL, str(project))
    return (*_INSTALL, "--source", "opsmill", "--ref", "adapters/netbox/1.5.0")


# What the CLI prints for the refusal of the install route, whether it reads it from `GET /api/me` or
# from the answer of the Sync API.
_DISABLED_LINES = [
    "error: api",
    "status: 422",
    "code: adapter-source-builds-disabled",
    "run_id: <none>",
    "mutation_id: <none>",
    f"message: {ADAPTER_ERROR_MESSAGES['adapter-source-builds-disabled']}",
]


@pytest.mark.parametrize("check", [False, True], ids=["install", "check"])
@pytest.mark.parametrize("kind", ["directory", "source"])
def test_an_install_from_a_source_is_refused_before_any_upload_in_prebuilt_only_mode(
    sync_api: FakeSyncAPI,
    project: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    check: bool,  # noqa: FBT001
) -> None:
    _source_builds(sync_api, enabled=False)
    packed: list[Path] = []
    monkeypatch.setattr(cli_adapters, "_pack", lambda directory: packed.append(directory) or b"")
    arguments = (*_from_a_source(kind, project), "--yes", *(("--check",) if check else ()))

    result = _invoke(*arguments)

    assert result.exit_code == 1, result.output
    assert [line for line in result.stderr.splitlines() if not line.startswith("idempotency_key")] == _DISABLED_LINES
    assert sync_api.routes == [ME_ROUTE]
    assert packed == []


def test_an_install_of_a_prebuilt_file_does_not_read_the_setting(sync_api: FakeSyncAPI, adapter_file: Path) -> None:
    _source_builds(sync_api, enabled=False)
    sync_api.answers[INSTALL_ROUTE] = httpx.Response(201, json=_action())

    result = _invoke(*_INSTALL, "--file", str(adapter_file), "--yes")

    assert result.exit_code == 0, result.output
    assert sync_api.routes == [INSTALL_ROUTE]


@pytest.mark.parametrize("kind", ["directory", "source"])
def test_a_refusal_of_the_sync_api_after_an_answer_true_is_printed_the_same_way(
    sync_api: FakeSyncAPI, project: Path, kind: str
) -> None:
    # The setting changed between the read of `GET /api/me` and the install request.
    _source_builds(sync_api, enabled=True)
    route = SOURCE_ROUTE if kind == "directory" else ADAPTER_SOURCE_ROUTE
    sync_api.answers[route] = _refusal(422, "adapter-source-builds-disabled")

    result = _invoke(*_from_a_source(kind, project), "--yes")

    assert result.exit_code == 1, result.output
    assert [line for line in result.stderr.splitlines() if not line.startswith("idempotency_key")] == _DISABLED_LINES
    assert sync_api.routes == [ME_ROUTE, route]
    assert "text of the Sync API" not in result.output


def test_build_status_prints_a_job_that_has_not_ended_and_exits_0(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[BUILD_ROUTE] = httpx.Response(200, json=_job("building"))

    result = _invoke("adapters", "build-status", "build-1")

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "build_job_id: build-1",
        "state: building",
        "adapter: marker",
        "version: 1.0.0",
    ]
    assert sync_api.routes == [BUILD_ROUTE]


def test_build_status_prints_the_result_of_the_install_as_install_does(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[BUILD_ROUTE] = httpx.Response(200, json=_job("built", install=_action()))

    result = _invoke("adapters", "build-status", "build-1")

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[:3] == ["build_job_id: build-1", "state: built", "adapter: marker"]
    assert "history_id: h-1" in lines
    assert "validated: 40" in lines


def test_build_status_of_a_failed_job_exits_1(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[BUILD_ROUTE] = httpx.Response(
        200, json=_job("failed", cause="adapter-build-not-taken", message="No worker took the build job.")
    )

    result = _invoke("adapters", "build-status", "build-1", "--json")

    assert result.exit_code == 1
    assert json.loads(result.stdout)["cause"] == "adapter-build-not-taken"


def test_build_status_with_wait_waits_until_the_job_ends(sync_api: FakeSyncAPI, no_pause: None) -> None:
    del no_pause
    answers = _answers_in_turn(sync_api)
    answers[BUILD_ROUTE] = [
        httpx.Response(200, json=_job()),
        httpx.Response(200, json=_job("building")),
        httpx.Response(200, json=_job("built", install=_action())),
    ]

    result = _invoke("adapters", "build-status", "build-1", "--wait")

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[:6] == [
        "build_job_id: build-1",
        "state: waiting",
        "adapter: marker",
        "version: 1.0.0",
        "state: building",
        "state: built",
    ]
    assert len(sync_api.requests) == 3


def test_an_interrupted_wait_names_build_status_and_leaves_the_job(
    sync_api: FakeSyncAPI, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupted(_seconds: float) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli_adapters.time, "sleep", interrupted)
    sync_api.answers[SOURCE_ROUTE] = httpx.Response(202, json=_job())

    result = _invoke(*_INSTALL, str(project), "--yes")

    assert result.exit_code == 130
    assert result.stderr.splitlines() == [
        "stopped waiting; the build job goes on, and `infrahub-sync adapters build-status build-1` reads it"
    ]
    assert sync_api.routes == [ME_ROUTE, SOURCE_ROUTE]


def test_build_status_of_an_unknown_job_exits_1(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[BUILD_ROUTE] = _refusal(404, "adapter-build-not-found")

    result = _invoke("adapters", "build-status", "build-1")

    assert result.exit_code == 1
    assert "code: adapter-build-not-found" in result.stderr


# --- activate ------------------------------------------------------------------------------

_ACTIVATE = ("adapters", "activate", "netbox", "1.4.0", "--reason", "1.5.0 breaks netbox-lab")


def test_activate_sends_the_version_and_the_reason_and_prints_the_result_as_install_does(
    sync_api: FakeSyncAPI,
) -> None:
    sync_api.answers[ACTIVATE_ROUTE] = httpx.Response(
        200, json=_action(adapter={"name": "netbox", "version": "1.4.0", "sha256": CHECKSUM}, previous_version="1.5.0")
    )

    result = _invoke(*_ACTIVATE, "--yes", "--idempotency-key", "one-key")

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[:5] == [
        "idempotency_key: one-key",
        "adapter: netbox",
        "version: 1.4.0",
        f"sha256: {CHECKSUM}",
        "previous_version: 1.5.0",
    ]
    assert "finding: version 3: unknown-setting: /configuration/source/settings/x" in lines
    assert result.stderr.startswith("warning: 1 configuration is not valid with version 1.4.0")
    assert json.loads(sync_api.requests[-1].content) == {
        "version": "1.4.0",
        "reason": "1.5.0 breaks netbox-lab",
        "check": False,
    }
    assert sync_api.requests[-1].headers["Idempotency-Key"] == "one-key"


def test_activate_with_check_sends_check_and_asks_for_no_confirmation(
    sync_api: FakeSyncAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("infrahub_sync.cli._stdin_is_interactive", lambda: False)
    sync_api.answers[ACTIVATE_ROUTE] = httpx.Response(200, json=_action(check=True, history_id=None))

    result = _invoke(*_ACTIVATE, "--check")

    assert result.exit_code == 0, result.output
    assert json.loads(sync_api.requests[-1].content)["check"] is True


def test_activate_needs_yes_when_standard_input_is_not_a_terminal(
    sync_api: FakeSyncAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("infrahub_sync.cli._stdin_is_interactive", lambda: False)

    result = _invoke(*_ACTIVATE)

    assert result.exit_code == 2
    assert "pass --yes" in result.stderr
    assert sync_api.requests == []


_SYNC_VERSION_FINDING: dict[str, object] = {"code": "adapter-sync-version-unsupported", "message": "needs Sync 4"}


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (404, "adapter-version-not-found"),
        (409, "adapter-version-not-kept"),
        (409, "adapter-version-active"),
        (422, "adapter-sync-version-unsupported"),
    ],
)
def test_activate_prints_the_code_and_the_message_of_a_refusal_and_exits_1(
    sync_api: FakeSyncAPI, status: int, code: str
) -> None:
    sync_api.answers[ACTIVATE_ROUTE] = _refusal(status, code, {"findings": [_SYNC_VERSION_FINDING]})

    result = _invoke(*_ACTIVATE, "--yes")

    assert result.exit_code == 1
    assert f"code: {code}" in result.stderr
    assert f"message: {ADAPTER_ERROR_MESSAGES[code]}" in result.stderr
    assert "text of the Sync API" not in result.output


def test_the_message_of_a_version_that_is_not_kept_names_the_install() -> None:
    assert "install of the same version stores it again" in ADAPTER_ERROR_MESSAGES["adapter-version-not-kept"]
    assert "adapters activate" in ADAPTER_ERROR_MESSAGES["adapter-version-active"]
    assert "adapters install" in ADAPTER_ERROR_MESSAGES["adapter-version-active"]


# --- the commands of the move, removed --------------------------------------------------------


def test_the_adapters_and_configs_groups_hold_no_command_of_the_move() -> None:
    """An install or an activation changes the active version for every configuration (spec 031, T138)."""
    from infrahub_sync.cli import configs_app  # pylint: disable=import-outside-toplevel
    from infrahub_sync.cli_adapters import adapters_app  # pylint: disable=import-outside-toplevel

    assert sorted(command.name or "" for command in adapters_app.registered_commands) == [
        "activate",
        "build",
        "build-status",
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


# --- build ---------------------------------------------------------------------------------


# --- remove --------------------------------------------------------------------------------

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


def test_remove_needs_the_reason(sync_api: FakeSyncAPI) -> None:
    result = _invoke("adapters", "remove", "netbox", "1.5.0", "--yes")

    assert result.exit_code == 2
    assert sync_api.requests == []


def test_remove_of_the_active_version_names_the_activation_and_the_install_and_exits_1(sync_api: FakeSyncAPI) -> None:
    sync_api.answers[REMOVE_ROUTE] = _refusal(409, "adapter-version-active")

    result = _invoke(*_REMOVE, "--yes")

    assert result.exit_code == 1
    assert "code: adapter-version-active" in result.stderr
    assert f"message: {ADAPTER_ERROR_MESSAGES['adapter-version-active']}" in result.stderr
    assert "text of the Sync API" not in result.output
    assert "state:" not in result.stdout


@pytest.mark.parametrize(("status", "code"), [(404, "adapter-version-not-found"), (403, "forbidden")])
def test_remove_prints_the_code_of_another_refusal_and_exits_1(sync_api: FakeSyncAPI, status: int, code: str) -> None:
    sync_api.answers[REMOVE_ROUTE] = _refusal(status, code)

    result = _invoke(*_REMOVE, "--yes")

    assert result.exit_code == 1
    assert f"code: {code}" in result.stderr
    assert "text of the Sync API" not in result.output


def test_build_needs_no_sync_api_and_no_session(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """`adapters build` reads no address: with none set, it reaches its own check of the project."""
    monkeypatch.delenv("INFRAHUB_SYNC_API_URL", raising=False)
    empty = tmp_path / "project"
    empty.mkdir()

    result = _invoke("adapters", "build", str(empty), "--output", str(tmp_path / "out"))

    assert result.exit_code == 1
    assert "INFRAHUB_SYNC_API_URL" not in result.output
    assert "service_url" not in result.output


def test_build_prints_the_causes_and_the_error_output_without_terminal_controls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The output of the build and of `uv` passes through the same escaping as the other commands."""

    def refuse(*_: object, **__: object) -> None:
        message = "refused"
        raise build_module.AdapterBuildError(
            message,
            code="adapter-library-version",
            findings=(LibraryFinding("adapter-library-version", "lib \x1b[31mred\x07"),),
            detail="first \x1b]0;title\x07line\nsecond line",
        )

    monkeypatch.setattr(build_module, "build_adapter_file", refuse)

    result = _invoke("adapters", "build", str(tmp_path))

    assert result.exit_code == 1
    assert "\x1b" not in result.stderr
    assert "\x07" not in result.stderr
    lines = result.stderr.splitlines()
    assert lines[0].startswith("adapter-library-version: lib ")
    assert lines[1].startswith("first ")
    assert lines[2] == "second line"


def test_build_prints_the_path_and_the_sha256_without_terminal_controls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The build imports nothing, so the command prints no load check (FR-046): the path and the checksum only."""
    built = build_module.BuiltAdapterFile(
        path=tmp_path / "a\x1b[2Jb.adapter.zip",
        sha256="ab" * 32,
        name="netbox",
        version="1.0.0",
        python_tag="py3",
        platform="any",
    )
    monkeypatch.setattr(build_module, "build_adapter_file", lambda *_, **__: built)

    result = _invoke("adapters", "build", str(tmp_path))

    assert result.exit_code == 0, result.output
    assert "\x1b" not in result.stdout
    lines = result.stdout.splitlines()
    assert lines[0].startswith("file: ")
    assert lines[1:] == [f"sha256: {'ab' * 32}"]
    assert "load check" not in result.output


def test_build_passes_the_target_and_the_indexes_to_the_one_build_code(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`--index` defaults to the public index; each `--additional-index` is passed in its order (FR-045, FR-082)."""
    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def record(*arguments: object, **keywords: object) -> build_module.BuiltAdapterFile:
        calls.append((arguments, keywords))
        return build_module.BuiltAdapterFile(
            path=tmp_path / "out" / "x.adapter.zip",
            sha256="cd" * 32,
            name="x",
            version="1.0.0",
            python_tag="py3",
            platform="any",
        )

    monkeypatch.setattr(build_module, "build_adapter_file", record)

    default = _invoke("adapters", "build", str(tmp_path))
    named = _invoke(
        "adapters",
        "build",
        str(tmp_path),
        "--output",
        str(tmp_path / "out"),
        "--platform",
        "linux_x86_64",
        "--python-tag",
        "cp313",
        "--index",
        "https://mirror.example/simple/",
        "--additional-index",
        "https://first.example/simple/",
        "--additional-index",
        "https://second.example/simple/",
    )

    assert (default.exit_code, named.exit_code) == (0, 0)
    assert calls[0][1] == {
        "platform": None,
        "python_tag": None,
        "index": build_module.PUBLIC_PACKAGE_INDEX,
        "additional_indexes": (),
    }
    assert calls[1][0] == (tmp_path.resolve(), tmp_path / "out")
    assert calls[1][1] == {
        "platform": "linux_x86_64",
        "python_tag": "cp313",
        "index": "https://mirror.example/simple/",
        "additional_indexes": ("https://first.example/simple/", "https://second.example/simple/"),
    }
