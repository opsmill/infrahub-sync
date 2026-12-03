"""The development tasks rebuild `infrahub-sync:dev` only when its build inputs change.

The image carries the SHA-256 of `development/Dockerfile`, `pyproject.toml`, `uv.lock`, the web
interface's build inputs under `frontend/` and the adapter projects under `adapters/` as the label
`org.opsmill.infrahub-sync.build-inputs`. The tasks compare that label with the
checkout: a missing image, a missing label or a different value means a build, an equal
value means a start without one. A change under `infrahub_sync/` changes none of the
three files, because the stack mounts the source over the installed copy (FR-018,
FR-019). `docker image inspect` is replaced by a fake runner; no daemon is needed.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest
from invoke import Context

from tasks import dev

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """A copy of the three build inputs and one source file."""
    for name in dev.BUILD_INPUT_FILES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO_ROOT / name, tmp_path / name)
    package = tmp_path / "infrahub_sync"
    package.mkdir()
    (package / "module.py").write_text("VALUE = 1\n", encoding="utf-8")
    return tmp_path


class _Result:
    def __init__(self, stdout: str, *, ok: bool) -> None:
        self.stdout = stdout
        self.ok = ok


class FakeDocker:
    """Answers `docker image inspect` with a fixed label, or as a missing image."""

    def __init__(self, label: str | None) -> None:
        self.label = label
        self.commands: list[str] = []

    def run(self, command: str, **_kwargs: object) -> _Result:
        self.commands.append(command)
        if self.label is None:
            return _Result("", ok=False)
        return _Result(f"{self.label}\n", ok=True)


def _context(fake: FakeDocker, monkeypatch: pytest.MonkeyPatch) -> Context:
    context = Context()
    monkeypatch.setattr(context, "run", fake.run)
    return context


def test_without_a_frontend_the_hash_is_the_sha256_of_the_three_files_in_order(checkout: Path) -> None:
    expected = hashlib.sha256(b"".join((checkout / name).read_bytes() for name in dev.BUILD_INPUT_FILES))

    assert dev.build_inputs_hash(checkout) == expected.hexdigest()
    assert dev.BUILD_INPUT_FILES == ("development/Dockerfile", "pyproject.toml", "uv.lock")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def frontend(checkout: Path) -> Path:
    """The checkout with a small web interface and the submodule's UI package."""
    _write(checkout / "frontend" / "package.json", '{"name": "web"}\n')
    _write(checkout / "frontend" / "src" / "main.tsx", "export const value = 1;\n")
    _write(checkout / "frontend" / "vendor" / "infrahub" / "frontend" / "packages" / "ui" / "package.json", "{}\n")
    return checkout


@pytest.fixture
def adapters(checkout: Path) -> Path:
    """The checkout with one small adapter project."""
    _write(checkout / "adapters" / "sample" / "pyproject.toml", '[project]\nname = "sample"\n')
    _write(checkout / "adapters" / "sample" / "infrahub_sync_sample" / "adapter.py", "VALUE = 1\n")
    return checkout


def test_the_adapter_paths_are_a_path_the_build_stage_copies() -> None:
    dockerfile = (REPO_ROOT / "development" / "Dockerfile").read_text(encoding="utf-8")
    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()

    assert dev.BUILD_INPUT_ADAPTER_PATHS == ("adapters",)
    assert "COPY adapters ./adapters" in dockerfile
    # `.dockerignore` lets in the same entries of each project that the hash reads.
    assert {f"!adapters/*/{name}" for name in dev.BUILD_INPUT_ADAPTER_PROJECT_FILES} <= set(dockerignore)
    assert f"!adapters/*/{dev.BUILD_INPUT_ADAPTER_PACKAGE_PREFIX}*" in dockerignore
    assert {
        f"adapters/*/{dev.BUILD_INPUT_ADAPTER_PACKAGE_PREFIX}*{suffix}"
        for suffix in dev.BUILD_INPUT_ADAPTER_SKIPPED_SUFFIXES
    } <= set(dockerignore)
    assert "!adapters" not in dockerignore


def test_the_hash_changes_when_the_declaration_of_an_adapter_project_changes(adapters: Path) -> None:
    before = dev.build_inputs_hash(adapters)
    _write(adapters / "adapters" / "sample" / "infrahub-sync-adapter.json", "{}\n")

    assert dev.build_inputs_hash(adapters) != before


def test_the_hash_changes_when_the_lock_of_an_adapter_project_changes(adapters: Path) -> None:
    """The adapter file carries the versions that the lock of the project records."""
    before = dev.build_inputs_hash(adapters)
    _write(adapters / "adapters" / "sample" / "uv.lock", "version = 1\nrevision = 3\n")

    assert dev.build_inputs_hash(adapters) != before


def test_the_hash_changes_when_the_source_of_an_adapter_project_changes(adapters: Path) -> None:
    before = dev.build_inputs_hash(adapters)
    _write(adapters / "adapters" / "sample" / "infrahub_sync_sample" / "adapter.py", "VALUE = 2\n")

    assert dev.build_inputs_hash(adapters) != before


def test_the_hash_changes_when_an_adapter_project_is_added(adapters: Path) -> None:
    before = dev.build_inputs_hash(adapters)
    _write(adapters / "adapters" / "other" / "pyproject.toml", '[project]\nname = "other"\n')

    assert dev.build_inputs_hash(adapters) != before


@pytest.mark.parametrize(
    "ignored",
    [
        pytest.param("adapters/sample/.venv/lib/site.py", id="virtual-environment"),
        pytest.param("adapters/sample/.pytest_cache/README.md", id="pytest-cache"),
        pytest.param("adapters/sample/.ruff_cache/content", id="ruff-cache"),
        pytest.param("adapters/sample/dist/sample.adapter.zip", id="build-output"),
        pytest.param("adapters/sample/infrahub_sync_sample/__pycache__/adapter.pyc", id="python-cache"),
        pytest.param("adapters/sample/.env", id="environment-file"),
        pytest.param("adapters/sample/.coverage", id="coverage-data"),
        pytest.param("adapters/sample/build/lib/infrahub_sync_sample/adapter.py", id="build-directory"),
        pytest.param("adapters/sample/infrahub_sync_sample.egg-info/PKG-INFO", id="egg-info"),
        pytest.param("adapters/sample/tests/uv.lock", id="lock-below-the-tests-of-a-project"),
        pytest.param("adapters/sample/README.md", id="project-readme"),
        pytest.param("adapters/sample/tests/test_adapter.py", id="project-tests"),
        pytest.param("adapters/sample/changelog/+x.added.md", id="project-changelog"),
        pytest.param("adapters/README.md", id="directory-readme"),
        pytest.param("adapters/notes.json", id="file-beside-the-projects"),
    ],
)
def test_the_hash_ignores_what_the_build_context_leaves_out_of_an_adapter_project(adapters: Path, ignored: str) -> None:
    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    before = dev.build_inputs_hash(adapters)
    _write(adapters / ignored, "local\n")

    assert dev.build_inputs_hash(adapters) == before
    assert {f"**/{name}" for name in (".venv", ".pytest_cache", ".ruff_cache", "dist", "__pycache__")} <= set(
        dockerignore
    )


def test_the_frontend_paths_are_the_paths_the_web_stage_copies() -> None:
    dockerfile = (REPO_ROOT / "development" / "Dockerfile").read_text(encoding="utf-8")

    for path in dev.BUILD_INPUT_FRONTEND_PATHS:
        source = path.replace("frontend/", "fronten[d]/", 1) if "/vendor/" in path else path
        assert source in dockerfile, path


def test_the_hash_changes_when_a_frontend_build_input_changes(frontend: Path) -> None:
    before = dev.build_inputs_hash(frontend)
    _write(frontend / "frontend" / "src" / "main.tsx", "export const value = 2;\n")

    assert dev.build_inputs_hash(frontend) != before


@pytest.mark.parametrize(
    "added",
    [
        pytest.param("frontend/src/routes/added.tsx", id="file-under-src"),
        pytest.param("frontend/vendor/infrahub/frontend/packages/ui/src/added.tsx", id="file-under-ui-package"),
    ],
)
def test_the_hash_changes_when_a_frontend_file_is_added(frontend: Path, added: str) -> None:
    before = dev.build_inputs_hash(frontend)
    _write(frontend / added, "export {};\n")

    assert dev.build_inputs_hash(frontend) != before


@pytest.mark.parametrize(
    "ignored",
    [
        pytest.param("frontend/src/node_modules/package/index.js", id="node-modules-under-src"),
        pytest.param("frontend/vendor/infrahub/frontend/packages/ui/node_modules/x/index.js", id="node-modules-in-ui"),
        pytest.param("frontend/vendor/infrahub/frontend/packages/ui/dist/index.js", id="dist-in-ui"),
        pytest.param("frontend/dist/index.html", id="build-output"),
        pytest.param("frontend/README.md", id="file-not-copied"),
        # `.dockerignore` keeps these out of the build context.
        pytest.param("frontend/src/.DS_Store", id="finder-metadata"),
        pytest.param("frontend/vendor/infrahub/frontend/packages/ui/scripts/__pycache__/x.pyc", id="python-cache"),
    ],
)
def test_the_hash_ignores_files_the_image_build_does_not_copy(frontend: Path, ignored: str) -> None:
    before = dev.build_inputs_hash(frontend)
    _write(frontend / ignored, "ignored\n")

    assert dev.build_inputs_hash(frontend) == before


def test_a_missing_submodule_still_yields_a_hash(frontend: Path) -> None:
    with_submodule = dev.build_inputs_hash(frontend)
    shutil.rmtree(frontend / "frontend" / "vendor")

    without_submodule = dev.build_inputs_hash(frontend)

    assert len(without_submodule) == 64
    assert without_submodule != with_submodule


@pytest.mark.parametrize("name", ["development/Dockerfile", "pyproject.toml", "uv.lock"])
def test_the_hash_changes_when_a_build_input_changes(checkout: Path, name: str) -> None:
    before = dev.build_inputs_hash(checkout)
    with (checkout / name).open("a", encoding="utf-8") as handle:
        handle.write("\n# changed\n")

    assert dev.build_inputs_hash(checkout) != before


def test_the_hash_does_not_change_when_the_source_changes(checkout: Path) -> None:
    before = dev.build_inputs_hash(checkout)
    (checkout / "infrahub_sync" / "module.py").write_text("VALUE = 2\n", encoding="utf-8")
    (checkout / "infrahub_sync" / "added.py").write_text("ADDED = True\n", encoding="utf-8")

    assert dev.build_inputs_hash(checkout) == before


@pytest.mark.parametrize(
    "label",
    [
        pytest.param(None, id="missing-image"),
        pytest.param("", id="empty-label"),
        pytest.param("<no value>", id="missing-label"),
        pytest.param("0" * 64, id="different-label"),
    ],
)
def test_a_missing_or_stale_image_is_built(checkout: Path, label: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    context = _context(FakeDocker(label), monkeypatch)

    assert dev.rebuild_decision(context, root=checkout) == "build"


def test_an_image_built_from_the_same_inputs_is_started(checkout: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    context = _context(FakeDocker(dev.build_inputs_hash(checkout)), monkeypatch)

    assert dev.rebuild_decision(context, root=checkout) == "start"


def test_the_label_is_read_from_the_development_image(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeDocker("abc")

    assert dev.image_build_inputs(_context(fake, monkeypatch)) == "abc"
    assert len(fake.commands) == 1
    command = fake.commands[0]
    assert command.startswith("docker image inspect --format ")
    assert '"org.opsmill.infrahub-sync.build-inputs"' in command
    assert command.endswith(" infrahub-sync:dev")
