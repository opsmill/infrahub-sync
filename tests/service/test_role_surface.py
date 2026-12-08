"""Every operation of the served API and each internal work admission has an explicit audience."""

from __future__ import annotations

import asyncio
import inspect
from collections import Counter
from typing import get_args
from unittest.mock import Mock, call

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("prefect")

from fastapi.routing import iter_route_contexts

from infrahub_sync.service.app import create_app
from infrahub_sync.service.auth import StoreAccountResolver
from infrahub_sync.service.config_routes import ConfigurationRoutes
from infrahub_sync.service.flow import ServiceStage, service_sync_run
from infrahub_sync.service.liveness import AutomaticResumeSubmitter, RunLivenessReconciler
from infrahub_sync.service.orchestration import BUILD_DEFINITION, SERVICE_DEFINITION
from infrahub_sync.service.route_permissions import DECLARED_ROUTES
from infrahub_sync.service.schedules import ScheduleService
from infrahub_sync.service.service import RunService
from infrahub_sync.service.worker import (
    BuildProcessJobConfiguration,
    ServiceProcessJobConfiguration,
    ServiceProcessWorker,
    WorkerRole,
)

# Include hidden routes and framework routes, which clients can reach without OpenAPI.
HTTP_OPERATIONS = {
    "public": {
        "GET /docs",
        "GET /docs/oauth2-redirect",
        "GET /health",
        "GET /openapi.json",
        "GET /redoc",
        "GET /version",
        "HEAD /docs",
        "HEAD /docs/oauth2-redirect",
        "HEAD /health",
        "HEAD /openapi.json",
        "HEAD /redoc",
        "POST /auth/sign-in",
    },
    "personal": {
        "DELETE /me/tokens/{token_id}",
        "GET /me",
        "GET /me/tokens",
        "POST /auth/sign-out",
        "POST /me/tokens",
        "PUT /me/password",
    },
    "operator": {
        "DELETE /adapter-sources/{name}",
        "DELETE /adapters/{name}/versions/{version}",
        "GET /adapter-builds/{build_job_id}",
        "GET /adapter-sources",
        "GET /adapter-sources/{name}",
        "GET /adapters",
        "GET /adapters/{name}",
        "GET /adapters/{name}/history",
        "GET /adapters/{name}/versions/{version}",
        "POST /adapter-sources",
        "POST /adapter-sources/{name}/token",
        "POST /adapters/install/adapter-source",
        "POST /adapters/install/file",
        "POST /adapters/install/source",
        "POST /adapters/{name}/activate",
        "DELETE /accounts/{name}",
        "DELETE /accounts/{name}/tokens/{token_id}",
        "DELETE /credentials/{name}",
        "GET /accounts",
        "GET /accounts/{name}",
        "GET /accounts/{name}/tokens",
        "GET /configs",
        "GET /configs/{config_id}",
        "GET /configs/{config_id}/versions",
        "GET /configs/{config_id}/versions/{registry_version}",
        "GET /credentials",
        "GET /credentials/{name}",
        "GET /events",
        "GET /runs",
        "GET /runs/{run_id}",
        "GET /runs/{run_id}/artifacts",
        "GET /runs/{run_id}/artifacts/{artifact_id}",
        "GET /runs/{run_id}/logs",
        "GET /runs/{run_id}/plan",
        "GET /runs/{run_id}/plan/kept",
        "GET /runs/{run_id}/plan/left-out",
        "GET /runs/{run_id}/plan/problems",
        "GET /runs/{run_id}/results",
        "GET /schedules",
        "GET /schedules/{schedule_id}",
        "PATCH /accounts/{name}",
        "PATCH /credentials/{name}",
        "POST /accounts",
        "POST /accounts/{name}/unlock",
        "POST /accounts/{name}/role-changes",
        "POST /accounts/{name}/handoff",
        "POST /role-requests/{request_id}/decision",
        "GET /role-requests",
        "POST /configs",
        "POST /configs/validate",
        "POST /configs/{config_id}/versions",
        "POST /configs/{config_id}/versions/{registry_version}/validate",
        "POST /credentials",
        "POST /runs",
        "POST /runs/{run_id}/apply",
        "POST /runs/{run_id}/approve",
        "POST /runs/{run_id}/cancel",
        "POST /runs/{run_id}/resume",
        "POST /runs/{run_id}/verify",
        "POST /schedules",
        "POST /schedules/next-starts",
        "POST /schedules/{schedule_id}/change",
        "POST /schedules/{schedule_id}/delete",
        "POST /schedules/{schedule_id}/pause",
        "POST /schedules/{schedule_id}/resume",
        "POST /schedules/{schedule_id}/take-over",
        "PUT /accounts/{name}/password",
        "PUT /credentials/{name}/value",
    },
    "internal": {
        "POST /worker/adapter-builds/{build_job_id}/credentials",
        "POST /worker/runs/{run_id}/credentials",
        "POST /worker/schedules/{schedule_id}/proposed-change-states",
    },
}


def test_every_registered_route_has_exactly_one_audience() -> None:
    service = Mock(spec=RunService)
    application = create_app(
        service, Mock(spec=StoreAccountResolver), Mock(spec=ConfigurationRoutes), schedules=Mock(spec=ScheduleService)
    )
    actual = Counter(
        f"{method} {route.path}"
        for route in iter_route_contexts(application.routes)
        for method in (route.methods or {"ASGI"})
    )
    expected = [operation for operations in HTTP_OPERATIONS.values() for operation in operations]
    assert len(set(expected)) == len(expected)
    assert actual == Counter(expected)
    assert set(expected) == DECLARED_ROUTES


def test_internal_execution_entry_points() -> None:
    """A new stage, automatic callback or Prefect worker override needs a policy decision."""
    assert set(get_args(WorkerRole)) == {"sync", "build"}
    assert (SERVICE_DEFINITION.deployment_name, BUILD_DEFINITION.deployment_name) == ("run", "build")
    assert SERVICE_DEFINITION.entrypoint == BUILD_DEFINITION.entrypoint == "infrahub_sync.service.flow.service_sync_run"
    # The flow dispatches an API run, a scheduled start (including a retry), or an adapter build.
    entry_ids = {name for name in inspect.signature(service_sync_run.fn).parameters if name.endswith("_id")}
    assert entry_ids == {"run_id", "config_id", "schedule_id", "build_job_id"}
    assert set(get_args(ServiceStage)) == {"plan", "verify", "sync", "apply", "resume"}
    assert {name for name in vars(AutomaticResumeSubmitter) if not name.startswith("_")} == {
        "submit_check",
        "submit_resume",
    }

    worker_hooks = {
        f"{cls.__name__}.{name}"
        for cls in (ServiceProcessJobConfiguration, BuildProcessJobConfiguration, ServiceProcessWorker)
        for name, value in vars(cls).items()
        if inspect.isfunction(value)
        and value.__module__ == cls.__module__
        and not name.startswith("__")
        and hasattr(cls.__base__, name)
    }
    assert worker_hooks == {
        "ServiceProcessJobConfiguration.prepare_for_flow_run",
        "ServiceProcessWorker.sync_with_backend",
        "ServiceProcessWorker._initialize_after_sync",
        "ServiceProcessWorker._record_worker_id",
        "ServiceProcessWorker.get_flow_run_logger",
        "ServiceProcessWorker.get_and_submit_flow_runs",
        "ServiceProcessWorker._submit_run_and_capture_errors",
        "ServiceProcessWorker.run",
    }


@pytest.mark.asyncio
async def test_internal_service_lifespan_callbacks() -> None:
    """Track every schedule and liveness operation started by the API process itself."""
    tick = asyncio.Event()
    schedules = Mock(spec=ScheduleService)
    reconciler = Mock(spec=RunLivenessReconciler)
    reconciler.reconcile_once.side_effect = tick.set
    reconciler.cadence_seconds = 60
    application = create_app(
        Mock(spec=RunService), Mock(spec=StoreAccountResolver), reconciler=reconciler, schedules=schedules
    )
    async with application.router.lifespan_context(application):
        await asyncio.wait_for(tick.wait(), timeout=5)

    assert schedules.method_calls == [call.start(), call.match_paused_schedules()]
    assert reconciler.method_calls == [call.reconcile_once()]
