"""The classes of the NetBox adapter project, for core tests that use NetBox as their example source.

The NetBox module `infrahub_sync/adapters/netbox.py` left the Sync package (spec 031, T063). Its
code is in `opsmill/infrahub-sync-adapters`. The tests hold a copy of its module in
`tests/fixtures/maintained_adapters/netbox/infrahub_sync_netbox/adapter.py`, which is not installed in the Sync
environment, and `pynetbox` is no longer a dependency of Sync.

A test that imports `NetboxAdapter` or `NetboxModel` from here gets the classes of the project. The
module of the project is imported with a stand-in for `pynetbox` when the environment has none: the
tests that use these classes replace the client (`_create_netbox_client`) and never call `pynetbox`.
The import path and `sys.modules["pynetbox"]` are restored after the import, so no other test sees
the stand-in. The module of the project stays in `sys.modules`.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import MagicMock

NETBOX_PROJECT = Path(__file__).resolve().parent / "fixtures" / "maintained_adapters" / "netbox"
NETBOX_PROJECT_MODULE = "infrahub_sync_netbox.adapter"


def _import_project_module() -> Any:  # noqa: ANN401 - the module of another project
    path = list(sys.path)
    driver = sys.modules.get("pynetbox")
    if driver is None:
        stand_in = ModuleType("pynetbox")
        vars(stand_in)["api"] = MagicMock(name="pynetbox.api")
        sys.modules["pynetbox"] = stand_in
    # Appended, never first: as the worker appends an unpacked adapter file.
    sys.path.append(str(NETBOX_PROJECT))
    try:
        return importlib.import_module(NETBOX_PROJECT_MODULE)
    finally:
        sys.path[:] = path
        if driver is None:
            del sys.modules["pynetbox"]


_MODULE = _import_project_module()
NetboxAdapter: Any = _MODULE.NetboxAdapter
NetboxModel: Any = _MODULE.NetboxModel
