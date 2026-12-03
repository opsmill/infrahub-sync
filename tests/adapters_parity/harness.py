"""What the parity tests of the adapter projects share (spec 031, SC-002 and research R19).

While an adapter exists twice, as the module `infrahub_sync/adapters/<name>.py` and as the project
`adapters/<name>/`, a parity test shows that the two give the same result. One test module for each
adapter, `test_<name>_project.py`, uses the parts below. No assertion about one adapter lives here.

- :func:`source_without_moved_imports` gives the text that the two copies of the adapter code must
  share.
- :func:`declaration_facts` gives the facts of a declaration that the file and the Sync package must
  both state.
- :func:`build_project` builds the adapter file of a project, and :func:`provided_without` gives
  the list of the provided libraries of a Sync release that no longer provides the vendor client.
- :func:`origins_in_new_process` imports the classes of an unpacked file in a new Python process.
- :func:`classes_of_unpacked_file` imports them in the process of the test, for a plan.
- :func:`answer_requests` makes every HTTP request of `requests` return a recorded JSON response.
- :func:`plan_fingerprint_of` writes the plan of one adapter class against a destination with fixed
  nodes, and returns the plan fingerprint of ADR 0007.
"""

from __future__ import annotations

import importlib
import json
import subprocess  # noqa: S404 - an argument list for `sys.executable`, with no shell
import sys
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import pytest
import requests
from diffsync import DiffSyncModel
from requests.adapters import HTTPAdapter

from infrahub_sync.adapter_files.build import AdapterBuildError, BuiltAdapterFile, build_adapter_file
from infrahub_sync.adapter_files.declaration import (
    AdapterDeclaration,
    declared_capabilities,
    declared_credential_field_map,
)
from infrahub_sync.adapter_files.image import URLLIB3_FUTURE_ISOLATION_INDEX
from infrahub_sync.adapter_files.libraries import ProvidedLibraries, packaged_provided_libraries
from infrahub_sync.adapters.infrahub import InfrahubModel
from infrahub_sync.cache.fingerprint import compute_plan_fingerprint
from infrahub_sync.cache.parquet_io import read_plan
from infrahub_sync.cache.paths import cache_root_for
from infrahub_sync.potenda import Potenda
from infrahub_sync.runtime_schema.domain import normalize_destination_schema
from infrahub_sync.runtime_schema.models import build_runtime_models
from infrahub_sync.runtime_schema.worker import bind_runtime_models
from tests.plan.problem_plan import FixtureDestination, finish_plan, load_both_sides

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from infrahub_sync import SyncInstance

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
ADAPTER_PROJECTS = REPOSITORY_ROOT / "adapters"
PACKAGED_ADAPTERS = REPOSITORY_ROOT / "infrahub_sync" / "adapters"
PACKAGED_DECLARATIONS = PACKAGED_ADAPTERS / "declarations"
HELPER_PACKAGE = "infrahub_sync.adapters"
RUN_ID = "20261125T120000-01900031"

# The program of `origins_in_new_process`. As the worker does, it appends the
# directory of the unpacked file to the import path, so a module of Sync or of a provided library
# is found before a module of the file.
_ORIGINS_PROGRAM = """
import importlib
import json
import sys

sys.path.append(sys.argv[1])
origins = {}
for entry in sys.argv[2:]:
    module_name, _, class_name = entry.partition(":")
    module = importlib.import_module(module_name)
    origins[entry] = [module.__file__, isinstance(getattr(module, class_name, None), type)]
print(json.dumps(origins))
"""


# --- The source of the adapter -------------------------------------------------------------------


def source_without_moved_imports(text: str, renamed: Mapping[str, str] | None = None) -> tuple[list[str], set[str]]:
    """Return the lines of one copy of an adapter module, with the imports of the shared helpers apart.

    The project imports the shared helpers of the Sync package by their full name
    (`from infrahub_sync.adapters.utils import ...`), where the module of the package may import
    them by a relative name (`from .utils import ...`). The formatter then sorts the full names into
    the block of the other `infrahub_sync` imports. So the normalization is:

    1. Each import of a module of `infrahub_sync.adapters`, by its relative name or by its full name,
       is taken out of the lines, and its relative name is rewritten to the full name.
    2. Each empty line is taken out, because the block of the helper imports is no longer apart.

    ``renamed`` is for the copy of a project that imports another adapter project: each key is
    replaced by its value in every line first, for example
    ``{"infrahub_sync_genericrestapi.adapter": "infrahub_sync.adapters.genericrestapi"}``.

    The first value is the lines that stay, in their order. The second one is the imports of the
    shared helpers. Two copies are the same adapter when both values are equal.

    Limit: an import of a shared helper that is written over several lines, in parentheses, is not
    taken out as one import; its lines stay in the first value, in the place the formatter gave them.
    """
    full = f"from {HELPER_PACKAGE}."
    kept: list[str] = []
    moved: set[str] = set()
    for original in text.splitlines():
        line = original
        for project_name, packaged_name in (renamed or {}).items():
            line = line.replace(project_name, packaged_name)
        if line.startswith("from ."):
            moved.add(full + line.removeprefix("from ."))
        elif line.startswith(full):
            moved.add(line)
        elif line.strip():
            kept.append(line)
    return kept, moved


# --- The declaration -----------------------------------------------------------------------------


def declaration_facts(declaration: AdapterDeclaration, settings: Sequence[Mapping[str, Any]] = ({},)) -> dict[str, Any]:
    """Return the facts that a file declaration and a packaged declaration of one adapter both state.

    They are every field of :class:`AdapterDeclaration` other than ``format_version``, the facts in
    the form that validation reads (`declared_capabilities`), and the credential fields of a block
    with each of ``settings`` (`declared_credential_field_map`). The fields that only one kind of
    declaration has (``version``, ``sync_versions``, ``python_tag``, ``platform``, ``entry``,
    ``destination_write_operations``) are not facts of the adapter and are left out.
    """
    facts: dict[str, Any] = {
        name: getattr(declaration, name) for name in AdapterDeclaration.model_fields if name != "format_version"
    }
    facts["capabilities"] = declared_capabilities(declaration)
    facts["credential_field_maps"] = [declared_credential_field_map(declaration, block) for block in settings]
    return facts


# --- The adapter file ----------------------------------------------------------------------------


def provided_without(*names: str) -> ProvidedLibraries:
    """Return the provided libraries of this Sync release without the libraries named.

    While the vendor client of an adapter is still a dependency of the Sync package, it is in
    `provided_libraries.json`, and the build leaves it out of the adapter file. A build with the
    value that this function returns gives the file of the time after the vendor client is removed
    from the Sync package: the file carries the vendor client.
    """
    provided = packaged_provided_libraries()
    absent = set(names) - {library.name for library in provided.libraries}
    assert not absent, f"Sync does not provide {sorted(absent)}: this build no longer needs the option"
    return replace(provided, libraries=tuple(library for library in provided.libraries if library.name not in names))


def build_project(
    name: str, output: Path, *, provided: ProvidedLibraries | None = None, platform: str | None = None
) -> BuiltAdapterFile:
    """Build the adapter file of the project `adapters/<name>/` into ``output`` with the one build code (SC-002).

    The build is the one of CI and of the image stage (FR-081): the public Python Package Index is the
    main index and the isolation index of `urllib3-future` an additional one (FR-082). It applies the
    checks of an install that need no Sync API, and imports nothing. The download step reads the
    package indexes, so a test that calls this function needs the network; see the marker of the
    parity tests. The test fails when no file is built.
    """
    try:
        return build_adapter_file(
            ADAPTER_PROJECTS / name,
            output,
            provided=provided,
            platform=platform,
            additional_indexes=(URLLIB3_FUTURE_ISOLATION_INDEX,),
        )
    except AdapterBuildError as error:
        pytest.fail(f"the adapter file of {name} cannot be built:\n" + "\n".join(error.lines()))


def origins_in_new_process(unpacked: Path, entries: Sequence[str]) -> dict[str, tuple[Path, bool]]:
    """Import each ``module:Class`` of ``entries`` in a new Python process that has the unpacked file.

    The value of each entry is the file that its module was loaded from, and whether the module has
    the class. The new process is the interpreter of the test, with the unpacked directory appended
    to its import path.
    """
    completed = subprocess.run(  # noqa: S603 - an argument list, with no shell
        [sys.executable, "-I", "-B", "-c", _ORIGINS_PROGRAM, str(unpacked), *entries],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    origins = json.loads(completed.stdout.splitlines()[-1])
    return {entry: (Path(origin).resolve(), bool(found)) for entry, (origin, found) in origins.items()}


@contextmanager
def classes_of_unpacked_file(
    unpacked: Path, adapter_entry: str, model_entry: str
) -> Iterator[tuple[type, type[DiffSyncModel]]]:
    """Import the adapter class and the model class of an unpacked adapter file in this process.

    The directory is appended to the import path for the time of the block, and the modules that
    were imported from it are forgotten afterwards. The block fails when a module of an entry does
    not come from the directory, which happens when the environment of the test has a module with
    the same name.
    """
    root = unpacked.resolve()
    before = set(sys.modules)
    sys.path.append(str(root))
    try:
        classes: list[type] = []
        for entry in (adapter_entry, model_entry):
            module_name, _, class_name = entry.partition(":")
            module = importlib.import_module(module_name)
            origin = Path(str(module.__file__)).resolve()
            assert root in origin.parents, f"{module_name} was loaded from {origin}, not from the adapter file"
            classes.append(getattr(module, class_name))
        assert issubclass(classes[1], DiffSyncModel)
        yield classes[0], classes[1]
    finally:
        sys.path.remove(str(root))
        for module_name in set(sys.modules) - before:
            origin_text = getattr(sys.modules[module_name], "__file__", None)
            if origin_text is not None and root in Path(origin_text).resolve().parents:
                del sys.modules[module_name]
        importlib.invalidate_caches()


# --- The recorded source -------------------------------------------------------------------------


def answer_requests(monkeypatch: pytest.MonkeyPatch, responses: Mapping[str, Any]) -> list[str]:
    """Make each HTTP request of `requests` return the recorded JSON response of its URL path.

    ``responses`` holds the JSON body by the path of the URL, for example ``/api/dcim/sites/``. The
    query of the URL is ignored. A request for a path with no recorded response fails the test,
    and so does any method other than GET, so the adapter cannot reach a real service. The value
    returned is the list that each requested path is added to.

    The vendor client of the adapter runs as it is: only the transport of `requests` is replaced.
    """
    requested: list[str] = []

    def send(_self: HTTPAdapter, request: requests.PreparedRequest, **_options: Any) -> requests.Response:  # noqa: ANN401
        path = urlsplit(str(request.url)).path
        requested.append(path)
        if request.method != "GET" or path not in responses:
            pytest.fail(f"the adapter sent {request.method} {request.url}, which has no recorded response")
        response = requests.Response()
        response.status_code = 200
        response.headers["Content-Type"] = "application/json"
        response._content = json.dumps(responses[path]).encode()
        response.url = str(request.url)
        response.request = request
        return response

    monkeypatch.setattr(HTTPAdapter, "send", send)
    return requested


# --- The plan ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RecordedPlan:
    """The plan that one adapter class gave: its fingerprint (ADR 0007), its rows and its problems.

    ``problems``, ``left_out`` and ``kept`` are the entries of the plan report: the problems of the
    plan, the records that the plan leaves out, and the records that it keeps without a peer.
    """

    fingerprint: str
    rows: tuple[dict[str, Any], ...]
    source_class: type
    problems: tuple[dict[str, Any], ...] = ()
    left_out: tuple[dict[str, Any], ...] = ()
    kept: tuple[dict[str, Any], ...] = ()


def plan_fingerprint_of(  # noqa: PLR0913 - one keyword for each part of the recorded data
    *,
    adapter_class: type,
    model_base: type[DiffSyncModel],
    configuration: SyncInstance,
    destination_schema: Mapping[str, Any],
    destination_nodes: Mapping[str, list[dict[str, Any]]],
    cache_directory: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> RecordedPlan:
    """Write the plan of one adapter class from recorded data, and return its fingerprint.

    The adapter is built by its own constructor from ``configuration.source``, so its vendor client
    is the real one; the caller records the responses of the source first (:func:`answer_requests`).
    The destination is the Infrahub adapter with a stand-in client that returns
    ``destination_nodes`` and cannot write. ``destination_schema`` is a destination schema record,
    as `normalize_destination_schema` reads it. ``cache_directory`` must be a new directory for each
    plan: two plans of one configuration would otherwise share one run directory.
    """
    monkeypatch.setenv("INFRAHUB_SYNC_CACHE_DIR", str(cache_directory))
    snapshot = normalize_destination_schema(dict(destination_schema))
    order = list(configuration.order)
    source = adapter_class(target="source", adapter=configuration.source, config=configuration)
    source.top_level = list(order)
    bind_runtime_models(
        source, build_runtime_models(snapshot=snapshot, configuration=configuration, model_base=model_base)
    )
    destination = FixtureDestination(config=configuration, nodes=destination_nodes, schema=snapshot.kinds)
    bind_runtime_models(
        destination, build_runtime_models(snapshot=snapshot, configuration=configuration, model_base=InfrahubModel)
    )
    run_dir = cache_root_for(configuration.name) / RUN_ID
    run_dir.mkdir(parents=True, exist_ok=True)
    potenda = Potenda(
        source=source,
        destination=destination,
        config=configuration,
        top_level=order,
        run_dir=run_dir,
        run_id=RUN_ID,
        concurrent_load=False,
    )
    load_both_sides(potenda)
    planned = finish_plan(potenda)
    return RecordedPlan(
        fingerprint=compute_plan_fingerprint(run_dir),
        rows=tuple(read_plan(run_dir=run_dir).to_pylist()),
        source_class=type(source),
        problems=tuple(planned.problems),
        left_out=tuple(planned.left_out),
        kept=tuple(planned.kept),
    )
