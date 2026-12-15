"""Unit tests for the retired direct Prefect flow, the log bridge, and serve-start validation.

The direct flow is retired in 3.0 (spec 031, decision of 2026-11-29): it refuses every
request. Covers the flow's parameter contract (DBR-003), which stays so that a caller of the
earlier contract reads the refusal, the refusal itself, the run-scoped log bridge including
its level ownership (DBR-012 / E4), which the Sync service worker still uses, and the serve
entrypoint's configuration-directory refusal (DBA-002).

Tests that actually EXECUTE the flow run inside `prefect_test_harness()`, so
they never write to the developer's real `~/.prefect` and never contact a real
Prefect server. Pure contract assertions stay harness-free.
"""

from __future__ import annotations

import inspect
import json
import logging
import os
import subprocess  # noqa: S404 - fixed argv probe, the point of the test
import sys
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pytest

pytest.importorskip("prefect")

from prefect.client.orchestration import get_client
from prefect.exceptions import ParameterTypeError
from prefect.testing.utilities import prefect_test_harness

from infrahub_sync.execution import REDACTED, RunValidationError
from infrahub_sync.orchestration import serve
from infrahub_sync.orchestration.flow import (
    BRIDGED_LEVEL,
    CONFIG_DIR_ENV,
    DEPLOYMENT_NAME,
    DIRECT_FLOW_RETIRED,
    FLOW_NAME,
    SOURCE_LOGGER_NAME,
    DirectFlowRetiredError,
    RunLoggerBridge,
    infrahub_sync_run,
    remote_log_bridge,
)
from tests.logging_registry_fixtures import logging_registry_snapshot  # noqa: F401 - fixture, used by name

if TYPE_CHECKING:
    from collections.abc import Iterator

    from prefect.client.schemas.objects import FlowRun
    from prefect.states import State

SYNC_NAME = "custom-example"
RUN_ID = "20260731T1200-abcdef12"
ARTIFACT_PATH = f"/tmp/cache/{SYNC_NAME}/{RUN_ID}"  # noqa: S108 - never touched on disk
CHILD_LOGGER_NAME = f"{SOURCE_LOGGER_NAME}.potenda"

# Canaries for the redaction of the bridge. Deliberately unmistakable strings, so an
# assertion can only pass through real redaction, never by coincidence.
ENV_TOKEN_CANARY = "ZZ-FLOW-ENV-INFRAHUB-TOKEN-0001"  # noqa: S105 - a canary, not a credential
ENV_PATTERN_CANARY = "ZZ-FLOW-ENV-NETBOX-TOKEN-0002"
SOURCE_TOKEN_CANARY = "ZZ-FLOW-SETTINGS-SOURCE-TOKEN-0003"  # noqa: S105 - a canary, not a credential
DEST_PASSWORD_CANARY = "ZZ-FLOW-SETTINGS-DEST-PASSWORD-0004"  # noqa: S105 - a canary, not a credential
CANARIES = (ENV_TOKEN_CANARY, ENV_PATTERN_CANARY, SOURCE_TOKEN_CANARY, DEST_PASSWORD_CANARY)

# The shipped request body the example README posts to demonstrate the refusal.
INVALID_OPERATION_REQUEST = (
    Path(__file__).resolve().parents[2]
    / "examples"
    / "prefect_remote_run"
    / "requests"
    / "create-invalid-operation-flow-run.json"
)


# --------------------------------------------------------------------------- #
# Fixtures and stubs
# --------------------------------------------------------------------------- #


@pytest.fixture(scope="session")
def prefect_harness(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Run flows against a throwaway SQLite backend with PREFECT_HOME in tmp_path.

    All three parts matter: the harness isolates the database, PREFECT_HOME keeps
    profile/state files out of the developer's `~/.prefect`, and
    PREFECT_LOCAL_STORAGE_PATH redirects persisted run RESULTS — which do NOT
    follow PREFECT_HOME (measured: with PREFECT_HOME in tmp_path,
    `settings.results.local_storage_path` still resolved to
    `~/.prefect/storage`), so without it a flow-executing test would leave
    pickled result artifacts in the developer's home directory.
    """
    home = tmp_path_factory.mktemp("prefect-home")
    with ExitStack() as stack:
        patcher = stack.enter_context(pytest.MonkeyPatch.context())
        patcher.setenv("PREFECT_HOME", str(home))
        patcher.setenv("PREFECT_LOCAL_STORAGE_PATH", str(home / "storage"))
        stack.enter_context(prefect_test_harness())
        yield


@pytest.fixture
def source_logger() -> Iterator[logging.Logger]:
    """Restore the `infrahub_sync` logger's handlers and level around each test."""
    logger = logging.getLogger(SOURCE_LOGGER_NAME)
    handlers = list(logger.handlers)
    level = logger.level
    try:
        yield logger
    finally:
        logger.handlers = handlers
        logger.setLevel(level)


class _StubRunLogger:
    """Stands in for the Prefect run logger and records what it was told to log."""

    def __init__(self) -> None:
        self.calls: list[tuple[int, str, tuple[object, ...]]] = []

    def log(self, level: int, msg: str, *args: object) -> None:
        self.calls.append((level, msg, args))

    def info(self, msg: str, *args: object) -> None:
        self.log(logging.INFO, msg, *args)

    @property
    def rendered(self) -> list[str]:
        return [msg % args for _level, msg, args in self.calls]

    @property
    def origin_logger_names(self) -> list[object]:
        """First substitution of every bridged line — the origin logger name."""
        return [args[0] for _level, _msg, args in self.calls if args]


# --------------------------------------------------------------------------- #
# Parameter contract (harness-free)
# --------------------------------------------------------------------------- #


def test_flow_exposes_exactly_the_four_contract_parameters() -> None:
    """No fifth parameter: nothing accepts a path, CLI fragment, or credential."""
    parameters = inspect.signature(infrahub_sync_run.fn).parameters
    assert list(parameters) == ["sync_name", "operation", "confirm_writes", "branch"]


@pytest.mark.parametrize(
    ("name", "default"),
    [
        ("sync_name", inspect.Parameter.empty),
        ("operation", "plan"),
        ("confirm_writes", False),
        ("branch", None),
    ],
)
def test_flow_parameter_default(name: str, default: object) -> None:
    assert inspect.signature(infrahub_sync_run.fn).parameters[name].default == default


def test_flow_operation_annotation_resolves_to_the_plan_sync_literal() -> None:
    """Non-deferred annotations (research F3): the Literal is a real object, not a string."""
    annotation = inspect.signature(infrahub_sync_run.fn).parameters["operation"].annotation
    assert annotation == Literal["plan", "sync"]


def test_flow_accepts_the_two_contracted_operations_at_parameter_validation() -> None:
    """Positive control for the refusal below: both Literal members validate."""
    for operation in ("plan", "sync"):
        validated = infrahub_sync_run.validate_parameters({"sync_name": SYNC_NAME, "operation": operation})
        assert validated["operation"] == operation


@pytest.mark.parametrize(
    "operation",
    [pytest.param("apply", id="unsupported-string"), pytest.param(123, id="wrong-type"), pytest.param(None, id="none")],
)
def test_flow_refuses_an_invalid_operation_at_parameter_validation(operation: object) -> None:
    """Prefect's own validation refuses the request BEFORE the flow body runs.

    Exercises the real machinery — `Flow.validate_parameters` — rather than the
    annotation object, so the documented 409-shaped refusal is verified rather than
    asserted about indirectly.
    """
    with pytest.raises(ParameterTypeError):
        infrahub_sync_run.validate_parameters({"sync_name": SYNC_NAME, "operation": operation})


def test_the_shipped_invalid_operation_request_body_is_refused() -> None:
    """Runs the example REST body the README's refusal walkthrough posts.

    The parameters are READ from the shipped file rather than restated here, so the
    documented request and this refusal cannot drift apart.
    """
    request = json.loads(INVALID_OPERATION_REQUEST.read_text(encoding="utf-8"))
    with pytest.raises(ParameterTypeError):
        infrahub_sync_run.validate_parameters(request["parameters"])


def test_flow_and_deployment_names_are_the_contracted_lookup_path() -> None:
    """`GET /api/deployments/name/infrahub-sync/run` — renaming breaks every caller."""
    assert (FLOW_NAME, DEPLOYMENT_NAME) == ("infrahub-sync", "run")
    assert infrahub_sync_run.name == FLOW_NAME


# --------------------------------------------------------------------------- #
# Log bridge (harness-free)
# --------------------------------------------------------------------------- #


def test_bridge_forwards_a_child_logger_record_preserving_level_and_name(
    source_logger: logging.Logger,
) -> None:
    run_logger = _StubRunLogger()
    source_logger.addHandler(RunLoggerBridge(run_logger))
    source_logger.setLevel(BRIDGED_LEVEL)

    logging.getLogger(CHILD_LOGGER_NAME).warning("loaded %d devices", 5)

    assert len(run_logger.calls) == 1
    level, _msg, args = run_logger.calls[0]
    assert level == logging.WARNING
    assert args[0] == CHILD_LOGGER_NAME
    assert run_logger.rendered == [f"{CHILD_LOGGER_NAME} | loaded 5 devices"]


def test_bridge_forwards_every_record_at_the_effective_level(source_logger: logging.Logger) -> None:
    """SC-002's denominator: records emitted at the effective level == records forwarded."""
    run_logger = _StubRunLogger()
    source_logger.addHandler(RunLoggerBridge(run_logger))
    source_logger.setLevel(BRIDGED_LEVEL)

    emitted_at_effective_level = [
        (SOURCE_LOGGER_NAME, logging.INFO),
        (f"{SOURCE_LOGGER_NAME}.potenda", logging.INFO),
        (f"{SOURCE_LOGGER_NAME}.cache.sidecars", logging.WARNING),
        (f"{SOURCE_LOGGER_NAME}.adapters.infrahub", logging.ERROR),
    ]
    for name, level in emitted_at_effective_level:
        logging.getLogger(name).log(level, "record from %s", name)
    # Below the effective level — deliberately excluded from the denominator.
    logging.getLogger(f"{SOURCE_LOGGER_NAME}.potenda").debug("not forwarded")

    assert len(run_logger.calls) == len(emitted_at_effective_level)
    assert run_logger.origin_logger_names == [name for name, _level in emitted_at_effective_level]
    assert [level for level, _msg, _args in run_logger.calls] == [level for _name, level in emitted_at_effective_level]


@pytest.mark.parametrize("raise_exceptions", [True, False])
def test_bridge_swallows_a_bad_format_record_and_keeps_forwarding(
    source_logger: logging.Logger,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    raise_exceptions: bool,  # noqa: FBT001
) -> None:
    """`logging.Handler.emit` must never propagate — `Handler.handle` does not shield it.

    A `%`-format mismatch in any `infrahub_sync.*` log call would otherwise raise at
    that call site. `propagate` is disabled because pytest's own capture handler
    deliberately re-raises bad records, which would mask what this test measures.
    `logging.raiseExceptions` must not change the outcome: the bridge never calls
    `handleError`, which is the only path that reads it.
    """
    monkeypatch.setattr(source_logger, "propagate", False)
    monkeypatch.setattr(logging, "raiseExceptions", raise_exceptions)
    # A prior test elsewhere in the suite may have permanently attached the plain
    # CLI `StreamHandler` to this same process-global logger (`cli._setup_logging`
    # never removes it). That handler's own unrelated `handleError` leak is the
    # ticket's explicit exclusion, so it is cleared here to isolate this bridge.
    source_logger.handlers = []
    run_logger = _StubRunLogger()
    source_logger.addHandler(RunLoggerBridge(run_logger))
    source_logger.setLevel(BRIDGED_LEVEL)
    child = logging.getLogger(CHILD_LOGGER_NAME)

    child.info("Sync: Completed in %s sec", 1.5, "one argument too many")
    child.info("Sync run %s at %s", RUN_ID, ARTIFACT_PATH)

    assert run_logger.rendered == [f"{CHILD_LOGGER_NAME} | Sync run {RUN_ID} at {ARTIFACT_PATH}"]
    stderr = capsys.readouterr().err
    assert "--- Logging error ---" not in stderr
    assert stderr.count("could not be forwarded") == 1
    assert f"infrahub_sync: a log record from {CHILD_LOGGER_NAME} at INFO could not be forwarded (TypeError)" in stderr


@pytest.mark.parametrize("raise_exceptions", [True, False])
@pytest.mark.parametrize("failure_mode", ["formatting", "forwarding"])
def test_bridge_never_leaks_a_secret_to_stderr_on_a_failed_record(
    source_logger: logging.Logger,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure_mode: str,
    raise_exceptions: bool,  # noqa: FBT001
) -> None:
    """Acceptance criterion 4: a secret in a failed record's message or arguments never reaches stderr.

    Covers both ways `emit()` can fail: bad `%`-formatting of the message itself
    (raised by `record.getMessage()`), and the run logger's `.log()` call raising
    on a record that formats fine. Both must be checked under both settings of
    `logging.raiseExceptions`, since that flag is exactly what `handleError` used
    to key its unredacted stderr write on.
    """
    canary = "PREFLIGHT_SECRET_CANARY"
    monkeypatch.setattr(source_logger, "propagate", False)
    monkeypatch.setattr(logging, "raiseExceptions", raise_exceptions)
    run_logger = _StubRunLogger()
    if failure_mode == "forwarding":

        def _raise_on_log(*_args: object, **_kwargs: object) -> None:
            failure_message = "run logger rejected the record"
            raise RuntimeError(failure_message)

        monkeypatch.setattr(run_logger, "log", _raise_on_log)
    source_logger.handlers = []
    source_logger.addHandler(RunLoggerBridge(run_logger, secrets=(canary,)))
    source_logger.setLevel(BRIDGED_LEVEL)
    child = logging.getLogger(CHILD_LOGGER_NAME)

    if failure_mode == "formatting":
        child.info("secret in an over-supplied argument: %s", canary, "one argument too many")
    else:
        child.info("secret in the message: %s", canary)

    stderr = capsys.readouterr().err
    assert canary not in stderr
    assert stderr.count("could not be forwarded") == 1


@pytest.mark.usefixtures("logging_registry_snapshot")
@pytest.mark.parametrize("failure_mode", ["formatting", "forwarding"])
def test_bridge_strips_line_separators_from_logger_and_level_names_in_the_diagnostic(
    source_logger: logging.Logger,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure_mode: str,
) -> None:
    """The diagnostic stays one stderr line even when caller-controlled names embed line separators.

    `record.name` comes from whoever called `logging.getLogger()`, and
    `record.levelname` from whoever called `logging.addLevelName()` — both are
    outside this module's control. A `\n`, `\r`, U+2028, or U+2029 embedded in
    either must not split the fixed diagnostic into more than one stderr line.
    `logging_registry_snapshot` restores the level-name mapping and the logger
    registry entry (and any descendant's `.parent` reference) this test
    touches, whatever they held before the test ran.
    """
    injected_level = 35
    injected_level_name = "IN\nJEC\rTED\u2028LEVEL\u2029"
    logging.addLevelName(injected_level, injected_level_name)
    monkeypatch.setattr(source_logger, "propagate", False)
    run_logger = _StubRunLogger()
    if failure_mode == "forwarding":

        def _raise_on_log(*_args: object, **_kwargs: object) -> None:
            failure_message = "run logger rejected the record"
            raise RuntimeError(failure_message)

        monkeypatch.setattr(run_logger, "log", _raise_on_log)
    source_logger.handlers = []
    source_logger.addHandler(RunLoggerBridge(run_logger))
    source_logger.setLevel(BRIDGED_LEVEL)
    injected_name = f"{SOURCE_LOGGER_NAME}.po\u2028ten\u2029da\n\r"
    child = logging.getLogger(injected_name)

    if failure_mode == "formatting":
        child.log(injected_level, "bad format: %s", "one", "extra")
    else:
        child.log(injected_level, "message")

    stderr = capsys.readouterr().err
    assert stderr.count("could not be forwarded") == 1
    assert stderr.strip().count("\n") == 0
    for separator in ("\r", "\u2028", "\u2029"):
        assert separator not in stderr


_NON_PRINTABLE_DIAGNOSTIC_PROBES = ["\n", "\r", "\v", "\f", "\u0085", "\u2028", "\u2029"]


@pytest.mark.usefixtures("logging_registry_snapshot")
@pytest.mark.parametrize("character", _NON_PRINTABLE_DIAGNOSTIC_PROBES)
@pytest.mark.parametrize("field", ["logger_name", "level_name", "exception_type"])
def test_bridge_sanitizes_every_non_printable_character_in_every_diagnostic_field(
    source_logger: logging.Logger,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    field: str,
    character: str,
) -> None:
    """Every inserted field — logger name, level name, exception type — is sanitized the same way.

    `record.name` and `record.levelname` are caller-controlled (via
    `logging.getLogger()` / `logging.addLevelName()`), and `type(exc).__name__`
    is whatever exception class formatting or forwarding happened to raise —
    none of the three is restricted to printable text. A single non-printable
    character embedded in any one of them, not just `\n`/`\r` but also `\v`,
    `\f`, U+0085, U+2028, or U+2029, must not split the fixed diagnostic into
    more than one stderr line, and the record's own content (here, a canary
    argument) must still never reach stderr.
    """
    canary = "DIAGNOSTIC_FIELD_CANARY"
    injected_level = 45
    level_name = f"INJECTED{character}LEVEL" if field == "level_name" else "INJECTEDLEVEL"
    logger_name_suffix = f"po{character}tenda" if field == "logger_name" else "potenda"
    logging.addLevelName(injected_level, level_name)
    source_logger.handlers = []
    run_logger = _StubRunLogger()

    if field == "exception_type":
        exc_type = type(f"Bad{character}Exception", (Exception,), {})

        def _raise_with_bad_type(*_args: object, **_kwargs: object) -> None:
            raise exc_type(canary)

        monkeypatch.setattr(run_logger, "log", _raise_with_bad_type)
    else:

        def _raise_plain(*_args: object, **_kwargs: object) -> None:
            failure_message = "run logger rejected the record"
            raise RuntimeError(failure_message)

        monkeypatch.setattr(run_logger, "log", _raise_plain)

    monkeypatch.setattr(source_logger, "propagate", False)
    source_logger.addHandler(RunLoggerBridge(run_logger))
    source_logger.setLevel(BRIDGED_LEVEL)
    child = logging.getLogger(f"{SOURCE_LOGGER_NAME}.{logger_name_suffix}")

    child.log(injected_level, "message with canary %s", canary)

    stderr = capsys.readouterr().err
    expected_logger_name = f"{SOURCE_LOGGER_NAME}.{'po?tenda' if field == 'logger_name' else 'potenda'}"
    expected_level_name = "INJECTED?LEVEL" if field == "level_name" else "INJECTEDLEVEL"
    expected_exception_type = "Bad?Exception" if field == "exception_type" else "RuntimeError"
    assert stderr.count("could not be forwarded") == 1
    # `splitlines()` splits on every separator probed here, not just `\n`.
    assert len(stderr.splitlines()) == 1
    assert stderr == (
        f"infrahub_sync: a log record from {expected_logger_name} at {expected_level_name} "
        f"could not be forwarded ({expected_exception_type})\n"
    )
    assert canary not in stderr


def test_bridge_handles_a_non_string_record_name_without_raising(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A record whose name or level name is not a string must not raise at the logging call site.

    `logging.makeLogRecord()` — used by remote-unpickling log record transport,
    among other things — defaults `record.name` to `None`. The old `.replace()`
    calls assumed a string and would raise `AttributeError` outside the
    suppression, breaking the "logging stays nonfatal" guarantee.
    """
    run_logger = _StubRunLogger()
    bridge = RunLoggerBridge(run_logger)
    record = logging.makeLogRecord(
        {
            "msg": "bad format: %s",
            "args": ("one", "extra"),
            "levelname": "WARNING",
            "levelno": logging.WARNING,
        }
    )
    assert record.name is None

    bridge.handle(record)  # must not raise

    stderr = capsys.readouterr().err
    assert stderr.count("could not be forwarded") == 1
    assert "from None at WARNING" in stderr


def test_bridge_keeps_forwarding_later_records_after_a_run_logger_failure(
    source_logger: logging.Logger,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Acceptance criterion 3, exercised for the run-logger failure path specifically.

    The existing bad-format-record test only proves later records survive a
    FORMATTING failure. The run logger's own `.log()` call can independently
    raise on a record that formatted fine; a later, healthy record must still be
    forwarded afterward.
    """
    monkeypatch.setattr(source_logger, "propagate", False)
    run_logger = _StubRunLogger()
    real_log = run_logger.log
    call_count = 0

    def _raise_once_then_delegate(level: int, msg: str, *args: object) -> None:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            failure_message = "run logger rejected the record"
            raise RuntimeError(failure_message)
        real_log(level, msg, *args)

    monkeypatch.setattr(run_logger, "log", _raise_once_then_delegate)
    source_logger.handlers = []
    source_logger.addHandler(RunLoggerBridge(run_logger))
    source_logger.setLevel(BRIDGED_LEVEL)
    child = logging.getLogger(CHILD_LOGGER_NAME)

    child.info("first record, run logger rejects it")
    child.info("second record, run logger accepts it")

    assert run_logger.rendered == [f"{CHILD_LOGGER_NAME} | second record, run logger accepts it"]


def test_bridge_ignores_records_from_outside_the_infrahub_sync_hierarchy(
    source_logger: logging.Logger,
) -> None:
    run_logger = _StubRunLogger()
    source_logger.addHandler(RunLoggerBridge(run_logger))
    source_logger.setLevel(BRIDGED_LEVEL)

    logging.getLogger("some_other_configuration").error("not ours")

    assert run_logger.calls == []


# --------------------------------------------------------------------------- #
# The bridge block, as the Sync service worker enters it (harness-free)
# --------------------------------------------------------------------------- #


def test_bridge_block_makes_info_effective_regardless_of_ambient_logging_configuration(
    source_logger: logging.Logger,
) -> None:
    """E4: the block owns the source logger's LEVEL, not just the handler.

    With the root logger at WARNING and `infrahub_sync` left NOTSET, a handler
    alone would never see an INFO record — `isEnabledFor` would reject it first.
    """
    root = logging.getLogger()
    previous_root_level = root.level
    root.setLevel(logging.WARNING)
    source_logger.setLevel(logging.NOTSET)
    run_logger = _StubRunLogger()

    try:
        with remote_log_bridge(run_logger):
            logging.getLogger(CHILD_LOGGER_NAME).info("bridged INFO line")
    finally:
        root.setLevel(previous_root_level)

    assert f"{CHILD_LOGGER_NAME} | bridged INFO line" in run_logger.rendered
    assert source_logger.level == logging.NOTSET


def test_bridge_block_restores_logging_state_when_the_block_raises(source_logger: logging.Logger) -> None:
    """The failure path removes the bridge and restores the level in the same `finally`."""
    source_logger.setLevel(logging.CRITICAL)
    failure_message = "the block failed"

    with pytest.raises(RuntimeError, match=failure_message), remote_log_bridge(_StubRunLogger()):
        raise RuntimeError(failure_message)

    assert not any(isinstance(handler, RunLoggerBridge) for handler in source_logger.handlers)
    assert source_logger.level == logging.CRITICAL


@pytest.mark.parametrize("fails", [pytest.param(False, id="success"), pytest.param(True, id="failure")])
def test_bridge_block_redacts_source_logs_and_owns_propagation(
    monkeypatch: pytest.MonkeyPatch,
    source_logger: logging.Logger,
    fails: bool,  # noqa: FBT001 - one parametrized flag
) -> None:
    """The block is the sole, sanitized owner of source-log forwarding while it is open."""

    class AmbientHandler(logging.Handler):
        def __init__(self) -> None:
            super().__init__()
            self.messages: list[str] = []

        def emit(self, record: logging.LogRecord) -> None:
            if record.name.startswith(SOURCE_LOGGER_NAME):
                self.messages.append(record.getMessage())

    source_log_message = (
        f"credentials env={ENV_TOKEN_CANARY}/{ENV_PATTERN_CANARY} settings={SOURCE_TOKEN_CANARY}/{DEST_PASSWORD_CANARY}"
    )
    failure_message = "injected failure"
    run_logger = _StubRunLogger()
    ambient = AmbientHandler()
    root_logger = logging.getLogger()
    original_handlers = list(source_logger.handlers)
    source_logger.setLevel(logging.CRITICAL)
    monkeypatch.setattr(source_logger, "propagate", True)
    root_logger.addHandler(ambient)
    raised: list[BaseException] = []

    def log_then_fail_when_asked() -> None:
        logging.getLogger(CHILD_LOGGER_NAME).warning(source_log_message)
        if fails:
            raise RuntimeError(failure_message)

    try:
        with remote_log_bridge(run_logger, secrets=list(CANARIES)):
            log_then_fail_when_asked()
    except RuntimeError as exc:
        raised.append(exc)
    finally:
        root_logger.removeHandler(ambient)

    assert [str(exc) for exc in raised] == ([failure_message] if fails else [])
    forwarded = "\n".join(run_logger.rendered)
    assert f"{CHILD_LOGGER_NAME} | credentials env={REDACTED}/{REDACTED} settings={REDACTED}/{REDACTED}" in forwarded
    for canary in CANARIES:
        assert canary not in forwarded
    assert ambient.messages == []
    assert source_logger.handlers == original_handlers
    assert source_logger.level == logging.CRITICAL
    assert source_logger.propagate is True


# --------------------------------------------------------------------------- #
# The refusal of the retired flow
# --------------------------------------------------------------------------- #


def _read_flow_run(state: State) -> FlowRun:
    """Read the persisted flow run — the state message is what a remote caller views."""
    flow_run_id = state.state_details.flow_run_id
    assert flow_run_id is not None
    with get_client(sync_client=True) as client:
        return client.read_flow_run(flow_run_id)


def test_the_retirement_message_names_the_route_that_replaces_the_flow() -> None:
    """One line that says the flow is retired and names the registered run through the Sync API."""
    assert "retired" in DIRECT_FLOW_RETIRED
    assert "Sync API" in DIRECT_FLOW_RETIRED
    assert "`infrahub-sync plan`" in DIRECT_FLOW_RETIRED
    assert "\n" not in DIRECT_FLOW_RETIRED


def test_the_flow_body_refuses_with_an_exception_of_its_own() -> None:
    """A `RunValidationError`, as every other refused request was, with the retirement message."""
    with pytest.raises(DirectFlowRetiredError) as raised:
        infrahub_sync_run.fn(SYNC_NAME)

    assert isinstance(raised.value, RunValidationError)
    assert str(raised.value) == DIRECT_FLOW_RETIRED


@pytest.mark.usefixtures("prefect_harness")
@pytest.mark.parametrize(
    ("operation", "confirm_writes", "branch"),
    [
        pytest.param("plan", False, None, id="plan"),
        pytest.param("plan", False, "feature-x", id="plan-on-a-branch"),
        pytest.param("sync", True, None, id="confirmed-sync"),
    ],
)
def test_flow_refuses_every_request_before_a_configuration_or_an_adapter_is_looked_for(
    monkeypatch: pytest.MonkeyPatch,
    source_logger: logging.Logger,
    operation: Literal["plan", "sync"],
    confirm_writes: bool,  # noqa: FBT001 - one parametrized flag
    branch: str | None,
) -> None:
    """Prefect records FAILED with the retirement message, and nothing was resolved.

    The configuration directory is not set: before the flow was retired that alone failed the
    run with another message, so the retirement message shows that no configuration was read.
    The spies show that no surface that resolves a configuration or an adapter was reached.
    """
    reached: list[str] = []

    def forbid(name: str) -> object:
        def call(*_args: object, **_kwargs: object) -> None:
            reached.append(name)
            msg = f"{name} was reached by a request to the retired direct flow"
            raise AssertionError(msg)

        return call

    for target in (
        "infrahub_sync.execution.run_remote_request",
        "infrahub_sync.execution.resolve_sync_instance",
        "infrahub_sync.execution.get_potenda_from_instance",
        "infrahub_sync.utils.import_adapter",
    ):
        monkeypatch.setattr(target, forbid(target))
    monkeypatch.delenv(CONFIG_DIR_ENV, raising=False)
    handlers = list(source_logger.handlers)
    level = source_logger.level

    state = infrahub_sync_run(  # ty: ignore[no-matching-overload] - TODO: ty cannot select prefect's ParamSpec return_state overload
        SYNC_NAME, operation, confirm_writes=confirm_writes, branch=branch, return_state=True
    )
    error = state.result(raise_on_failure=False)
    flow_run = _read_flow_run(state)

    assert state.is_failed()
    assert isinstance(error, DirectFlowRetiredError)
    assert str(error) == DIRECT_FLOW_RETIRED
    # The state message is all that a caller of the Prefect API views.
    assert DIRECT_FLOW_RETIRED in str(state.message)
    assert DIRECT_FLOW_RETIRED in str(flow_run.state and flow_run.state.message)
    assert reached == []
    assert source_logger.handlers == handlers
    assert source_logger.level == level


# --------------------------------------------------------------------------- #
# Serve-start validation (harness-free)
# --------------------------------------------------------------------------- #


def test_serve_refuses_when_the_config_directory_is_unset(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv(CONFIG_DIR_ENV, raising=False)

    assert serve.resolve_config_directory() is None
    assert serve.main() == 1
    assert capsys.readouterr().err.count(CONFIG_DIR_ENV) == 2


def test_serve_refuses_when_the_config_directory_is_empty(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(CONFIG_DIR_ENV, "")

    assert serve.resolve_config_directory() is None
    assert CONFIG_DIR_ENV in capsys.readouterr().err


def test_serve_refuses_when_the_config_directory_is_a_file(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    not_a_directory = tmp_path / "config.yml"
    not_a_directory.write_text("name: x\n", encoding="utf-8")
    monkeypatch.setenv(CONFIG_DIR_ENV, str(not_a_directory))

    assert serve.resolve_config_directory() is None
    assert serve.main() == 1
    err = capsys.readouterr().err
    assert CONFIG_DIR_ENV in err
    assert "is not an existing directory" in err


def test_serve_accepts_an_existing_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Positive control: validation passes without serving anything."""
    monkeypatch.setenv(CONFIG_DIR_ENV, str(tmp_path))

    assert serve.resolve_config_directory() == str(tmp_path)


def test_serve_warns_at_start_that_every_request_is_refused(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
) -> None:
    """The deployment is still served, and the operator reads at start that it only refuses."""
    served: list[dict[str, object]] = []
    monkeypatch.setenv(CONFIG_DIR_ENV, str(tmp_path))
    monkeypatch.setattr(serve.infrahub_sync_run, "serve", lambda **kwargs: served.append(kwargs))
    caplog.set_level(logging.WARNING, logger=SOURCE_LOGGER_NAME)

    assert serve.main() == 0

    assert served == [{"name": DEPLOYMENT_NAME}]
    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert any(DIRECT_FLOW_RETIRED in message and "is refused" in message for message in warnings)


def test_serve_reports_the_missing_extra_without_a_traceback() -> None:
    """The ImportError guard names the extra and the install command in one line."""
    assert "prefect is not installed" in serve.MISSING_EXTRA_MESSAGE
    assert ".[prefect]" in serve.MISSING_EXTRA_MESSAGE
    assert os.linesep not in serve.MISSING_EXTRA_MESSAGE


# The guard's `try` spans the whole import graph of `flow`, so a broken FIRST-PARTY
# module reaches the same handler as a missing `prefect`. Run in a child interpreter:
# the breakage has to be observed at import time, before `serve` is in `sys.modules`.
_FIRST_PARTY_BREAKAGE_PROBE = """
import sys


class _BreakExecutionImport:
    \"\"\"Meta-path finder that breaks one first-party import and nothing else.\"\"\"

    def find_spec(self, name, path=None, target=None):
        \"\"\"Raise for `infrahub_sync.execution`; defer every other name to the next finder.\"\"\"
        if name == "infrahub_sync.execution":
            raise ImportError("simulated first-party breakage", name=name)
        return None


sys.meta_path.insert(0, _BreakExecutionImport())
try:
    import infrahub_sync.orchestration.serve  # noqa: F401
except SystemExit:
    print("SWALLOWED-AS-MISSING-EXTRA")
except ImportError as exc:
    print("RERAISED", exc.name)
"""


def test_serve_reraises_a_first_party_import_failure_instead_of_blaming_the_extra() -> None:
    """A broken `infrahub_sync` module must not be reported as a missing `prefect`.

    Without the guard's name check the developer is sent to install an extra that
    is already installed, and `from None` deletes the traceback that would have
    named the real module.
    """
    completed = subprocess.run(  # noqa: S603 - fixed argv, this interpreter, no shell
        [sys.executable, "-c", _FIRST_PARTY_BREAKAGE_PROBE],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(Path(__file__).resolve().parents[2]),
    )

    assert "RERAISED infrahub_sync.execution" in completed.stdout, completed.stdout + completed.stderr
    assert "SWALLOWED-AS-MISSING-EXTRA" not in completed.stdout
    assert serve.MISSING_EXTRA_MESSAGE not in completed.stdout + completed.stderr
