"""Offline checks for the nightly runner's reports and suite ordering."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import xml.etree.ElementTree as ET  # noqa: S405 -- generated local reports only
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import cast

import pytest

from tasks import dev

SCRIPT = Path(__file__).resolve().parents[1] / ".github" / "scripts" / "nightly_e2e.py"


@pytest.fixture
def runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load the script with a report path whose parent does not exist."""
    spec = importlib.util.spec_from_file_location("nightly_e2e", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "REPORTS", tmp_path / "missing" / "nightly-e2e")
    return module


def test_suite_writes_failure_report_from_clean_checkout(runner: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """A setup failure still records a failed suite on a fresh runner."""

    def fail_setup() -> None:
        msg = "setup failed"
        raise RuntimeError(msg)

    monkeypatch.setattr(runner, "environment", fail_setup)
    monkeypatch.setattr(runner, "collect_logs", lambda _name: None)
    with pytest.raises(RuntimeError, match="integration: setup failed"):
        runner.suite("integration")
    report = ET.parse(runner.REPORTS / "integration.xml").getroot()  # noqa: S314 -- generated local report
    failure = report.find("testcase/failure")
    assert failure is not None
    assert failure.get("message") == "setup failed"
    assert json.loads((runner.REPORTS / "integration.json").read_text())["failure"] == "setup failed"


def test_environment_reads_the_preset_the_stack_starts(runner: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """The suites' Infrahub address and token come from the preset `start_stack` starts, not the default."""
    presets: list[str] = []

    def record_preset(*_args: object, preset: str = "", **_kwargs: object) -> None:
        presets.append(preset)
        msg = "stop after the preset is read"
        raise RuntimeError(msg)

    monkeypatch.setattr(dev, "dev_settings", record_preset)
    with pytest.raises(RuntimeError, match="stop after the preset is read"):
        runner.environment()

    assert presets == [runner.STACK_PRESET] == ["infrahub"]


def test_environment_gives_dev_start_the_tokens_it_stores_as_credentials(
    runner: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`dev.start` runs with this environment and stores `infrahub-token` and `netbox-token` from it."""
    from tasks import netbox

    settings = SimpleNamespace(
        infrahub_url="http://127.0.0.1:8091",
        infrahub_admin_token="nightly-infrahub-token",  # noqa: S106 -- a test value
        sync_api_url="http://127.0.0.1:8001",
        admin_token="nightly-admin-token",  # noqa: S106 -- a test value
        netbox_credential=False,
    )
    host = {dev.DATABASE_URL_VARIABLE: "postgresql://store", "INFRAHUB_SYNC_S3_BUCKET": "bucket"}
    host[dev.S3_ENDPOINT_VARIABLE] = "http://127.0.0.1:9010"
    monkeypatch.setattr(dev, "dev_settings", lambda **_kwargs: settings)
    monkeypatch.setattr(dev, "host_environment", lambda *_args: host)
    monkeypatch.setattr(netbox, "load_netbox_env", dict)
    monkeypatch.setattr(netbox, "netbox_token", lambda _env: "nightly-netbox-token")
    monkeypatch.setattr(netbox, "netbox_url", lambda _env: "http://127.0.0.1:8080")

    env = runner.environment()

    for name in (dev.INFRAHUB_CREDENTIAL_VARIABLE, dev.NETBOX_CREDENTIAL_VARIABLE):
        monkeypatch.setenv(name, env[name])
    stored = dev.development_credentials(cast("dev.DevSettings", settings))
    assert {name: hashlib.sha256(value.encode()).hexdigest() for name, value in stored.items()} == {
        "infrahub-token": hashlib.sha256(b"nightly-infrahub-token").hexdigest(),
        "netbox-token": hashlib.sha256(b"nightly-netbox-token").hexdigest(),
    }


def test_logs_writes_timeout_report_without_a_report_directory(
    runner: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The recovery step can make JUnit evidence before any suite starts."""
    monkeypatch.setattr(runner, "collect_logs", lambda _name: None)
    runner.logs("smoke")
    report = ET.parse(runner.REPORTS / "smoke.xml").getroot()  # noqa: S314 -- generated local report
    failure = report.find("testcase/failure")
    assert failure is not None
    assert failure.get("message") == "suite step failed or timed out"


def test_summary_counts_tests_and_setup_failure(
    runner: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The summary counts JUnit cases and marks a failed post-test setup."""
    runner.REPORTS.mkdir(parents=True)
    (runner.REPORTS / "integration.xml").write_text(
        '<testsuite><testcase name="pass"/><testcase name="fail"><failure/></testcase>'
        '<testcase name="skip"><skipped/></testcase></testsuite>'
    )
    (runner.REPORTS / "integration.json").write_text(json.dumps({"duration": 2.5, "failure": ""}))
    (runner.REPORTS / "smoke.xml").write_text('<testsuite><testcase name="pass"/></testsuite>')
    (runner.REPORTS / "smoke.json").write_text(json.dumps({"duration": 1.0, "failure": "seed failed"}))
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    runner.summarize("abc")
    contents = summary.read_text()
    assert "| integration | 1 | 1 | 1 | 2.5s |" in contents
    assert "| smoke | 0 | 1 | 0 | 1.0s |" in contents
    assert "| saved-plan | 0 | 1 | 0 | not started |" in contents


def test_smoke_resets_and_starts_its_own_stack(runner: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """The smoke suite starts from a fresh development stack even after the integration suite."""
    events: list[str] = []
    monkeypatch.setattr(runner, "environment", dict)
    monkeypatch.setattr(runner, "start_stack", lambda _env: events.append("up"))

    def record(*command: str, **_kwargs: object) -> str:
        events.append(" ".join(command))
        return ""

    monkeypatch.setattr(runner, "run", record)
    runner.suite("smoke")
    assert events[0].endswith("invoke dev.destroy")
    assert events[1] == "up"
    assert events[2].endswith("invoke dev.seed")
    assert "pytest -m smoke tests/dev_stack/smoke" in events[3]


def test_integration_seeds_the_live_branch(runner: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """The integration suite seeds the branch its live write tests require."""
    events: list[str] = []
    monkeypatch.setattr(runner, "environment", lambda: {"NETBOX_URL": "unused", "NETBOX_TOKEN": "unused"})
    monkeypatch.setattr(runner, "start_stack", lambda _env: events.append("up"))

    def record(*command: str, **_kwargs: object) -> str:
        events.append(" ".join(command))
        return ""

    monkeypatch.setattr(runner, "run", record)
    runner.suite("integration")
    assert events[0] == "up"
    assert events[1].endswith("invoke dev.seed")
    assert "pytest -m integration" in events[2]


def test_planned_counts_include_unexecuted_deletes(runner: ModuleType) -> None:
    """The per-kind counts include the creates and the deletes of the plan."""
    output = (
        "operations: 3\nby_action: create=2, delete=1\nby_kind: IpamNamespace=2, DcimDevice=1\n"
        "1 delete operation(s) are recorded and NONE will be executed by apply.\n"
    )
    assert runner.planned_counts(output) == {"IpamNamespace": 2, "DcimDevice": 1}


def test_from_netbox_accepts_cli_terminal_outcomes(runner: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """A completed plan run is planned and a completed sync is applied."""
    checked: list[str] = []

    def cli(*command: str, **_kwargs: object) -> str:
        if "netbox.demo-configuration" in command or "branch" in command:
            return ""
        if "register" in command:
            return "config_id: config-1\nregistry_version: 1\n"
        if "plan" in command:
            return "run_id: plan-1\noperations: 1687\n"
        if "sync" in command:
            return "run_id: sync-1\n"
        if "show" in command:
            return "outcome: planned\n" if "plan-1" in command else "outcome: applied\n"
        pytest.fail(f"unexpected command: {command}")

    monkeypatch.setattr(runner, "run", cli)
    monkeypatch.setattr(runner, "check_import_counts", lambda run_id, _env: checked.append(run_id))
    runner.from_netbox({})
    assert checked == ["plan-1"]


def test_import_counts_match_planned_operations(runner: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """The branch's 7 IpamNamespace match 6 planned creates plus the default namespace (ADR 0047)."""
    plan = (
        "operations: 1687\nby_action: create=1687\nby_kind: DcimDevice=1681, IpamNamespace=6\n"
        "0 delete operations are recorded.\n"
    )
    monkeypatch.setattr(runner, "run", lambda *_args, **_kwargs: plan)
    sdk = ModuleType("infrahub_sdk")
    monkeypatch.setattr(sdk, "Config", lambda **_kwargs: object(), raising=False)

    class Client:
        """Return the branch counts observed after the demo import."""

        def __init__(self, **_kwargs: object) -> None:
            pass

        @staticmethod
        def count(*, kind: str, branch: str) -> int:
            assert branch == "netbox-import"
            return {"DcimDevice": 1681, "IpamNamespace": 7}[kind]

    monkeypatch.setattr(sdk, "InfrahubClientSync", Client, raising=False)
    monkeypatch.setitem(sys.modules, "infrahub_sdk", sdk)
    runner.check_import_counts("plan-1", {"INFRAHUB_ADDRESS": "unused", "INFRAHUB_API_TOKEN": "unused"})


@pytest.mark.parametrize(("namespaces", "matches"), [(1, True), (0, False)], ids=["default-held", "default-missing"])
def test_import_counts_check_a_listed_kind_the_plan_does_not_name(
    runner: ModuleType, monkeypatch: pytest.MonkeyPatch, namespaces: int, *, matches: bool
) -> None:
    """`INFRAHUB_CREATED_NODES` is compared even when the plan holds no `IpamNamespace` operation."""
    plan = "operations: 1687\nby_action: create=1687\nby_kind: DcimDevice=1687\n0 delete operations are recorded.\n"
    monkeypatch.setattr(runner, "run", lambda *_args, **_kwargs: plan)
    sdk = ModuleType("infrahub_sdk")
    monkeypatch.setattr(sdk, "Config", lambda **_kwargs: object(), raising=False)
    counted: list[str] = []

    class Client:
        """Return the branch counts of one import, with or without the default namespace."""

        def __init__(self, **_kwargs: object) -> None:
            pass

        @staticmethod
        def count(*, kind: str, branch: str) -> int:
            assert branch == "netbox-import"
            counted.append(kind)
            return {"DcimDevice": 1687, "IpamNamespace": namespaces}[kind]

    monkeypatch.setattr(sdk, "InfrahubClientSync", Client, raising=False)
    monkeypatch.setitem(sys.modules, "infrahub_sdk", sdk)
    env = {"INFRAHUB_ADDRESS": "unused", "INFRAHUB_API_TOKEN": "unused"}
    if matches:
        runner.check_import_counts("plan-1", env)
    else:
        with pytest.raises(RuntimeError, match="IpamNamespace"):
            runner.check_import_counts("plan-1", env)
    assert sorted(counted) == ["DcimDevice", "IpamNamespace"]


def test_schema_loads_the_pinned_bundle(runner: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    """Both NetBox suites use the bundled schema without a Marketplace request."""
    path = runner.ROOT / "tests" / "data" / "nightly_schema"
    assert len(list(path.rglob("*.yml"))) == 16
    assert runner.schema_digest(path) == runner.SCHEMA_SHA256
    commands: list[tuple[str, ...]] = []
    monkeypatch.setattr(runner, "run", lambda *command, **_kwargs: commands.append(command))
    runner.schema({})
    assert commands == [("uv", "run", "--no-sync", "infrahubctl", "schema", "load", str(path), "--wait", "120")]


def test_summary_names_sha_refusal(runner: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The summary identifies why all four suites were left unstarted."""
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    runner.summarize("bad-sha", sha_guard="failure")
    assert "Requested commit refused by the merged-commit SHA guard." in summary.read_text()


def test_the_pin_check_covers_the_development_stack_and_skips_built_images(
    runner: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every image the development file pulls needs a digest; the Sync image it builds does not."""
    assert any("development/docker-compose.yml" in files for _options, files in runner.PINNED_STACKS)
    resolved = {
        "services": {
            "postgres": {"image": "postgres:16-alpine"},
            "sync-api": {"image": "infrahub-sync:dev", "build": {"context": "."}},
        }
    }
    assert runner.third_party_images(resolved) == ["postgres:16-alpine"]
    monkeypatch.setattr(runner, "run", lambda *_command, **_kwargs: json.dumps(resolved))
    with pytest.raises(RuntimeError, match="missing digest pins"):
        runner.assert_pinned_images()
