"""The Python environment of Sync holds no maintained source adapter and no vendor client of one.

Spec 031, SC-007: the image holds them only inside adapter files. A run loads each maintained source
adapter, and the vendor client it needs, from its registered adapter file. The checks marked `docker`
run against the built image. The others run in any environment without Docker: the unit tier runs
them, and the base-install job of `.github/workflows/workflow-tests.yml` runs them on its own step.

`prometheus-client` is allowed: see `ALLOWED_VENDOR_CLIENTS` in `tests/image/conftest.py`.
"""

from __future__ import annotations

import importlib.util
from importlib.metadata import PackageNotFoundError, distribution

import pytest

from tests.image.conftest import (
    ALLOWED_VENDOR_CLIENTS,
    MOVED_ADAPTER_PACKAGE_MODULES,
    MOVED_SOURCE_ADAPTER_MODULES,
    REPO_ROOT,
    VENDOR_CLIENTS,
    run_in_image,
)
from tests.test_no_prefect_import import _imported_names

PACKAGE_ROOT = REPO_ROOT / "infrahub_sync"

# Prints the distributions and modules of `argv` that the image's interpreter finds.
INSTALLED_PROBE = """
import importlib.util, sys
from importlib.metadata import PackageNotFoundError, distribution
found = []
for distribution_name, module in zip(sys.argv[1::2], sys.argv[2::2]):
    try:
        distribution(distribution_name)
        found.append(distribution_name)
    except PackageNotFoundError:
        pass
    try:
        spec = importlib.util.find_spec(module)
    except ModuleNotFoundError:
        spec = None
    if spec is not None:
        found.append(module)
print(", ".join(found))
"""


def _module_is_found(module: str) -> bool:
    """Return whether this interpreter finds `module`, without importing it.

    `find_spec` imports the parent package of a dotted name and raises when the parent is missing.
    """
    try:
        return importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:
        return False


def _distribution_is_installed(name: str) -> bool:
    try:
        distribution(name)
    except PackageNotFoundError:
        return False
    return True


def _is_within(module: str, prefixes: tuple[str, ...]) -> bool:
    """Return whether `module` is one of `prefixes` or a module inside one of them."""
    return any(module == prefix or module.startswith(f"{prefix}.") for prefix in prefixes)


def test_the_allowed_vendor_client_is_not_also_checked() -> None:
    assert not set(ALLOWED_VENDOR_CLIENTS) & set(VENDOR_CLIENTS)
    assert not set(ALLOWED_VENDOR_CLIENTS.values()) & set(MOVED_SOURCE_ADAPTER_MODULES)


@pytest.mark.parametrize(("distribution_name", "module"), sorted(VENDOR_CLIENTS.items()))
def test_this_environment_has_no_vendor_client_of_a_moved_source_adapter(distribution_name: str, module: str) -> None:
    """The project's own install, including `dev`, does not pull a vendor client back in."""
    assert not _distribution_is_installed(distribution_name), f"{distribution_name} is installed"
    assert not _module_is_found(module), f"{module} is importable"


@pytest.mark.parametrize("module", MOVED_ADAPTER_PACKAGE_MODULES)
def test_the_sync_package_has_no_module_of_a_moved_source_adapter(module: str) -> None:
    relative = module.replace(".", "/")

    assert not (REPO_ROOT / f"{relative}.py").exists()
    assert not (REPO_ROOT / relative).is_dir()


def test_the_sync_package_imports_no_moved_source_adapter_and_no_vendor_client() -> None:
    """Only import statements count: a name in a message or a list of moved names is not an import."""
    offenders = {
        str(path.relative_to(REPO_ROOT)): sorted(
            name for name in _imported_names(path) if _is_within(name, MOVED_SOURCE_ADAPTER_MODULES)
        )
        for path in sorted(PACKAGE_ROOT.rglob("*.py"))
    }

    assert not {path: names for path, names in offenders.items() if names}


@pytest.mark.docker
def test_the_python_environment_of_the_image_has_no_vendor_client_of_a_moved_source_adapter(image_ref: str) -> None:
    arguments = [value for pair in sorted(VENDOR_CLIENTS.items()) for value in pair]
    result = run_in_image(image_ref, ["python", "-c", INSTALLED_PROBE, *arguments])

    assert result.returncode == 0, result.stderr
    found = result.stdout.strip()
    assert not found, f"found in the runtime image: {found}"


@pytest.mark.docker
@pytest.mark.parametrize("module", MOVED_SOURCE_ADAPTER_MODULES)
def test_the_image_ships_no_moved_source_adapter_and_no_sdk_of_one(image_ref: str, module: str) -> None:
    """A run loads a moved adapter, and the SDK that it needs, from its registered adapter file."""
    result = run_in_image(image_ref, ["python", "-c", f"import {module}"])

    assert result.returncode != 0, f"{module} is importable in the runtime image"


@pytest.mark.docker
def test_the_image_allows_prometheus_client_only_while_prefect_requires_it(image_ref: str) -> None:
    """When Prefect no longer requires it, move `prometheus-client` into `VENDOR_CLIENTS`."""
    probe = "from importlib.metadata import requires; print('\\n'.join(requires('prefect') or []))"
    result = run_in_image(image_ref, ["python", "-c", probe])

    assert result.returncode == 0, result.stderr
    required = {line.split(";")[0].strip() for line in result.stdout.splitlines()}
    assert any(
        requirement.lower().replace("_", "-").startswith(name)
        for requirement in required
        for name in ALLOWED_VENDOR_CLIENTS
    ), f"Prefect no longer requires {sorted(ALLOWED_VENDOR_CLIENTS)}: {sorted(required)}"
