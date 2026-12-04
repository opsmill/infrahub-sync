"""Converge the service deployment and the build deployment onto their existing Prefect work pools.

The service deployment runs the stages of runs and the starts of schedules on the work pool of
``INFRAHUB_SYNC_SERVICE_WORK_POOL``. The build deployment, a second deployment of the same flow, runs
every build job on the work pool of ``INFRAHUB_SYNC_BUILD_WORK_POOL`` (``infrahub-sync-build`` by
default), which only a worker started with ``--role build`` polls (spec 031, FR-068c).
"""

from __future__ import annotations

import asyncio
import os

from opsmill_prefect_extras.deployments import apply_deployments
from opsmill_prefect_extras.workflows import WorkflowCatalogue, assert_valid_definitions
from prefect.client.orchestration import get_client
from prefect.client.schemas.actions import DeploymentUpdate

from .orchestration import BUILD_DEFINITION, SERVICE_DEFINITION
from .settings import build_work_pool

WORK_POOL_ENV = "INFRAHUB_SYNC_SERVICE_WORK_POOL"
CATALOGUE = WorkflowCatalogue(SERVICE_DEFINITION)
BUILD_CATALOGUE = WorkflowCatalogue(BUILD_DEFINITION)
# A worker resolves a deployment's source before the entrypoint runs. The service
# entrypoint is an installed module path, so there is nothing to resolve: no step may
# put a source tree in front of the flow run, and none may choose its working
# directory. Prefect then leaves each flow run in its own disposable directory.
_NO_PULL_STEPS: list[dict[str, dict[str, str]]] = []


async def _converge_pull_steps() -> None:
    """Drive the live pull steps of both deployments to empty.

    Stating the empty value is required rather than tidy. Pull steps are not among the
    fields the deployment library reconciles, so omitting them leaves whatever an earlier
    apply installed -- including the retired working-directory step, which would keep
    sending flow runs into a checkout.
    """
    async with get_client() as client:
        for definition in (SERVICE_DEFINITION, BUILD_DEFINITION):
            deployment = await client.read_deployment_by_name(definition.key)
            if deployment.pull_steps != _NO_PULL_STEPS:
                await client.update_deployment(deployment.id, deployment=DeploymentUpdate(pull_steps=_NO_PULL_STEPS))


async def _deploy() -> int:
    assert_valid_definitions((*CATALOGUE, *BUILD_CATALOGUE))
    work_pool = os.environ.get(WORK_POOL_ENV)
    if not work_pool:
        msg = f"{WORK_POOL_ENV} must name an existing Prefect work pool"
        raise ValueError(msg)
    for catalogue, pool in ((CATALOGUE, work_pool), (BUILD_CATALOGUE, build_work_pool())):
        report = await apply_deployments(catalogue, work_pool_name=pool)
        if not report.is_successful:
            return 1
    await _converge_pull_steps()
    return 0


def main() -> int:
    """Validate the catalogues and apply the service deployment and the build deployment."""
    return asyncio.run(_deploy())


if __name__ == "__main__":
    raise SystemExit(main())
