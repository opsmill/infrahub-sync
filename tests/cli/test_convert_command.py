"""Typer coverage for ``infrahub-sync configs convert`` (spec FR-001 to FR-005, FR-021)."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import httpx
import pytest
import yaml
from typer.testing import CliRunner

from infrahub_sync import cli
from infrahub_sync.adapter_files.libraries import PURE_PLATFORM, PURE_PYTHON_TAG
from infrahub_sync.cli import app
from infrahub_sync.configuration import conversion_live_schema
from infrahub_sync.configuration.conversion import V2_NON_CREDENTIAL_VARIABLES

if TYPE_CHECKING:
    from infrahub_sync.configuration.conversion import ConversionResult
    from tests.cli.conftest import FakeSyncAPI

ROOT = Path(__file__).resolve().parents[2]
NETBOX_EXAMPLE = ROOT / "tests/data/v2_examples/netbox_to_infrahub/config.yml"
ADAPTER_PROJECTS = ROOT / "tests" / "fixtures" / "maintained_adapters"
API_URL = "http://127.0.0.1:8001"
API_TOKEN = "ifs_convert_test_token"  # noqa: S105 - a test token, never a real one.
LIST_ROUTE = "GET /adapters"
RUNNER = CliRunner()

# The NetBox declaration left the Sync package (spec 031, T063): every test here reads it from the
# fake Sync API or from an adapter file, never from the Sync package.
pytestmark = pytest.mark.registered_declarations_only


def _project_document(name: str, /, **changes: object) -> dict[str, Any]:
    """The declaration of the maintained adapter ``<name>``, as an installed version holds it."""
    document = json.loads((ADAPTER_PROJECTS / name / "infrahub-sync-adapter.json").read_text(encoding="utf-8"))
    document.setdefault("python_tag", PURE_PYTHON_TAG)
    document.setdefault("platform", PURE_PLATFORM)
    document.update(changes)
    return document


def _netbox_document(**changes: object) -> dict[str, Any]:
    """The declaration of the NetBox adapter project, as an adapter file holds it."""
    return _project_document("netbox", **changes)


def _adapter_version(name: str = "netbox", version: str = "1.0.0", *, supported: bool = True) -> dict[str, Any]:
    """Return one adapter of the list of the Sync API, whose active version is ``version``."""
    return {
        "name": name,
        "active": {
            "version": version,
            "sha256": "ab" * 32,
            "origin": "api",
            "origin_text": "installed through the Sync API",
            "source": {"kind": "adapter-source", "adapter_source": "acme", "reference": f"v{version}"},
            "supports_this_sync_version": supported,
            "activated_by": "Sync (start)",
            "activated_at": "2026-11-24T10:00:00+00:00",
        },
        "kept_versions": [version],
        "configurations": 0,
    }


def _version_detail(name: str, version: str, declaration: dict[str, Any]) -> dict[str, Any]:
    """Return the answer of the version route for the active version of an adapter."""
    return {
        "name": name,
        "version": version,
        "state": "registered",
        "kept": True,
        "active": True,
        "origin": "api",
        "sha256": "ab" * 32,
        "size_bytes": 1234,
        "python_tag": PURE_PYTHON_TAG,
        "platform": PURE_PLATFORM,
        "sync_versions": ">=3.0.0a1,<4",
        "supports_this_sync_version": True,
        "registered_by": "Sync (start)",
        "registered_at": "2026-11-24T10:00:00+00:00",
        "declaration": declaration,
    }


def _register_versions(api: FakeSyncAPI, *adapters: dict[str, Any]) -> None:
    """Answer the list of adapters, and the version route of the active version of each one.

    The detail of a version carries the declaration of its adapter project, or the NetBox declaration
    renamed for an adapter with no project.
    """
    api.answers[LIST_ROUTE] = httpx.Response(200, json={"items": list(adapters), "next_cursor": None})
    for item in adapters:
        name, version = item["name"], item["active"]["version"]
        declaration = (
            _project_document(name, version=version)
            if (ADAPTER_PROJECTS / name).is_dir()
            else _netbox_document(name=name, version=version)
        )
        detail = _version_detail(name, version, declaration)
        api.answers[f"GET /adapters/{name}/versions/{version}"] = httpx.Response(200, json=detail)


def _no_client(*_: object, **__: object) -> None:
    msg = "configs convert must not build a Sync API client"
    raise AssertionError(msg)


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every test without v2 variables or Sync API settings, and without a terminal."""
    for name in (*V2_NON_CREDENTIAL_VARIABLES, "INFRAHUB_SYNC_API_URL", "INFRAHUB_SYNC_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(cli, "_stdin_is_terminal", lambda: False)


@pytest.fixture(autouse=True)
def _registered_netbox(_clean_environment: None, sync_api: FakeSyncAPI, monkeypatch: pytest.MonkeyPatch) -> FakeSyncAPI:
    """Give every test a Sync API that has registered NetBox ``1.0.0``, which supports its version."""
    monkeypatch.setenv("INFRAHUB_SYNC_API_URL", API_URL)
    monkeypatch.setenv("INFRAHUB_SYNC_API_TOKEN", API_TOKEN)
    _register_versions(sync_api, _adapter_version())
    return sync_api


@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    target = tmp_path / "config.yml"
    shutil.copyfile(NETBOX_EXAMPLE, target)
    return target


def _convert(*args: str, stdin: str | None = None) -> tuple[int, str, str]:
    result = RUNNER.invoke(app, ["configs", "convert", *args], input=stdin)
    return result.exit_code, result.stdout, result.stderr


def _terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_stdin_is_terminal", lambda: True)


def test_yes_writes_the_configuration_next_to_the_input_after_the_report(config_file: Path) -> None:
    code, stdout, stderr = _convert(str(config_file), "--yes")

    assert code == 0, stderr
    sync_configuration = config_file.parent / "sync-configuration.yml"
    written = yaml.safe_load(sync_configuration.read_text(encoding="utf-8"))
    assert written["format_version"] == 1
    assert written["configuration"]["name"] == "from-netbox"
    assert "credentials" not in written
    assert written["configuration"]["source"]["credential"] == "netbox-token"
    assert written["configuration"]["destination"]["credential"] == "infrahub-token"
    assert "token" not in written["configuration"]["source"]["settings"]
    assert "token" not in written["configuration"]["destination"]["settings"]
    assert "INFRAHUB_SYNC_CREDENTIAL_" not in stdout
    assert ".env" not in stdout
    assert stdout.startswith('Converting config.yml (v1 or v2 configuration "from-netbox")')
    sections = ["Credentials (", "Settings taken from", "Notes:", "Next steps:"]
    positions = [stdout.index(section) for section in sections]
    assert positions == sorted(positions)
    assert "  1. infrahub-sync credentials create netbox-token" in stdout
    assert "  2. infrahub-sync credentials create infrahub-token" in stdout
    assert f"  3. infrahub-sync configs register {sync_configuration}" in stdout
    assert set(config_file.parent.iterdir()) == {config_file, sync_configuration}


def test_report_is_printed_before_the_question_and_nothing_is_written_before_it(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _terminal(monkeypatch)
    sync_configuration = config_file.parent / "sync-configuration.yml"

    def _confirm(text: str, **_: object) -> bool:
        assert not sync_configuration.exists()
        assert text == f"Write {sync_configuration}?"
        return True

    monkeypatch.setattr(cli.typer, "confirm", _confirm)
    code, stdout, stderr = _convert(str(config_file))

    assert code == 0, stderr
    assert "Credentials (create each stored credential before you register the sync configuration):" in stdout
    assert "netbox-token (token)" in stdout
    assert "infrahub-token (token)" in stdout
    assert sync_configuration.exists()


def test_answer_y_at_a_terminal_writes(config_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _terminal(monkeypatch)
    sync_configuration = config_file.parent / "sync-configuration.yml"

    code, stdout, stderr = _convert(str(config_file), stdin="y\n")

    assert code == 0, stderr
    assert f"Write {sync_configuration}? [y/N]" in stdout
    assert sync_configuration.exists()
    assert "Next steps:" in stdout


@pytest.mark.parametrize("answer", ["n\n", "\n"], ids=["n", "empty"])
def test_answer_n_or_empty_writes_nothing_and_exits_0(
    config_file: Path, monkeypatch: pytest.MonkeyPatch, answer: str
) -> None:
    _terminal(monkeypatch)

    code, stdout, _ = _convert(str(config_file), stdin=answer)

    assert code == 0
    assert "nothing written" in stdout
    assert "Next steps:" not in stdout
    assert not (config_file.parent / "sync-configuration.yml").exists()


def test_no_terminal_and_no_yes_writes_nothing_and_exits_1(config_file: Path) -> None:
    code, stdout, stderr = _convert(str(config_file))

    assert code == 1
    assert "Credentials (" in stdout
    assert "nothing written; run again with --yes" in stdout + stderr
    assert not (config_file.parent / "sync-configuration.yml").exists()


def test_existing_output_without_force_exits_1_before_the_report(config_file: Path) -> None:
    sync_configuration = config_file.parent / "sync-configuration.yml"
    sync_configuration.write_text("kept\n", encoding="utf-8")

    code, stdout, stderr = _convert(str(config_file), "--yes")

    assert code == 1
    assert f"{sync_configuration} exists; pass --force to replace it" in stderr
    assert "Credentials (" not in stdout
    assert sync_configuration.read_text(encoding="utf-8") == "kept\n"


def test_force_replaces_an_existing_output(config_file: Path) -> None:
    sync_configuration = config_file.parent / "sync-configuration.yml"
    sync_configuration.write_text("kept\n", encoding="utf-8")

    code, _, stderr = _convert(str(config_file), "--yes", "--force")

    assert code == 0, stderr
    assert yaml.safe_load(sync_configuration.read_text(encoding="utf-8"))["format_version"] == 1
    assert sorted(path.name for path in config_file.parent.iterdir()) == ["config.yml", "sync-configuration.yml"]


def test_output_sets_the_path(config_file: Path, tmp_path: Path) -> None:
    target = tmp_path / "out" / "netbox.yml"
    target.parent.mkdir()

    code, stdout, stderr = _convert(str(config_file), "--output", str(target), "--yes")

    assert code == 0, stderr
    assert yaml.safe_load(target.read_text(encoding="utf-8"))["format_version"] == 1
    assert not (config_file.parent / "sync-configuration.yml").exists()
    assert f"infrahub-sync configs register {target}" in stdout


@pytest.mark.parametrize("spelling", ["same", "through-a-dot-directory"])
def test_output_that_is_the_input_file_exits_1_even_with_force(config_file: Path, spelling: str) -> None:
    original = config_file.read_text(encoding="utf-8")
    output = config_file if spelling == "same" else config_file.parent / "." / config_file.name

    code, stdout, stderr = _convert(str(config_file), "--output", str(output), "--yes", "--force")

    assert code == 1
    assert f"--output {output} is the input file {config_file}" in stderr
    assert "Credentials (" not in stdout
    assert config_file.read_text(encoding="utf-8") == original
    assert sorted(path.name for path in config_file.parent.iterdir()) == ["config.yml"]


def test_output_created_while_the_question_waits_is_not_replaced(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _terminal(monkeypatch)
    sync_configuration = config_file.parent / "sync-configuration.yml"

    def _confirm(*_: object, **__: object) -> bool:
        sync_configuration.write_text("written meanwhile\n", encoding="utf-8")
        return True

    monkeypatch.setattr(cli.typer, "confirm", _confirm)
    code, _, stderr = _convert(str(config_file))

    assert code == 1
    assert f"{sync_configuration} exists; pass --force to replace it" in stderr
    assert sync_configuration.read_text(encoding="utf-8") == "written meanwhile\n"
    assert sorted(path.name for path in config_file.parent.iterdir()) == ["config.yml", "sync-configuration.yml"]


def test_write_failure_names_the_target_and_the_system_error(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _refuse(*_: object, **__: object) -> None:
        raise PermissionError(13, "Permission denied", "/a/path/that/is/not/printed")

    monkeypatch.setattr(cli.tempfile, "NamedTemporaryFile", _refuse)
    code, _, stderr = _convert(str(config_file), "--yes")

    sync_configuration = config_file.parent / "sync-configuration.yml"
    assert code == 1
    assert f"error: cannot write {sync_configuration}: Permission denied" in stderr
    assert "/a/path/that/is/not/printed" not in stderr
    assert not sync_configuration.exists()


def test_file_system_without_hard_links_still_writes_the_configuration(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _no_hard_links(*_: object) -> None:
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(cli.os, "link", _no_hard_links)
    code, _, stderr = _convert(str(config_file), "--yes")

    sync_configuration = config_file.parent / "sync-configuration.yml"
    assert code == 0, stderr
    assert yaml.safe_load(sync_configuration.read_text(encoding="utf-8"))["format_version"] == 1
    assert sorted(path.name for path in config_file.parent.iterdir()) == ["config.yml", "sync-configuration.yml"]


def test_yaml_anchors_in_the_input_are_written_out_in_full(tmp_path: Path) -> None:
    config = tmp_path / "config.yml"
    config.write_text(
        "name: from-netbox\n"
        "source: {name: netbox, settings: {url: 'https://netbox.example.com'}}\n"
        "destination: {name: infrahub, settings: {url: 'https://infrahub.example.com'}}\n"
        "schema_mapping:\n"
        "  - {name: BuiltinTag, mapping: extras.tags, identifiers: [name], fields: &fields [{name: name, mapping: name}]}\n"
        "  - {name: LocationSite, mapping: dcim.sites, identifiers: [name], fields: *fields}\n",
        encoding="utf-8",
    )

    code, _, stderr = _convert(str(config), "--yes")

    assert code == 0, stderr
    text = (tmp_path / "sync-configuration.yml").read_text(encoding="utf-8")
    assert "&id" not in text
    assert "*id" not in text


def test_default_output_that_is_the_input_file_names_the_option(tmp_path: Path) -> None:
    config = tmp_path / "sync-configuration.yml"
    shutil.copyfile(NETBOX_EXAMPLE, config)

    code, _, stderr = _convert(str(config), "--yes")

    assert code == 1
    assert f"error: the default output {config} is the input file; pass --output with another path" in stderr


def test_output_in_a_missing_directory_exits_2(config_file: Path, tmp_path: Path) -> None:
    code, _, stderr = _convert(str(config_file), "--output", str(tmp_path / "missing" / "p.yml"), "--yes")

    assert code == 2
    assert "error:" in stderr


def test_unreadable_file_exits_2(tmp_path: Path) -> None:
    code, _, stderr = _convert(str(tmp_path / "absent.yml"), "--yes")

    assert code == 2
    assert "error: cannot read" in stderr
    assert not (tmp_path / "sync-configuration.yml").exists()


def test_invalid_yaml_reports_only_line_and_column(tmp_path: Path) -> None:
    source = tmp_path / "config.yml"
    source.write_text("name: x\nsource:\n  token: canary-secret-value: [\n", encoding="utf-8")

    code, stdout, stderr = _convert(str(source), "--yes")

    assert code == 2
    assert "error: config.yml is not valid YAML at line 3, column" in stderr
    assert "canary-secret-value" not in stdout + stderr
    assert not (tmp_path / "sync-configuration.yml").exists()


def test_v3_configuration_input_exits_2(tmp_path: Path) -> None:
    source = tmp_path / "config.yml"
    source.write_text(yaml.safe_dump({"format_version": 1, "configuration": {}}), encoding="utf-8")

    code, _, stderr = _convert(str(source), "--yes")

    assert code == 2
    assert "format_version: the file is already a V3 sync configuration" in stderr
    assert not (tmp_path / "sync-configuration.yml").exists()


@pytest.mark.parametrize(
    "content",
    ["just text\n", "- a\n- b\n", "name: x\nsource: {}\n", ""],
    ids=["scalar", "list", "no-source-name", "empty"],
)
def test_input_that_is_not_a_v2_mapping_exits_2(tmp_path: Path, content: str) -> None:
    source = tmp_path / "config.yml"
    source.write_text(content, encoding="utf-8")

    code, _, stderr = _convert(str(source), "--yes")

    assert code == 2
    assert "error: config.yml cannot be converted" in stderr
    assert not (tmp_path / "sync-configuration.yml").exists()


# --- where the declaration of the source adapter comes from (spec 031, research R18) -------


def test_declaration_is_read_from_the_active_version(config_file: Path, sync_api: FakeSyncAPI) -> None:
    _register_versions(sync_api, _adapter_version(version="1.10.0"), _adapter_version(name="other", version="9.0.0"))

    code, _, stderr = _convert(str(config_file), "--yes")

    assert code == 0, stderr
    assert sync_api.routes == [LIST_ROUTE, "GET /adapters/netbox/versions/1.10.0"]
    assert sync_api.bearers == [f"Bearer {API_TOKEN}"] * 2
    written = yaml.safe_load((config_file.parent / "sync-configuration.yml").read_text(encoding="utf-8"))
    assert written["configuration"]["source"]["credential"] == "netbox-token"


def test_declaration_of_the_active_version_decides_the_accepted_settings(
    config_file: Path, sync_api: FakeSyncAPI
) -> None:
    item = _adapter_version()
    _register_versions(sync_api, item)
    detail = _version_detail("netbox", "1.0.0", _netbox_document(allowed_settings=["token", "url"]))
    sync_api.answers["GET /adapters/netbox/versions/1.0.0"] = httpx.Response(200, json=detail)
    data = yaml.safe_load(config_file.read_text(encoding="utf-8"))
    data["source"]["settings"]["verify_ssl"] = False
    config_file.write_text(yaml.safe_dump(data), encoding="utf-8")

    code, _, stderr = _convert(str(config_file), "--yes")

    assert code == 1
    assert "the netbox adapter does not accept this setting" in stderr


def test_an_active_version_that_does_not_support_the_sync_api_is_refused_without_the_sync_configuration(
    config_file: Path, sync_api: FakeSyncAPI
) -> None:
    _register_versions(sync_api, _adapter_version(version="2.0.0", supported=False))

    code, _, stderr = _convert(str(config_file), "--yes")

    assert code == 1
    assert stderr.splitlines() == [
        "error: the active version of the netbox adapter does not support the version of the Sync API "
        "(active: 2.0.0); an Adapter Manager installs a version that supports it"
    ]
    assert sync_api.routes == [LIST_ROUTE]
    assert not (config_file.parent / "sync-configuration.yml").exists()


def test_adapter_the_sync_api_has_not_registered_is_refused_without_infp_654(
    config_file: Path, sync_api: FakeSyncAPI
) -> None:
    _register_versions(sync_api, _adapter_version(name="other", version="1.0.0"))

    code, _, stderr = _convert(str(config_file), "--yes")

    assert code == 1
    assert "netbox is not a registered adapter; the known adapters are " in stderr
    assert "other" in stderr
    assert "INFP-654" not in stderr
    assert not (config_file.parent / "sync-configuration.yml").exists()


def test_without_a_sync_api_address_the_error_names_both_sources(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("INFRAHUB_SYNC_API_URL")

    code, _, stderr = _convert(str(config_file), "--yes")

    assert code == 2
    lines = stderr.splitlines()
    assert lines[:2] == ["error: client-input", "argument: service_url"]
    assert any("INFRAHUB_SYNC_API_URL" in line and "--api-url" in line for line in lines)
    assert lines[-1] == "hint: configs convert reads the declaration of the netbox adapter from the Sync API"
    assert not (config_file.parent / "sync-configuration.yml").exists()


def test_a_sync_api_that_refuses_the_request_names_the_sync_api(config_file: Path, sync_api: FakeSyncAPI) -> None:
    sync_api.answers[LIST_ROUTE] = sync_api.error(401, "unauthenticated")

    code, _, stderr = _convert(str(config_file), "--yes")

    assert code == 1
    assert stderr.splitlines()[-1] == (
        "hint: configs convert reads the declaration of the netbox adapter from the Sync API"
    )
    assert API_TOKEN not in stderr


def test_a_sync_api_that_cannot_be_reached_names_the_sync_api(
    config_file: Path, sync_api: FakeSyncAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = type(sync_api).__call__

    def _unreachable(api: FakeSyncAPI, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/version"):
            return answer(api, request)
        refused = "connection refused"
        raise httpx.ConnectError(refused, request=request)

    monkeypatch.setattr(type(sync_api), "__call__", _unreachable)

    code, _, stderr = _convert(str(config_file), "--yes")

    assert code == 1
    assert "reads the declaration of the netbox adapter from the Sync API" in stderr.splitlines()[-1]
    assert "--adapter-file" not in stderr


def test_the_adapter_file_option_is_removed(config_file: Path, tmp_path: Path, sync_api: FakeSyncAPI) -> None:
    """T220, T222: adapter files no longer exist, so convert reads the declaration from the Sync API only."""
    code, _, stderr = _convert(str(config_file), "--adapter-file", str(tmp_path / "netbox.adapter.zip"), "--yes")

    assert code == 2
    assert "No such option: --adapter-file" in _ANSI.sub("", stderr)
    assert sync_api.routes == []
    assert not (config_file.parent / "sync-configuration.yml").exists()


def test_infrahub_source_needs_neither_the_sync_api_nor_a_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INFRAHUB_SYNC_API_URL")
    monkeypatch.setattr(cli, "SyncClient", _no_client)
    source = tmp_path / "config.yml"
    source.write_text(
        yaml.safe_dump(
            {
                "name": "infrahub-to-infrahub",
                "source": {"name": "infrahub", "settings": {"url": "https://source.example.com"}},
                "destination": {"name": "infrahub", "settings": {"url": "https://infrahub.example.com"}},
                "schema_mapping": [],
            }
        ),
        encoding="utf-8",
    )

    code, _, stderr = _convert(str(source), "--yes")

    assert "Sync API" not in stderr
    assert "client-input" not in stderr
    assert code == 0, stderr


def test_visible_v2_address_variable_is_reported_and_written(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NETBOX_ADDRESS", "https://netbox.example.com")

    code, stdout, stderr = _convert(str(config_file), "--yes")

    assert code == 0, stderr
    assert "from NETBOX_ADDRESS (config.yml had https://demo.netbox.dev)" in stdout
    assert "v2 variables visible here: NETBOX_ADDRESS" in stdout
    written = yaml.safe_load((config_file.parent / "sync-configuration.yml").read_text(encoding="utf-8"))
    assert written["configuration"]["source"]["settings"]["url"] == "https://netbox.example.com"


def test_source_url_flag_overrides_the_file(config_file: Path) -> None:
    code, stdout, stderr = _convert(str(config_file), "--yes", "--source-url", "https://nb.internal")

    assert code == 0, stderr
    assert "from --source-url" in stdout
    written = yaml.safe_load((config_file.parent / "sync-configuration.yml").read_text(encoding="utf-8"))
    assert written["configuration"]["source"]["settings"]["url"] == "https://nb.internal"


def test_no_visible_v2_variable_is_reported(config_file: Path) -> None:
    code, stdout, stderr = _convert(str(config_file), "--yes")

    assert code == 0, stderr
    assert (
        "  no v2 variable (NETBOX_ADDRESS, NETBOX_URL, INFRAHUB_ADDRESS, INFRAHUB_URL) is set here; "
        "values come from config.yml or the flags"
    ) in stdout.splitlines()


# --- T021: refusals go to standard error, nothing is written, exit 1 (FR-015) -----------

_CANARY = "canary-refused-credential-value"


def test_refusal_prints_every_reason_to_stderr_in_the_contract_layout(tmp_path: Path, sync_api: FakeSyncAPI) -> None:
    # The active Peering Manager version holds the declaration of the project, which states the role
    # source only: the destination is refused for its role (spec 036, FR-021).
    _register_versions(sync_api, _adapter_version(), _adapter_version(name="peeringmanager", version="1.0.0"))
    source = tmp_path / "config.yml"
    source.write_text(
        yaml.safe_dump(
            {
                "name": "refused",
                "source": {
                    "name": "netbox",
                    "adapter": "./custom_adapter.py:MockdbAdapter",
                    "settings": {"url": "https://netbox.example.com", "token": _CANARY},
                },
                "destination": {
                    "name": "peeringmanager",
                    "settings": {"url": "https://peering.example.com", "token": _CANARY},
                },
            }
        ),
        encoding="utf-8",
    )

    code, stdout, stderr = _convert(str(source), "--yes")

    assert code == 1
    assert not stdout
    assert stderr.splitlines() == [
        "error: config.yml cannot be converted (2 reasons)",
        "  source.adapter          ./custom_adapter.py:MockdbAdapter   "
        "an adapter value other than the v2 module of the named adapter is not supported; install the adapter from Git as an adapter version",
        "  destination.name        peeringmanager                      "
        "the peeringmanager adapter does not declare the role destination",
    ]
    assert _CANARY not in stderr
    assert sorted(path.name for path in tmp_path.iterdir()) == ["config.yml"]


def test_a_destination_that_no_adapter_has_is_refused_as_not_registered(tmp_path: Path) -> None:
    """A destination with no active version in the Sync API is not a registered adapter, as a source is."""
    source = tmp_path / "config.yml"
    source.write_text(
        yaml.safe_dump(
            {
                "name": "refused",
                "source": {"name": "netbox", "settings": {"url": "https://netbox.example.com"}},
                "destination": {"name": "mockdb", "settings": {}},
            }
        ),
        encoding="utf-8",
    )

    code, stdout, stderr = _convert(str(source), "--yes")

    assert code == 1
    assert not stdout
    assert "mockdb is not a registered adapter; the known adapters are " in stderr
    assert "does not declare the role destination" not in stderr


# --- a destination adapter other than Infrahub (spec 036, FR-021) ---------------------------

PEERING_MANAGER_EXAMPLE = ROOT / "tests/data/v2_examples/infrahub_to_peering-manager/config.yml"
DESTINATION_DECLARATION = ROOT / "tests/fixtures/declarations/peeringmanager-destination.json"


def _register_peeringmanager_destination(api: FakeSyncAPI, *adapters: dict[str, Any]) -> None:
    """Answer for ``adapters`` and an active Peering Manager ``2.0.0`` that declares the role destination."""
    _register_versions(api, *adapters, _adapter_version(name="peeringmanager", version="2.0.0"))
    declaration = json.loads(DESTINATION_DECLARATION.read_text(encoding="utf-8"))
    declaration.update(python_tag=PURE_PYTHON_TAG, platform=PURE_PLATFORM)
    detail = _version_detail("peeringmanager", "2.0.0", declaration)
    api.answers["GET /adapters/peeringmanager/versions/2.0.0"] = httpx.Response(200, json=detail)


def _no_schema_read(*_: object, **__: object) -> None:
    msg = "configs convert reads no schema of a destination other than Infrahub"
    raise AssertionError(msg)


def test_a_peering_manager_destination_converts_without_a_schema_read(
    tmp_path: Path, sync_api: FakeSyncAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The source is Infrahub, so only the destination declaration comes from the Sync API."""
    monkeypatch.setattr(conversion_live_schema, "with_live_schema", _no_schema_read)
    _register_peeringmanager_destination(sync_api)
    source = tmp_path / "config.yml"
    shutil.copyfile(PEERING_MANAGER_EXAMPLE, source)

    code, stdout, stderr = _convert(str(source), "--live-schema", "--yes")

    assert code == 0, stderr
    assert sync_api.routes == [LIST_ROUTE, "GET /adapters/peeringmanager/versions/2.0.0"]
    assert "--live-schema reads only the schema of an Infrahub destination" in stdout
    written = yaml.safe_load((tmp_path / "sync-configuration.yml").read_text(encoding="utf-8"))
    assert written["configuration"]["destination"]["name"] == "peeringmanager"
    assert written["configuration"]["destination"]["credential"] == "peeringmanager-token"


def test_a_netbox_source_and_a_peering_manager_destination_read_both_declarations(
    tmp_path: Path, sync_api: FakeSyncAPI
) -> None:
    _register_peeringmanager_destination(sync_api, _adapter_version())
    source = tmp_path / "config.yml"
    data = yaml.safe_load(NETBOX_EXAMPLE.read_text(encoding="utf-8"))
    data["destination"] = {"name": "peeringmanager", "settings": {"url": "https://peering.example.com"}}
    data["schema_mapping"] = []
    source.write_text(yaml.safe_dump(data), encoding="utf-8")

    code, _, stderr = _convert(str(source), "--yes")

    assert code == 0, stderr
    assert sync_api.routes == [
        LIST_ROUTE,
        "GET /adapters/netbox/versions/1.0.0",
        "GET /adapters/peeringmanager/versions/2.0.0",
    ]


def test_a_refused_request_for_two_declarations_names_both_adapters(tmp_path: Path, sync_api: FakeSyncAPI) -> None:
    sync_api.answers[LIST_ROUTE] = sync_api.error(401, "unauthenticated")
    source = tmp_path / "config.yml"
    data = yaml.safe_load(NETBOX_EXAMPLE.read_text(encoding="utf-8"))
    data["destination"] = {"name": "peeringmanager", "settings": {"url": "https://peering.example.com"}}
    source.write_text(yaml.safe_dump(data), encoding="utf-8")

    code, _, stderr = _convert(str(source), "--yes")

    assert code == 1
    assert stderr.splitlines()[-1] == (
        "hint: configs convert reads the declarations of the netbox and peeringmanager adapters from the Sync API"
    )


def test_an_infrahub_destination_still_gets_the_live_schema_fill(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    filled: list[str] = []

    def _fill(result: ConversionResult, **_declarations: object) -> ConversionResult:
        assert result.sync_configuration is not None
        filled.append(result.sync_configuration["configuration"]["destination"]["name"])
        return result

    monkeypatch.setattr(conversion_live_schema, "with_live_schema", _fill)

    code, stdout, stderr = _convert(str(config_file), "--live-schema", "--yes")

    assert code == 0, stderr
    assert filled == ["infrahub"]
    assert "--live-schema reads only" not in stdout


def test_refusal_without_a_printable_value_has_an_empty_value_column(tmp_path: Path) -> None:
    source = tmp_path / "config.yml"
    source.write_text(
        yaml.safe_dump(
            {
                "name": "refused",
                "source": {"name": "netbox", "settings": {"url": f"https://user:{_CANARY}@netbox.example.com"}},
                "destination": {"name": "infrahub", "settings": {"url": "https://infrahub.example.com"}},
            }
        ),
        encoding="utf-8",
    )

    code, _, stderr = _convert(str(source), "--yes")

    assert code == 1
    assert stderr.splitlines()[1] == (
        f"  {'source.settings.url':<23} {'':<35} "
        "the address from config.yml holds a user name or password; remove it from the address and pass it as a credential"
    )
    assert _CANARY not in stderr
    assert not (tmp_path / "sync-configuration.yml").exists()


# --- the stored credentials to create (spec 027, User Story 3) ----------------------------

_LITERAL = "canary-literal-credential-value-5d1e"
_LITERAL_DIGEST = hashlib.sha256(_LITERAL.encode()).hexdigest()
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _holds_literal(text: str) -> bool:
    """Whether a text holds the literal credential value; the value never reaches an assertion message."""
    size = len(_LITERAL)
    return any(
        hashlib.sha256(text[start : start + size].encode()).hexdigest() == _LITERAL_DIGEST
        for start in range(max(len(text) - size + 1, 0))
    )


@pytest.fixture
def account_config_file(tmp_path: Path, sync_api: FakeSyncAPI) -> Path:
    """A v2 file whose source takes a username and a password, and whose destination takes a token.

    The password and the token are literal values in the file, as some v2 files hold them. The ACI
    adapter left the Sync package (spec 031, T068), so the Sync API registers it with the declaration
    of its project.
    """
    _register_versions(sync_api, _adapter_version(), _adapter_version(name="aci"))
    target = tmp_path / "config.yml"
    target.write_text(
        yaml.safe_dump(
            {
                "name": "from-cisco-aci",
                "source": {
                    "name": "aci",
                    "settings": {
                        "url": "https://apic.example.com",
                        "username": "${CISCO_APIC_USERNAME}",
                        "password": _LITERAL,
                    },
                },
                "destination": {
                    "name": "infrahub",
                    "settings": {"url": "https://infrahub.example.com", "token": _LITERAL},
                },
                "schema_mapping": [],
            }
        ),
        encoding="utf-8",
    )
    return target


def test_report_lists_each_credential_with_its_fields_and_its_command(account_config_file: Path) -> None:
    code, stdout, stderr = _convert(str(account_config_file), "--yes")

    assert code == 0, stderr
    lines = stdout.splitlines()
    assert (
        f"  {'source.credential':<28} aci-account (username, password): "
        "infrahub-sync credentials create aci-account --username <username>"
    ) in lines
    assert (
        f"  {'destination.credential':<28} infrahub-token (token): infrahub-sync credentials create infrahub-token"
    ) in lines
    assert (
        f"  {'source.settings.username':<28} ${{CISCO_APIC_USERNAME}} in config.yml -> field username of aci-account"
        in lines
    )
    assert f"  {'source.settings.password':<28} a literal value in config.yml -> field password of aci-account" in lines
    assert (
        f"  {'destination.settings.token':<28} a literal value in config.yml -> field token of infrahub-token" in lines
    )
    steps = lines[lines.index("Next steps:") + 1 :]
    assert steps == [
        "  1. infrahub-sync credentials create infrahub-token",
        "  2. infrahub-sync credentials create aci-account --username <username>",
        f"  3. infrahub-sync configs register {account_config_file.parent / 'sync-configuration.yml'}",
    ]


def test_report_and_configuration_never_hold_a_literal_credential_value(account_config_file: Path) -> None:
    code, stdout, stderr = _convert(str(account_config_file), "--yes")

    assert code == 0
    sync_configuration = (account_config_file.parent / "sync-configuration.yml").read_text(encoding="utf-8")
    assert not _holds_literal(stdout)
    assert not _holds_literal(stderr)
    assert not _holds_literal(sync_configuration)
    written = yaml.safe_load(sync_configuration)["configuration"]
    assert written["source"]["credential"] == "aci-account"
    assert not {"username", "password"} & set(written["source"]["settings"])
    assert "token" not in written["destination"]["settings"]
    assert (
        "  warning: config.yml still holds a literal value for source.settings.password; remove it once V3 works"
        in (stdout.splitlines())
    )


def test_help_describes_the_stored_credentials_of_the_report() -> None:
    result = RUNNER.invoke(app, ["configs", "convert", "--help"], terminal_width=200)

    text = " ".join(_ANSI.sub("", result.output).split())
    assert result.exit_code == 0
    assert "each stored credential to create" in text
    assert "infrahub-sync credentials create" in text
    assert "environment variable the Sync worker reads" not in text
    assert "Compose" not in text


def _refused_registration(*credentials: dict[str, Any], reason: str = "credential-not-found") -> httpx.Response:
    """Return the answer of the Sync API to a registration that names stored credentials it cannot use."""
    error: dict[str, Any] = {
        "code": "configs-validation",
        "message": "the configuration service refused the request",
        "status": 422,
        "family": "validation",
        "reason": reason,
        "details": {"credentials": list(credentials)},
    }
    return httpx.Response(422, json={"error": error})


def _register(sync_configuration: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[int, str, str]:
    monkeypatch.setenv("INFRAHUB_SYNC_API_URL", "http://127.0.0.1:8001")
    monkeypatch.setenv("INFRAHUB_SYNC_API_TOKEN", "ifs_convert_test_token")
    result = RUNNER.invoke(app, ["configs", "register", str(sync_configuration)])
    return result.exit_code, result.stdout, result.stderr


def test_registration_before_the_credentials_exist_names_each_missing_credential_and_its_fields(
    account_config_file: Path, sync_api: FakeSyncAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, _, stderr = _convert(str(account_config_file), "--yes")
    assert code == 0, stderr
    sync_configuration = account_config_file.parent / "sync-configuration.yml"
    sync_api.answers["POST /configs"] = _refused_registration(
        {"block": "source", "name": "aci-account", "code": "credential-not-found", "fields": ["password", "username"]},
        {"block": "destination", "name": "infrahub-token", "code": "credential-not-found", "fields": ["token"]},
    )

    code, _, stderr = _register(sync_configuration, monkeypatch)

    assert code == 1
    sent = cast("dict[str, Any]", sync_api.body())["configuration"]["configuration"]
    assert sent["source"]["credential"] == "aci-account"
    assert sent["destination"]["credential"] == "infrahub-token"
    lines = stderr.splitlines()
    assert "reason: credential-not-found" in lines
    assert (
        "credential: source names aci-account, which does not exist; it needs username, password; "
        "a Credential Manager creates it with: infrahub-sync credentials create aci-account --username <username>"
    ) in lines
    assert (
        "credential: destination names infrahub-token, which does not exist; it needs token; "
        "a Credential Manager creates it with: infrahub-sync credentials create infrahub-token"
    ) in lines
    assert not _holds_literal(stderr)


@pytest.mark.parametrize(
    ("fields", "line"),
    [
        pytest.param(
            ["token"],
            "which does not hold token; a Credential Manager sets it with: infrahub-sync credentials set netbox-token",
            id="token",
        ),
        # `credentials set` replaces every field, so the command takes the username again.
        pytest.param(
            ["password"],
            "which does not hold password; a Credential Manager sets it with: "
            "infrahub-sync credentials set netbox-token --username <username>",
            id="password",
        ),
        pytest.param(
            ["password", "username"],
            "which does not hold username, password; a Credential Manager sets it with: "
            "infrahub-sync credentials set netbox-token --username <username>",
            id="username-and-password",
        ),
    ],
)
def test_registration_names_the_fields_that_a_stored_credential_does_not_hold(
    config_file: Path, sync_api: FakeSyncAPI, monkeypatch: pytest.MonkeyPatch, fields: list[str], line: str
) -> None:
    assert _convert(str(config_file), "--yes")[0] == 0
    sync_api.answers["POST /configs"] = _refused_registration(
        {"block": "source", "name": "netbox-token", "code": "credential-field-missing", "fields": fields},
        reason="credential-field-missing",
    )

    code, _, stderr = _register(config_file.parent / "sync-configuration.yml", monkeypatch)

    assert code == 1
    assert f"credential: source names netbox-token, {line}" in stderr.splitlines()


def test_registration_refused_by_a_sync_api_that_sends_no_details_prints_the_reason_only(
    config_file: Path, sync_api: FakeSyncAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _convert(str(config_file), "--yes")[0] == 0
    answer = _refused_registration().json()
    del answer["error"]["details"]
    sync_api.answers["POST /configs"] = httpx.Response(422, json=answer)

    code, _, stderr = _register(config_file.parent / "sync-configuration.yml", monkeypatch)

    assert code == 1
    assert "reason: credential-not-found" in stderr.splitlines()
    assert "credential:" not in stderr


@pytest.mark.parametrize(
    "details",
    [
        pytest.param({"credentials": "netbox-token"}, id="not-a-list"),
        pytest.param({"credentials": [{"block": "source", "name": "netbox-token"}]}, id="no-code"),
        pytest.param(
            {"credentials": [{"block": "worker", "name": "n", "code": "credential-not-found", "fields": []}]},
            id="unknown-block",
        ),
        pytest.param(
            {"credentials": [{"block": "source", "name": "n", "code": "credential-not-found", "fields": [1]}]},
            id="field-not-a-text",
        ),
    ],
)
def test_registration_refusal_with_malformed_details_is_a_protocol_error(
    config_file: Path, sync_api: FakeSyncAPI, monkeypatch: pytest.MonkeyPatch, details: dict[str, Any]
) -> None:
    assert _convert(str(config_file), "--yes")[0] == 0
    answer = _refused_registration().json()
    answer["error"]["details"] = details
    sync_api.answers["POST /configs"] = httpx.Response(422, json=answer)

    code, _, stderr = _register(config_file.parent / "sync-configuration.yml", monkeypatch)

    assert code == 1
    assert stderr.splitlines()[0] == "error: protocol"
