"""Run `python -m infrahub_sync.service.serve` with replaced services, in the process of its own that a test starts.

A log format belongs to a whole process: importing Prefect adds a handler to the root logger. So
`test_serve.py` runs this module in another interpreter, with the kind of start and a directory as
its arguments, and reads what the process prints (spec 041).
"""

from __future__ import annotations

import asyncio
import runpy
import sys
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from infrahub_sync.product_store import local_product_projection
from infrahub_sync.service import bootstrap, storage
from infrahub_sync.service.compatibility import installed_server_version
from tests.service.setup_database import SetupDatabase

SETUP_NEEDED = "setup-needed"
RECORD_MATCHES = "record-matches"


def _replace_the_services(database: SetupDatabase) -> None:
    """Give the setup and the application a product store on SQLite, and answer every other step at once."""

    async def created(_work_pool: str) -> bool:  # noqa: RUF029 - the setup awaits it.
        return True

    async def requested() -> None:  # noqa: RUF029 - the setup awaits it.
        return None

    def apply(*, time_limit: float) -> int:
        """Configure the logging of Prefect again, as a step that loads more of Prefect can do."""
        from prefect.logging.configuration import setup_logging

        assert time_limit > 0
        setup_logging(incremental=False)
        return 0

    def product_store(**_connect: object) -> object:
        return local_product_projection(database.path.parent)

    replacements: dict[str, Any] = {
        "connect_for_setup": database.connect,
        "service_product_projection": product_store,
        "check_store_settings": lambda _endpoint: None,
        "converge_bucket": lambda *_arguments: True,
        "check_create_only": lambda *_arguments: None,
        "_converge_pool": created,
        "apply_deployment": apply,
        "_create_scheduled_runs": requested,
    }
    for name, replacement in replacements.items():
        assert hasattr(bootstrap, name), name
        setattr(bootstrap, name, replacement)
    storage.service_product_projection = product_store  # ty: ignore[invalid-assignment] - a replaced service.


def _read_the_health(app: Any, **_options: object) -> None:  # noqa: ANN401 - the ASGI application.
    """Send one request to the application, without a port. Its health checks fail, and log their failures."""

    async def request() -> None:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://sync-api") as client:
            await client.get("/api/health")

    asyncio.run(request())


def main() -> None:
    """Start the Sync API as `python -m` does."""
    kind, directory = sys.argv[1:]
    database = SetupDatabase(Path(directory) / "product-records.sqlite3")
    _replace_the_services(database)
    if kind == RECORD_MATCHES:
        local_product_projection(database.path.parent)
        database.store(installed_server_version(), "team-pool", bootstrap.compute_setup_hash())
    else:
        assert kind == SETUP_NEEDED, kind
    uvicorn.run = _read_the_health  # ty: ignore[invalid-assignment] - a replaced service.
    runpy.run_module("infrahub_sync.service.serve", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
