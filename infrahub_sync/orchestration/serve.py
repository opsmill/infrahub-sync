"""Serve the deployment of the retired direct Prefect flow: `python -m infrahub_sync.orchestration.serve`.

The direct flow is retired in 3.0 (`infrahub_sync/orchestration/flow.py`). This entry point
still serves the deployment, so that a caller of the earlier contract finds it and reads the
refusal with its reason. Every request is refused, and this process logs a warning that says
so when it starts. A plan through Prefect is a registered run that the Sync API starts
(`infrahub-sync plan`).

A locally served deployment — no work pool and no separate worker process. The
Prefect server itself is a prerequisite (`prefect server start`, with
`PREFECT_API_URL` pointing at it).

`INFRAHUB_SYNC_CONFIG_DIRECTORY` is still validated once here, as before the flow was
retired. No request reads a configuration under that directory any more.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import structlog

MISSING_EXTRA_MESSAGE = "prefect is not installed - install the optional integration: pip install -e '.[prefect]'"

try:
    from infrahub_sync.orchestration.flow import (
        CONFIG_DIR_ENV,
        DEPLOYMENT_NAME,
        DIRECT_FLOW_RETIRED,
        FLOW_NAME,
        infrahub_sync_run,
    )
except ImportError as exc:
    # The `try` covers the WHOLE import graph of `flow`, which reaches
    # `infrahub_sync.execution` and everything under it. Only a genuinely missing
    # `prefect` may be reported as the missing extra: a first-party module with a
    # broken import would otherwise be reported as "prefect is not installed",
    # and `from None` would delete the traceback naming the real cause.
    if exc.name is None or exc.name.split(".", maxsplit=1)[0] != "prefect":
        raise
    # The optional extra is missing: exactly one actionable line naming it,
    # never a traceback. `from None` keeps the ImportError out of the output.
    # `sys.stderr.write` rather than `print()` (which the sync configuration's AST test
    # rejects) and rather than `logging`, so a startup refusal does not depend
    # on logging configuration that is not in place yet.
    sys.stderr.write(f"{MISSING_EXTRA_MESSAGE}\n")
    raise SystemExit(1) from None

logger = structlog.get_logger(__name__)


def _error(message: str) -> None:
    """Emit exactly one error line, independently of logging configuration."""
    sys.stderr.write(f"{message}\n")


def resolve_config_directory() -> str | None:
    """Return the validated configuration directory, or None after reporting why.

    Invalid when `INFRAHUB_SYNC_CONFIG_DIRECTORY` is unset, empty, or does not
    name an existing directory. Every refusal names the variable.
    """
    value = os.environ.get(CONFIG_DIR_ENV, "")
    if not value:
        _error(f"{CONFIG_DIR_ENV} is not set: point it at the directory holding your sync configurations")
        return None
    if not Path(value).is_dir():
        _error(f"{CONFIG_DIR_ENV}={value!r} is not an existing directory")
        return None
    return value


def main() -> int:
    """Validate the environment, then serve the deployment until interrupted."""
    config_directory = resolve_config_directory()
    if config_directory is None:
        return 1
    logger.info(
        "Serving deployment %s/%s with configurations from %s",
        FLOW_NAME,
        DEPLOYMENT_NAME,
        config_directory,
    )
    # The deployment is still served so that a caller of the earlier contract gets the refusal
    # with its reason, instead of a deployment that cannot be found.
    logger.warning("%s Every request to deployment %s/%s is refused.", DIRECT_FLOW_RETIRED, FLOW_NAME, DEPLOYMENT_NAME)
    infrahub_sync_run.serve(name=DEPLOYMENT_NAME)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
