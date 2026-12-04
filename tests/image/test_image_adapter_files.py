"""The adapter files that the Sync image carries, and their list (spec 031, FR-032a, FR-076, FR-081).

The stage `adapter-files` of `development/Dockerfile` builds one adapter file for each adapter project
under `adapters/`, with the one build code, for the processor type of the image. The generic REST API
adapter is part of the Sync package (FR-076), so the image carries no file of it and imports it from
the Sync package.
"""

from __future__ import annotations

import json

import pytest

from tests.image.conftest import REPO_ROOT, require_image_ref, run_in_image

pytestmark = pytest.mark.docker

IMAGE_ADAPTERS_LIST = "/opt/infrahub-sync/image_adapters.json"
IMAGE_ADAPTERS_DIRECTORY = "/opt/infrahub-sync/adapters"
ADAPTER_PROJECTS = sorted(path.parent.name for path in (REPO_ROOT / "adapters").glob("*/pyproject.toml"))

# Reads the declaration of each file of the directory, and prints the name, the platform and the
# processor type of the interpreter of the image, as one JSON document.
_DECLARATIONS_PROGRAM = """
import json, pathlib, platform, sys, zipfile
files = {}
for path in sorted(pathlib.Path(sys.argv[1]).glob("*.adapter.zip")):
    with zipfile.ZipFile(path) as archive:
        declaration = json.loads(archive.read("infrahub-sync-adapter.json"))
    files[path.name] = [declaration["name"], declaration["platform"]]
print(json.dumps({"machine": platform.machine(), "files": files}))
"""


def _listed() -> list[dict[str, str]]:
    result = run_in_image_ref(["cat", IMAGE_ADAPTERS_LIST])
    return json.loads(result)["image_adapters"]


def run_in_image_ref(argv: list[str]) -> str:
    """Run ``argv`` in the image under test and return its output; fail with its error output."""
    result = run_in_image(require_image_ref(), argv)
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_the_list_names_one_adapter_file_for_each_adapter_project() -> None:
    names = sorted(item["name"] for item in _listed())

    assert ADAPTER_PROJECTS, "no adapter project found under adapters/"
    assert names == ADAPTER_PROJECTS
    assert "genericrestapi" not in names


def test_the_image_carries_no_file_of_an_adapter_of_the_sync_package() -> None:
    """`genericrestapi` and `infrahub` are part of Sync (FR-022b, FR-076): no adapter file, no list entry."""
    found = json.loads(run_in_image_ref(["python", "-c", _DECLARATIONS_PROGRAM, IMAGE_ADAPTERS_DIRECTORY]))
    names = sorted(name for name, _ in found["files"].values())

    assert names == ADAPTER_PROJECTS
    assert not [file for file in found["files"] if file.startswith(("genericrestapi-", "infrahub-"))]


def test_each_file_is_built_for_the_processor_type_of_the_image() -> None:
    """A file with compiled code states the platform of the image; a file with none states `any` (FR-081)."""
    found = json.loads(run_in_image_ref(["python", "-c", _DECLARATIONS_PROGRAM, IMAGE_ADAPTERS_DIRECTORY]))
    expected = {"any", f"linux_{found['machine']}"}

    assert {file: platform for file, (_, platform) in found["files"].items() if platform not in expected} == {}


def test_the_image_imports_the_generic_rest_adapter_of_the_sync_package() -> None:
    output = run_in_image_ref(
        [
            "python",
            "-c",
            "import infrahub_sync.adapters.genericrestapi as m; print(m.GenericrestapiAdapter.__name__)",
        ]
    )

    assert output.strip() == "GenericrestapiAdapter"
