"""Authorization of each routed method. Paths are route templates, never user input."""

from infrahub_sync.account_roles import Permission

PUBLIC_ROUTES = {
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
}

PERSONAL_ROUTES = {
    "DELETE /me/tokens/{token_id}",
    "GET /me",
    "GET /me/tokens",
    "POST /auth/sign-out",
    "POST /me/tokens",
    "PUT /me/password",
}

INTERNAL_ROUTES = {
    "POST /worker/adapter-builds/{build_job_id}/credentials",
    "POST /worker/runs/{run_id}/credentials",
    "POST /worker/schedules/{schedule_id}/proposed-change-states",
}

# These operations enforce their own administrator dependency or action check and
# record a resource-specific refusal. Worker operations have an independent identity.
INDEPENDENTLY_AUTHORIZED = {
    "DELETE /accounts/{name}",
    "DELETE /accounts/{name}/tokens/{token_id}",
    "DELETE /adapter-sources/{name}",
    "DELETE /adapters/{name}/versions/{version}",
    "DELETE /credentials/{name}",
    "GET /accounts",
    "GET /accounts/{name}",
    "GET /accounts/{name}/tokens",
    "GET /adapter-sources",
    "GET /adapter-sources/{name}",
    "PATCH /accounts/{name}",
    "PATCH /credentials/{name}",
    "POST /accounts",
    "POST /accounts/{name}/role-changes",
    "POST /accounts/{name}/handoff",
    "POST /role-requests/{request_id}/decision",
    "GET /role-requests",
    "POST /accounts/{name}/unlock",
    "POST /adapter-sources",
    "POST /adapter-sources/{name}/token",
    "POST /adapters/install/adapter-source",
    "POST /adapters/install/file",
    "POST /adapters/install/source",
    "POST /adapters/{name}/activate",
    "POST /configs",
    "POST /configs/validate",
    "POST /configs/{config_id}/versions",
    "POST /credentials",
    "PUT /accounts/{name}/password",
    "PUT /credentials/{name}/value",
}

# The service resolves these two operations from the request mode or the persisted stage.
RUN_CREATION = "POST /runs"
RUN_CANCELLATION = "POST /runs/{run_id}/cancel"
ROUTE_PERMISSIONS = {
    "GET /adapter-builds/{build_job_id}": Permission.READ_ADAPTER_BUILDS,
    "GET /adapters/{name}": Permission.READ_ADAPTER_BUILDS,
    "GET /adapters/{name}/history": Permission.READ_ADAPTER_BUILDS,
    "GET /adapters": Permission.READ_ADAPTERS,
    "GET /adapters/{name}/versions/{version}": Permission.READ_ADAPTERS,
    "GET /configs": Permission.READ_CONFIGURATIONS,
    "GET /configs/{config_id}": Permission.READ_CONFIGURATIONS,
    "GET /configs/{config_id}/versions": Permission.READ_CONFIGURATIONS,
    "GET /configs/{config_id}/versions/{registry_version}": Permission.READ_CONFIGURATIONS,
    "GET /credentials": Permission.READ_CREDENTIALS,
    "GET /credentials/{name}": Permission.READ_CREDENTIALS,
    "GET /events": Permission.READ_EVENTS,
    "GET /runs": Permission.READ_RUNS,
    "GET /runs/{run_id}": Permission.READ_RUNS,
    "GET /runs/{run_id}/artifacts": Permission.READ_ARTIFACTS,
    "GET /runs/{run_id}/artifacts/{artifact_id}": Permission.READ_ARTIFACTS,
    "GET /runs/{run_id}/logs": Permission.READ_LOGS,
    "GET /runs/{run_id}/plan": Permission.READ_PLANS,
    "GET /runs/{run_id}/plan/kept": Permission.READ_PLANS,
    "GET /runs/{run_id}/plan/left-out": Permission.READ_PLANS,
    "GET /runs/{run_id}/plan/problems": Permission.READ_PLANS,
    "GET /runs/{run_id}/results": Permission.READ_RESULTS,
    "GET /schedules": Permission.READ_WRITE_SCHEDULES,
    "GET /schedules/{schedule_id}": Permission.READ_WRITE_SCHEDULES,
    "POST /schedules/next-starts": Permission.READ_WRITE_SCHEDULES,
    "POST /configs/{config_id}/versions/{registry_version}/validate": Permission.MANAGE_CONFIGURATIONS,
    "POST /runs/{run_id}/apply": Permission.APPLY,
    "POST /runs/{run_id}/approve": Permission.APPROVE,
    "POST /runs/{run_id}/resume": Permission.RESUME,
    "POST /runs/{run_id}/verify": Permission.VERIFY,
    "POST /schedules": Permission.MANAGE_WRITE_SCHEDULES,
    "POST /schedules/{schedule_id}/change": Permission.MANAGE_WRITE_SCHEDULES,
    "POST /schedules/{schedule_id}/delete": Permission.MANAGE_WRITE_SCHEDULES,
    "POST /schedules/{schedule_id}/pause": Permission.MANAGE_WRITE_SCHEDULES,
    "POST /schedules/{schedule_id}/resume": Permission.MANAGE_WRITE_SCHEDULES,
    "POST /schedules/{schedule_id}/take-over": Permission.MANAGE_WRITE_SCHEDULES,
}

DECLARED_ROUTES = (
    PUBLIC_ROUTES
    | PERSONAL_ROUTES
    | INTERNAL_ROUTES
    | INDEPENDENTLY_AUTHORIZED
    | ROUTE_PERMISSIONS.keys()
    | {RUN_CREATION, RUN_CANCELLATION}
)
