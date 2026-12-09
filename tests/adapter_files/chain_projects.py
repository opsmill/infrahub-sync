"""A repository of adapters where one adapter depends on another through a ``directory`` source (ADR 0073).

The shape is the one of ``opsmill/infrahub-sync-adapters`` (spec 001 of that repository, FR-008):
``adapters/peering`` subclasses ``adapters/django``, which subclasses ``adapters/generic``. Each
adapter names the next one by a path dependency in ``[tool.uv.sources]``, and the lock of ``peering``
records both as ``source = { directory = "../django" }`` and ``source = { directory = "../generic" }``,
with the path of each directory from the adapter directory. ``adapters/unused`` is a fourth adapter
that no other one depends on (FR-010). ``generic`` requires ``marker-lib``, the library that the test
package index serves (:func:`tests.adapter_files.package_index.marker_library_wheel`).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Final

from tests.adapter_files.archives import declaration_document

__all__ = [
    "CHAIN_DIRECTORY",
    "CHAIN_LOCK",
    "chain_repository",
    "chain_source",
    "member_files",
]

CHAIN_DIRECTORY: Final = "adapters/peering"
_SYNC = "infrahub-sync>=3.0.0a1,<4"
# The lock entry of `marker-lib` of the marker project, whose wheel the test package index serves.
_MARKER_LOCK = Path(__file__).resolve().parents[1] / "fixtures" / "adapter_projects" / "marker" / "uv.lock"
_MARKER_LIB = _MARKER_LOCK.read_text().split('[[package]]\nname = "marker-lib"', 1)[1]

CHAIN_LOCK: Final = f"""version = 1
revision = 3
requires-python = ">=3.11, <3.14"

[[package]]
name = "infrahub-sync"
version = "3.0.0"
source = {{ directory = "../../" }}

[[package]]
name = "infrahub-sync-django"
version = "1.0.0"
source = {{ directory = "../django" }}
dependencies = [
    {{ name = "infrahub-sync" }},
    {{ name = "infrahub-sync-generic" }},
]

[package.metadata]
requires-dist = [
    {{ name = "infrahub-sync", specifier = ">=3.0.0a1,<4" }},
    {{ name = "infrahub-sync-generic", directory = "../generic" }},
]

[[package]]
name = "infrahub-sync-generic"
version = "1.1.0"
source = {{ directory = "../generic" }}
dependencies = [
    {{ name = "infrahub-sync" }},
    {{ name = "marker-lib" }},
]

[package.metadata]
requires-dist = [
    {{ name = "infrahub-sync", specifier = ">=3.0.0a1,<4" }},
    {{ name = "marker-lib", specifier = "==1.0.0" }},
]

[[package]]
name = "infrahub-sync-peering"
version = "1.2.0"
source = {{ editable = "." }}
dependencies = [
    {{ name = "infrahub-sync" }},
    {{ name = "infrahub-sync-django" }},
]

[package.metadata]
requires-dist = [
    {{ name = "infrahub-sync", specifier = ">=3.0.0a1,<4" }},
    {{ name = "infrahub-sync-django", directory = "../django" }},
]

[[package]]
name = "marker-lib"{_MARKER_LIB}"""


def _pyproject(name: str, version: str, dependencies: list[str], sources: dict[str, str] | None = None) -> bytes:
    lines = [
        "[project]",
        f'name = "infrahub-sync-{name}"',
        f'version = "{version}"',
        'requires-python = ">=3.11,<3.14"',
        "dependencies = [" + ", ".join(json.dumps(item) for item in dependencies) + "]",
        "",
        "[build-system]",
        'requires = ["hatchling==1.33.0"]',
        'build-backend = "hatchling.build"',
    ]
    if sources:
        lines.extend(["", "[tool.uv.sources]"])
        lines.extend(f'infrahub-sync-{library} = {{ path = "{path}" }}' for library, path in sources.items())
    return ("\n".join(lines) + "\n").encode()


def _declaration(name: str, version: str) -> bytes:
    title = name.capitalize()
    document = declaration_document(
        name=name,
        version=version,
        entry={
            "adapter": f"infrahub_sync_{name}.adapter:{title}Adapter",
            "model": f"infrahub_sync_{name}.adapter:{title}Model",
        },
    )
    del document["python_tag"], document["platform"]
    return (json.dumps(document, indent=2) + "\n").encode()


def _code(name: str, parent: str | None) -> bytes:
    title = name.capitalize()
    if parent is None:
        return (
            f'"""The {name} adapter: the base of the chain."""\n\n\n'
            f"class {title}Adapter:\n    chain = ({name!r},)\n\n\n"
            f"class {title}Model:\n    pass\n"
        ).encode()
    base = parent.capitalize()
    return (
        f'"""The {name} adapter: it subclasses the {parent} adapter."""\n\n'
        f"from infrahub_sync_{parent}.adapter import {base}Adapter, {base}Model\n\n\n"
        f"class {title}Adapter({base}Adapter):\n    chain = ({name!r}, *{base}Adapter.chain)\n\n\n"
        f"class {title}Model({base}Model):\n    pass\n"
    ).encode()


def member_files(name: str, version: str, parent: str | None, dependencies: list[str]) -> dict[str, bytes]:
    """Return the files of one adapter directory that a stored source holds, keyed by their path in it."""
    sources = {parent: f"../{parent}"} if parent is not None else None
    return {
        "pyproject.toml": _pyproject(name, version, dependencies, sources),
        "infrahub-sync-adapter.json": _declaration(name, version),
        f"infrahub_sync_{name}/__init__.py": b"",
        f"infrahub_sync_{name}/adapter.py": _code(name, parent),
    }


def _peering() -> dict[str, bytes]:
    files = member_files("peering", "1.2.0", "django", [_SYNC, "infrahub-sync-django"])
    files["pyproject.toml"] = _pyproject(
        "peering", "1.2.0", [_SYNC, "infrahub-sync-django"], {"django": "../django", "generic": "../generic"}
    )
    files["uv.lock"] = CHAIN_LOCK.encode()
    return files


def _django() -> dict[str, bytes]:
    return member_files("django", "1.0.0", "generic", [_SYNC, "infrahub-sync-generic"])


def _generic() -> dict[str, bytes]:
    return member_files("generic", "1.1.0", None, [_SYNC, "marker-lib==1.0.0"])


def chain_source() -> dict[str, bytes]:
    """Return the files that the reader takes for ``adapters/peering``: its own, then each member below its path."""
    files = dict(_peering())
    files.update({f"../django/{path}": content for path, content in _django().items()})
    files.update({f"../generic/{path}": content for path, content in _generic().items()})
    return dict(sorted(files.items()))


def chain_repository() -> dict[str, bytes]:
    """Return every file of the repository, by its path from the root, with files that no source holds."""
    unused = member_files("unused", "1.0.0", None, [_SYNC])
    projects = {"peering": _peering(), "django": _django(), "generic": _generic(), "unused": unused}
    files: dict[str, bytes] = {"README.md": b"the root of the adapters repository\n"}
    for name, project in projects.items():
        prefix = f"adapters/{name}/"
        files.update({f"{prefix}{path}": content for path, content in project.items()})
        files[f"{prefix}tests/test_{name}.py"] = b"def test_nothing() -> None: ...\n"
        files[f"{prefix}CHANGELOG.md"] = b"not a file of the source\n"
        files.setdefault(
            f"{prefix}uv.lock", b"# the lock of this directory, which the install of peering does not read\n"
        )
    return files
