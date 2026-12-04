"""The retired direct Prefect flow, and the log bridge that the Sync service worker uses.

The direct flow is retired in 3.0: `infrahub_sync_run` refuses every request with
`DirectFlowRetiredError` before it reads a configuration or looks for an adapter. It found
its adapters by name and loaded no registered adapter file. A plan through Prefect is now a
registered run that the Sync API starts (`infrahub-sync plan`). The flow, its deployment name
and its four parameters stay, so that a caller of the earlier contract reads the refusal.

`RunLogger`, `RunLoggerBridge` and `remote_log_bridge` are not retired: the Sync service worker
forwards its run log through them (`infrahub_sync/service/flow.py`).

Requires the optional `prefect` extra — from the repository checkout,
`pip install -e '.[prefect]'` (or `uv pip install -e '.[prefect]'`). A
programmatic importer without the extra gets `ImportError` on the `prefect`
import below; `infrahub_sync.orchestration.serve` turns that into one actionable
line instead of a traceback.
"""

# NO `from __future__ import annotations` in this module, deliberately, against
# the repository's convention: with deferred (stringified) annotations, prefect's
# run-time parameter validation (`Flow.validate_parameters` ->
# `ValidatedFunction.model_rebuild`) fails with
# `PydanticUndefinedAnnotation: name 'Literal' is not defined` and the flow run
# ends FAILED before the body runs. Observed on prefect 3.5.0. Re-measured on
# 3.8.1 by adding the import back: the parameter refusal still works there, so the
# failure is version-specific rather than version-generic. The omission is kept
# because it costs nothing and the trap returns with the resolution behaviour of
# any given prefect/pydantic pair. What pins it is
# tests/orchestration/test_flow.py::test_flow_operation_annotation_resolves_to_the_plan_sync_literal
# (re-adding the import fails it); the refusal itself is covered separately by
# ::test_flow_refuses_an_invalid_operation_at_parameter_validation.

import contextlib
import logging
import sys
from collections.abc import Iterator, Sequence
from threading import Lock
from typing import Literal, NoReturn, Protocol

import structlog
from prefect import flow

from infrahub_sync.execution import RunValidationError, redact

logger = structlog.get_logger(__name__)

FLOW_NAME = "infrahub-sync"
# Deployment named "run", NOT a repeat of the flow name: the lookup path reads
# /api/deployments/name/infrahub-sync/run instead of the stuttering
# .../infrahub-sync/infrahub-sync, and future orchestration work gets sibling
# deployments as .../infrahub-sync/<verb> for free. Renaming either value
# would break every remote caller's lookup.
DEPLOYMENT_NAME = "run"
CONFIG_DIR_ENV = "INFRAHUB_SYNC_CONFIG_DIRECTORY"

# The logger hierarchy the bridge forwards, and the level the flow makes
# effective for the duration of one run.
SOURCE_LOGGER_NAME = "infrahub_sync"
BRIDGED_LEVEL = logging.INFO
_REMOTE_LOGGER_OWNERSHIP_LOCK = Lock()

# What every request to the direct flow is answered with. A remote caller reads it in the
# state message of the failed flow run, so it names the route that replaces the flow.
DIRECT_FLOW_RETIRED = (
    "The direct Prefect flow of infrahub-sync is retired in 3.0 and runs nothing. "
    "Register the configuration with the Sync API (`infrahub-sync configs register`) "
    "and plan it as a registered run (`infrahub-sync plan`)."
)


class DirectFlowRetiredError(RunValidationError):
    """A request reached the retired direct Prefect flow.

    A `RunValidationError`, as every other refusal of a request by this flow was, so a caller
    that handles a refused request handles this one too.
    """


class RunLogger(Protocol):
    """The run-logger surface this module uses.

    Structural, not nominal: `get_run_logger()` returns a `LoggerAdapter` inside
    a run context and a plain `Logger` outside one, and tests substitute a
    recording stub.
    """

    def log(self, level: int, msg: str, *args: object) -> None: ...

    def info(self, msg: str, *args: object) -> None: ...


def _sanitize_diagnostic_field(value: object) -> str:
    """Render any field as a single line of text for the bridge failure diagnostic.

    `value` may be any type (e.g. `None` from `logging.makeLogRecord()`) and may
    contain characters the caller controls (via `logging.getLogger()`,
    `logging.addLevelName()`, or a custom exception class) that could otherwise
    split the fixed diagnostic into more than one stderr line \u2014 not just `\n`
    and `\r`, but any non-printable character, including `\v`, `\f`, U+0085, and
    the Unicode line/paragraph separators U+2028 and U+2029. Replacing every
    character for which `str.isprintable()` is false covers all of them at once
    instead of enumerating separators.
    """
    return "".join(char if char.isprintable() else "?" for char in str(value))


class RunLoggerBridge(logging.Handler):
    """Forward `infrahub_sync` hierarchy records into the Prefect run logger.

    Attached to `logging.getLogger("infrahub_sync")` for the duration of one
    flow run, so the engine's existing lifecycle logging becomes remotely
    observable without any change to the engine.
    """

    def __init__(self, run_logger: RunLogger, *, secrets: Sequence[str] = ()) -> None:
        super().__init__(level=BRIDGED_LEVEL)
        self._run_logger = run_logger
        self._secrets = secrets

    def emit(self, record: logging.LogRecord) -> None:
        """Re-log the record through the run logger, preserving level and origin name."""
        try:
            message = redact(record.getMessage(), self._secrets)
            if isinstance(self._run_logger, logging.LoggerAdapter) and isinstance(
                self._run_logger.logger, logging.Logger
            ):
                # Python 3.13 suppresses a nested Logger.log call while this handler
                # is processing the source record. Dispatch the already-redacted
                # record through the run logger's filters and handlers instead.
                target = self._run_logger.logger
                if (
                    target.disabled
                    or target.manager.disable >= record.levelno
                    or record.levelno < target.getEffectiveLevel()
                ):
                    return
                format_string, kwargs = self._run_logger.process("%s | %s", {"extra": {}})
                forwarded = target.makeRecord(
                    target.name,
                    record.levelno,
                    record.pathname,
                    record.lineno,
                    format_string,
                    (record.name, message),
                    None,
                    extra=kwargs.get("extra"),
                )
                filtered = target.filter(forwarded)
                if filtered:
                    target.callHandlers(filtered if isinstance(filtered, logging.LogRecord) else forwarded)
            else:
                self._run_logger.log(record.levelno, "%s | %s", record.name, message)
        except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught
            # `logging.Handler.emit` must never propagate: `Handler.handle` does not
            # shield it, so anything raised here escapes at the unrelated logging
            # call site. A single bad `%`-format call in any `infrahub_sync.*` logger
            # — including a user-written custom adapter — would otherwise fail a run
            # that has already written to the destination.
            #
            # Deliberately NOT `self.handleError(record)`: the stdlib default prints
            # a traceback plus the ORIGINAL, unredacted `record.msg`/`record.args` to
            # stderr whenever `logging.raiseExceptions` is true, bypassing the
            # redaction this bridge exists to apply. Write a fixed line with no
            # record content instead, and swallow a failure to do even that.
            #
            # `record.name` is whatever the caller passed to `logging.getLogger()`,
            # `record.levelname` can likewise be attacker/caller-controlled via
            # `logging.addLevelName()`, and `type(exc).__name__` comes from
            # whatever exception class formatting or forwarding happened to
            # raise (including a user-written adapter's own exception type) —
            # none of the three is a value this module controls, and none is
            # guaranteed to even be a string (e.g. a `LogRecord` built by
            # `logging.makeLogRecord()` defaults `name` to `None`). A non-printable
            # character embedded in any of them — not just `\n`/`\r`, but also
            # `\v`, `\f`, U+0085, or the Unicode line/paragraph separators — would
            # split this one write into more than one stderr line (log-line
            # injection), and a non-string value would raise at the logging call
            # site. Build the whole line — including converting all three fields
            # to text — inside the suppression, so nothing here can escape `emit()`.
            with contextlib.suppress(Exception):
                safe_name = _sanitize_diagnostic_field(record.name)
                safe_levelname = _sanitize_diagnostic_field(record.levelname)
                safe_exc_type = _sanitize_diagnostic_field(type(exc).__name__)
                sys.stderr.write(
                    f"infrahub_sync: a log record from {safe_name} at {safe_levelname} "
                    f"could not be forwarded ({safe_exc_type})\n"
                )


@contextlib.contextmanager
def remote_log_bridge(run_logger: RunLogger, *, secrets: Sequence[str] = ()) -> Iterator[None]:
    """Forward the `infrahub_sync` logger hierarchy to `run_logger` for the duration of the block.

    One process-wide lock covers the whole block, because the level, the handler and
    `propagate` are settings of one process-global logger. The Sync service worker enters
    through here; the direct flow did too before it was retired.
    """
    with _REMOTE_LOGGER_OWNERSHIP_LOCK:
        source_logger = logging.getLogger(SOURCE_LOGGER_NAME)
        bridge = RunLoggerBridge(run_logger, secrets=secrets)
        # The block owns the source logger's LEVEL as well as the handler: attaching a
        # handler never defeats `Logger.isEnabledFor`, and the `infrahub_sync`
        # hierarchy is level-NOTSET by default (the CLI makes INFO effective through
        # `_setup_logging`, which neither caller runs). Without owning the level,
        # forwarding would silently depend on ambient root/Prefect configuration.
        previous_level = source_logger.level
        previous_propagate = source_logger.propagate
        source_logger.addHandler(bridge)
        source_logger.setLevel(BRIDGED_LEVEL)
        source_logger.propagate = False
        try:
            yield
        finally:
            source_logger.removeHandler(bridge)
            source_logger.setLevel(previous_level)
            source_logger.propagate = previous_propagate


@flow(name=FLOW_NAME)
def infrahub_sync_run(
    sync_name: str,  # noqa: ARG001 - the four parameters stay, see the docstring
    operation: Literal["plan", "sync"] = "plan",  # noqa: ARG001
    confirm_writes: bool = False,  # noqa: ARG001
    branch: str | None = None,  # noqa: ARG001
) -> NoReturn:
    """Refuse the request: the direct Prefect flow is retired in 3.0.

    The refusal is the first statement, so no configuration is read and no adapter code is
    looked for. EXACTLY the four parameters of the earlier contract stay, although none is
    read: without them Prefect would refuse an existing request at parameter validation, and
    the caller would never read why. An operation outside `plan` and `sync` is still refused
    by that validation, before this body runs.

    Raises:
        DirectFlowRetiredError: always. Its message names the registered run through the
            Sync API, which replaces this flow.
    """
    raise DirectFlowRetiredError(DIRECT_FLOW_RETIRED)
